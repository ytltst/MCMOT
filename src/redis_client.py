import redis
import json
import time
import numpy as np
from src.config import REDIS_CONFIG, REDIS_KEYS, REID_CONFIG


class RedisClient:
    def __init__(self):
        """初始化Redis客户端"""
        self.client = redis.Redis(
            host=REDIS_CONFIG['host'],
            port=REDIS_CONFIG['port'],
            db=REDIS_CONFIG['db'],
            password=REDIS_CONFIG['password'],
            decode_responses=REDIS_CONFIG['decode_responses']
        )
        try:
            self.client.ping()
            print("Redis连接成功")
        except Exception as e:
            print(f"Redis连接失败: {e}")
            raise

    def cosine_similarity(self, feat1, feat2):
        """计算两个特征向量的余弦相似度"""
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

    def save_vehicle_feature(self, vehicle_global_id, feature_vector, camera_id, track_id):
        """
        保存车辆全局特征（5个最不相似的特征）
        """
        key = REDIS_KEYS['vehicle_features'].format(vehicle_global_id=vehicle_global_id)

        # 获取现有数据
        existing_data = self.client.get(key)

        if existing_data:
            vehicle_data = json.loads(existing_data)
            features_list = vehicle_data.get('features', [])
        else:
            vehicle_data = {
                'vehicle_id': vehicle_global_id,
                'features': [],
                'metadata': []
            }
            features_list = []

        # 如果不足5个特征，直接添加
        if len(features_list) < REID_CONFIG['max_features_per_vehicle']:
            features_list.append(feature_vector)
            vehicle_data['features'] = features_list

            # 添加元数据
            if 'metadata' not in vehicle_data:
                vehicle_data['metadata'] = []
            vehicle_data['metadata'].append({
                'camera_id': camera_id,
                'track_id': track_id,
                'timestamp': time.time()
            })
        else:
            # 已有5个特征，找到最相似的那个并替换
            similarities = []
            for i, stored_feature in enumerate(features_list):
                sim = self.cosine_similarity(feature_vector, stored_feature)
                similarities.append((i, sim))

            # 找到相似度最高的索引
            similarities.sort(key=lambda x: x[1], reverse=True)
            most_similar_idx = similarities[0][0]

            # 替换最相似的特征
            features_list[most_similar_idx] = feature_vector
            vehicle_data['features'] = features_list

            # 更新对应的元数据
            if 'metadata' in vehicle_data and len(vehicle_data['metadata']) > most_similar_idx:
                vehicle_data['metadata'][most_similar_idx] = {
                    'camera_id': camera_id,
                    'track_id': track_id,
                    'timestamp': time.time()
                }

            print(f"[RedisClient] 替换车辆 {vehicle_global_id} 的第 {most_similar_idx + 1} 个特征 "
                  f"(相似度: {similarities[0][1]:.3f})")

        vehicle_data['timestamp'] = time.time()
        self.client.set(key, json.dumps(vehicle_data))

    def get_vehicle_feature(self, vehicle_global_id):
        """获取车辆全局特征（返回所有5个特征）"""
        key = REDIS_KEYS['vehicle_features'].format(vehicle_global_id=vehicle_global_id)
        data = self.client.get(key)
        if data:
            return json.loads(data)
        return None

    def save_global_id_mapping(self, camera_id, track_id, vehicle_global_id):
        """保存本地track_id到全局vehicle_id的映射"""
        key = REDIS_KEYS['global_id_mapping'].format(camera_id=camera_id, track_id=track_id)
        self.client.set(key, vehicle_global_id)

    def get_global_id_mapping(self, camera_id, track_id):
        """获取全局vehicle_id"""
        key = REDIS_KEYS['global_id_mapping'].format(camera_id=camera_id, track_id=track_id)
        return self.client.get(key)

    def save_vehicle_position(self, vehicle_global_id, position_data):
        """保存车辆位置信息"""
        key = REDIS_KEYS['vehicle_positions'].format(vehicle_global_id=vehicle_global_id)
        position_data['timestamp'] = time.time()
        self.client.set(key, json.dumps(position_data))

    def get_all_vehicle_features(self):
        """获取所有车辆特征（返回包含多个特征的列表）"""
        pattern = REDIS_KEYS['vehicle_features'].format(vehicle_global_id='*')
        keys = self.client.keys(pattern)
        vehicles = []
        for key in keys:
            data = self.client.get(key)
            if data:
                vehicle_data = json.loads(data)
                # 兼容旧格式（单个feature）和新格式（features列表）
                if 'features' in vehicle_data:
                    # 新格式：有多个特征，返回第一个作为代表
                    if vehicle_data['features']:
                        vehicle_data['feature'] = vehicle_data['features'][0]
                vehicles.append(vehicle_data)
        return vehicles

    def clear_camera_tracks(self, camera_id):
        """清空指定摄像头的所有轨迹"""
        pattern = REDIS_KEYS['track_features'].format(camera_id=camera_id, track_id='*')
        keys = self.client.keys(pattern)
        if keys:
            self.client.delete(*keys)

    def ping(self):
        """检查Redis连接"""
        return self.client.ping()

