import json
import time
import numpy as np
from src.config import REID_CONFIG, MQTT_CONFIG, REDIS_KEYS
from src.redis_client import RedisClient
from src.mqtt_client import MQTTClient


class ReIDMatcher:
    def __init__(self):
        """初始化重识别匹配器"""
        self.redis_client = RedisClient()
        self.mqtt_client = MQTTClient(
            broker_host=MQTT_CONFIG['broker_host'],
            broker_port=MQTT_CONFIG['broker_port'],
            username=MQTT_CONFIG['username'],
            password=MQTT_CONFIG['password']
        )

        # 全局车辆ID计数器
        self.global_vehicle_counter = 0
        self.vehicle_id_map = {}  # {camera_id:track_id -> vehicle_global_id}

        # 订阅MQTT主题
        self.mqtt_client.subscribe("hostname/confirm")

        print("[ReIDMatcher] 初始化完成")

    def generate_global_vehicle_id(self):
        """生成全局唯一的车辆ID"""
        self.global_vehicle_counter += 1
        return f"{REID_CONFIG['global_id_prefix']}_{self.global_vehicle_counter:06d}"

    def cosine_similarity(self, feat1, feat2):
        """计算两个特征向量的相似度"""
        if feat1 is None or feat2 is None:
            return 0.0

        feat1 = np.array(feat1)
        feat2 = np.array(feat2)

        norm1 = np.linalg.norm(feat1)
        norm2 = np.linalg.norm(feat2)

        if norm1 == 0 or norm2 == 0:
            return 0.0

        similarity = np.dot(feat1, feat2) / (norm1 * norm2)
        return float(similarity)

    def find_best_match(self, current_feature, camera_id, track_id):
        """
        在所有已知车辆中寻找最佳匹配
        对每辆车的5个特征都进行比较，取最高相似度
        """
        all_vehicles = self.redis_client.get_all_vehicle_features()

        best_match_id = None
        best_similarity = 0.0

        for vehicle_data in all_vehicles:
            vehicle_id = vehicle_data['vehicle_id']

            # 获取所有特征（新格式）或单个特征（旧格式兼容）
            features_list = vehicle_data.get('features', [])
            if not features_list and 'feature' in vehicle_data:
                # 兼容旧格式
                features_list = [vehicle_data['feature']]

            # 跳过同一摄像头的同一轨迹
            if (vehicle_data.get('camera_id') == camera_id and
                    vehicle_data.get('track_id') == track_id):
                continue

            # 与该车的所有特征比较，取最高相似度
            max_similarity_for_vehicle = 0.0
            for stored_feature in features_list:
                similarity = self.cosine_similarity(current_feature, stored_feature)
                if similarity > max_similarity_for_vehicle:
                    max_similarity_for_vehicle = similarity

            if max_similarity_for_vehicle > best_similarity:
                best_similarity = max_similarity_for_vehicle
                best_match_id = vehicle_id

        return best_match_id, best_similarity

    def assign_vehicle_id(self, camera_id, track_id, feature, position):
        """
        为轨迹分配全局车辆ID
        """
        # 检查是否已有映射
        existing_id = self.redis_client.get_global_id_mapping(camera_id, track_id)
        if existing_id:
            return existing_id

        # 寻找最佳匹配
        matched_vehicle_id, similarity = self.find_best_match(feature, camera_id, track_id)

        if similarity >= REID_CONFIG['feature_similarity_threshold']:
            # 找到匹配的车辆，使用现有ID
            vehicle_id = matched_vehicle_id
            print(f"[ReIDMatcher] 匹配成功: Camera {camera_id} Track {track_id} -> {vehicle_id} (相似度: {similarity:.3f})")
        else:
            # 未找到匹配，创建新的车辆ID
            vehicle_id = self.generate_global_vehicle_id()

            # 保存新车辆特征（会自动管理5个特征）
            self.redis_client.save_vehicle_feature(vehicle_id, feature, camera_id, track_id)
            print(f"[ReIDMatcher] 新车辆: Camera {camera_id} Track {track_id} -> {vehicle_id}")

        # 保存映射关系
        self.redis_client.save_global_id_mapping(camera_id, track_id, vehicle_id)

        # 保存位置信息
        position_data = {
            'vehicle_id': vehicle_id,
            'camera_id': camera_id,
            'track_id': track_id,
            'position': position,
            'similarity': similarity
        }
        self.redis_client.save_vehicle_position(vehicle_id, position_data)

        return vehicle_id

    def publish_vehicle_info(self, vehicle_id, camera_id, position):
        """
        发布车辆信息到EMQX
        """
        # 构建消息（参考obj_main.py的格式）
        message = {
            'order': 'Update_Truck_fake_Coords',
            'info': position,
            'vehicle_id': vehicle_id,
        }

        # 发布到对应摄像头的主题
        topic = f"camera{camera_id}/truck_adjust"

        try:
            self.mqtt_client.publish(topic, json.dumps(message))
            print(f"[ReIDMatcher] 发布车辆信息: Vehicle {vehicle_id} -> {topic}, position={position}")
        except Exception as e:
            print(f"[ReIDMatcher] 发布消息失败: {e}")

    def process_active_tracks(self):
        """处理所有摄像头的活跃轨迹"""
        for camera_id in [1, 2, 3]:
            try:
                active_key = REDIS_KEYS['active_tracks'].format(camera_id=camera_id)
                tracks_data = self.redis_client.client.hgetall(active_key)

                for track_id_str, track_json in tracks_data.items():
                    track_info = json.loads(track_json)

                    camera_id = track_info['camera_id']
                    track_id = track_info['track_id']
                    feature = track_info['feature']
                    position = track_info['position']
                    timestamp = track_info['timestamp']

                    # 检查时间窗口
                    if time.time() - timestamp > REID_CONFIG['temporal_window']:
                        continue

                    # 分配车辆ID
                    vehicle_id = self.assign_vehicle_id(camera_id, track_id, feature, position)

                    # 发布到EMQX
                    self.publish_vehicle_info(vehicle_id, camera_id, position)

            except Exception as e:
                print(f"[ReIDMatcher] 处理Camera {camera_id} 轨迹时出错: {e}")

    def run(self):
        """运行重识别匹配器主循环"""
        print("[ReIDMatcher] 开始运行...")

        try:
            while True:
                self.process_active_tracks()
                time.sleep(REID_CONFIG['reid_check_interval'])

        except KeyboardInterrupt:
            print("\n[ReIDMatcher] 被用户中断")
        except Exception as e:
            print(f"[ReIDMatcher] 运行出错: {e}")
        finally:
            self.mqtt_client.disconnect()
            print("[ReIDMatcher] 已停止")


if __name__ == '__main__':
    matcher = ReIDMatcher()
    matcher.run()

