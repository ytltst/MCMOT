#
# """
# Tracker工作进程 - 单摄像头目标追踪
# 每个tracker实例作为一个独立进程运行
# """
# import json
# import os
# import time
# import cv2
# import numpy as np
# from ultralytics import YOLO
# from model.Deepsort.deepsort_tracker import DeepSort
# from model.portreid.extract_feature import extract_feature
# from src.config import YOLO_CONFIG, DEEPSORT_CONFIG, REDIS_KEYS, REID_CONFIG
# from src.redis_client import RedisClient
#
#
# class TrackerWorker:
#     def __init__(self, camera_config):
#         self.camera_id = camera_config['camera_id']
#         self.video_path = camera_config['video_path']
#         self.mqtt_topic = camera_config['mqtt_topic_publish']
#         self.process_name = camera_config.get('tracker_process_name', f'TrackerWorker_{self.camera_id}')
#
#         # 初始化模型
#         self.model = None
#         self.tracker = None
#         self.redis_client = None
#
#         # PortReID 模型（只加载一次）
#         self.portreid_model_loaded = False
#         self.portreid_weight_path = REID_CONFIG['portreid_weight_path']
#
#         # 视频处理状态
#         self.cap = None
#         self.frame_count = 0
#         self.running = False
#
#         # 缓存已提取的特征，避免重复提取
#         self.feature_cache = {}  # {track_id: {'frame_count': xxx, 'feature': xxx}}
#
#         print(f"[{self.process_name}] 初始化完成 - Camera ID: {self.camera_id}")
#
#     def startup(self):
#         """启动Tracker，初始化模型和资源"""
#         print(f"[{self.process_name}] 正在启动...")
#
#         # 初始化YOLO模型
#         try:
#             self.model = YOLO(YOLO_CONFIG['model_path'])
#             print(f"[{self.process_name}] YOLO模型加载成功: {YOLO_CONFIG['model_path']}")
#         except Exception as e:
#             print(f"[{self.process_name}] YOLO模型加载失败: {e}")
#             return False
#
#         # 初始化DeepSORT跟踪器
#         try:
#             self.tracker = DeepSort(
#                 max_iou_distance=DEEPSORT_CONFIG['max_iou_distance'],
#                 max_age=DEEPSORT_CONFIG['max_age'],
#                 n_init=DEEPSORT_CONFIG['n_init'],
#                 nms_max_overlap=DEEPSORT_CONFIG['nms_max_overlap'],
#                 max_cosine_distance=DEEPSORT_CONFIG['max_cosine_distance'],
#                 nn_budget=DEEPSORT_CONFIG['nn_budget'],
#                 gating_only_position=DEEPSORT_CONFIG['gating_only_position'],
#                 embedder=DEEPSORT_CONFIG['embedder'],
#                 half=DEEPSORT_CONFIG['half'],
#                 bgr=DEEPSORT_CONFIG['bgr'],
#                 embedder_gpu=DEEPSORT_CONFIG['embedder_gpu'],
#                 polygon=DEEPSORT_CONFIG['polygon'],
#                 embedder_wts=DEEPSORT_CONFIG.get('embedder_model_path')
#             )
#             print(f"[{self.process_name}] DeepSORT跟踪器初始化成功")
#         except Exception as e:
#             print(f"[{self.process_name}] DeepSORT跟踪器初始化失败: {e}")
#             return False
#
#         # 初始化Redis客户端
#         try:
#             self.redis_client = RedisClient()
#             print(f"[{self.process_name}] Redis客户端连接成功")
#         except Exception as e:
#             print(f"[{self.process_name}] Redis客户端连接失败: {e}")
#             return False
#
#         # 打开视频文件
#         try:
#             self.cap = cv2.VideoCapture(self.video_path)
#             if not self.cap.isOpened():
#                 print(f"[{self.process_name}] 错误: 无法打开视频文件 {self.video_path}")
#                 return False
#
#             fps = self.cap.get(cv2.CAP_PROP_FPS)
#             width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
#             height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
#             print(f"[{self.process_name}] 视频打开成功 - FPS: {fps}, 分辨率: {width}x{height}")
#         except Exception as e:
#             print(f"[{self.process_name}] 视频文件打开失败: {e}")
#             return False
#
#         self.running = True
#         print(f"[{self.process_name}] 启动成功")
#         return True
#
#     def extract_portreid_feature(self, frame, bbox):
#         """
#         使用 PortReID 提取车辆特征
#
#         Parameters:
#         -----------
#         frame : np.ndarray
#             当前帧图像
#         bbox : list
#             边界框 [x1, y1, w, h]
#
#         Returns:
#         --------
#         np.ndarray or None
#             特征向量 (2048,) 或 None（如果提取失败）
#         """
#         try:
#             x1, y1, w, h = bbox
#             x1, y1, x2, y2 = int(x1), int(y1), int(x1 + w), int(y1 + h)
#
#             # 确保边界在图像范围内
#             h_frame, w_frame = frame.shape[:2]
#             x1, y1 = max(0, x1), max(0, y1)
#             x2, y2 = min(w_frame, x2), min(h_frame, y2)
#
#             # 裁剪车辆区域
#             vehicle_crop = frame[y1:y2, x1:x2]
#
#             if vehicle_crop.size == 0:
#                 return None
#
#             # 保存为临时文件
#             temp_image_path = f"temp_vehicle_{self.camera_id}_{int(time.time() * 1000)}.jpg"
#             cv2.imwrite(temp_image_path, vehicle_crop)
#
#             # 使用 PortReID 提取特征
#             feature = extract_feature(
#                 image_path=temp_image_path,
#                 weight_path=self.portreid_weight_path,
#                 normalize=True
#             )
#
#             # 删除临时文件
#             if os.path.exists(temp_image_path):
#                 os.remove(temp_image_path)
#
#             return feature
#
#         except Exception as e:
#             print(f"[{self.process_name}] PortReID 特征提取失败: {e}")
#             # 清理临时文件
#             if 'temp_image_path' in locals() and os.path.exists(temp_image_path):
#                 os.remove(temp_image_path)
#             return None
#
#     def detect_trucks(self, frame):
#         """
#         使用YOLO模型检测卡车
#         """
#         results = self.model(
#             frame,
#             iou=YOLO_CONFIG['iou_threshold'],
#             conf=YOLO_CONFIG['confidence_threshold']
#         )
#
#         detections = []
#         for result in results:
#             boxes = result.boxes.xyxy.cpu().numpy()
#             confs = result.boxes.conf.cpu().numpy()
#             clss = result.boxes.cls.cpu().numpy()
#
#             for box, conf, cls in zip(boxes, confs, clss):
#                 if int(cls) == YOLO_CONFIG['target_class_id']:
#                     x1, y1, x2, y2 = box.astype(int)
#                     w = x2 - x1
#                     h = y2 - y1
#                     if w > 0 and h > 0:
#                         detections.append(([x1, y1, w, h], conf, 'truck'))
#
#         return detections
#
#     def calculate_position(self, bbox, frame_width, frame_height):
#         """
#         计算目标位置信息（归一化坐标）
#         """
#         x1, y1, w, h = bbox
#         center_x = x1 + w / 2
#         center_y = y1 + h / 2
#
#         ratio_x = center_x / frame_width
#         ratio_y = center_y / frame_height
#
#         return [round(ratio_x, 4), round(ratio_y, 4)]
#
#     def main_loop(self):
#         """
#         Tracker主循环 - 处理视频帧并进行目标跟踪
#         """
#         print(f"[{self.process_name}] 开始处理视频...")
#
#         frame_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
#         frame_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
#
#         while self.running:
#             ret, frame = self.cap.read()
#             if not ret:
#                 print(f"[{self.process_name}] 视频处理完成，共处理 {self.frame_count} 帧")
#                 break
#
#             # 每隔N帧处理一次
#             if self.frame_count % YOLO_CONFIG['process_every_n_frames'] != 0:
#                 self.frame_count += 1
#                 continue
#
#             # 检测目标
#             detections = self.detect_trucks(frame)
#
#             # 更新跟踪器
#             tracks = self.tracker.update_tracks(detections, frame=frame)
#
#             # 处理每个跟踪目标
#             for track in tracks:
#                 if not track.is_confirmed():
#                     continue
#
#                 track_id = track.track_id
#                 ltrb = track.to_tlbr()
#
#                 # 转换边界框格式: [x1, y1, x2, y2] -> [x1, y1, w, h]
#                 x1, y1, x2, y2 = ltrb.astype(int)
#                 w = x2 - x1
#                 h = y2 - y1
#                 bbox = [x1, y1, w, h]
#
#                 # 将track_id转换为整数（如果是字符串）
#                 track_id_int = int(track_id) if isinstance(track_id, str) else track_id
#
#                 # 检查是否需要重新提取特征（每30帧或首次出现）
#                 should_extract = False
#                 if track_id_int not in self.feature_cache:
#                     should_extract = True
#                 elif self.frame_count - self.feature_cache[track_id_int]['frame_count'] >= 30:
#                     should_extract = True
#
#                 if should_extract:
#                     # 使用 PortReID 提取特征
#                     feature = self.extract_portreid_feature(frame, bbox)
#
#                     if feature is not None:
#                         # 更新缓存
#                         self.feature_cache[track_id_int] = {
#                             'frame_count': self.frame_count,
#                             'feature': feature
#                         }
#                     else:
#                         # 如果提取失败，使用缓存（如果有）
#                         if track_id_int in self.feature_cache:
#                             feature = self.feature_cache[track_id_int]['feature']
#                         else:
#                             continue
#                 else:
#                     # 使用缓存的特征
#                     feature = self.feature_cache[track_id_int]['feature']
#
#                 if feature is not None:
#                     # 计算位置信息
#                     position = self.calculate_position(bbox, frame_width, frame_height)
#
#                     # 转换bbox中的NumPy类型为Python原生类型
#                     bbox_native = [int(x) for x in bbox]
#
#                     # 保存特征到Redis
#                     try:
#                         # 保存活跃轨迹信息
#                         track_info = {
#                             'camera_id': int(self.camera_id),
#                             'track_id': int(track_id_int),
#                             'bbox': bbox_native,
#                             'position': position,
#                             'feature': feature.tolist(),
#                             'timestamp': time.time()
#                         }
#
#                         active_key = REDIS_KEYS['active_tracks'].format(camera_id=self.camera_id)
#                         self.redis_client.client.hset(
#                             active_key,
#                             str(track_id_int),
#                             json.dumps(track_info)
#                         )
#
#                         print(f"[{self.process_name}] Track {track_id_int}: position={position}, bbox={bbox_native}")
#
#                     except Exception as e:
#                         print(f"[{self.process_name}] 保存轨迹信息失败: {e}")
#
#             self.frame_count += 1
#
#             # 控制处理速度
#             time.sleep(0.01)
#
#         self.shutdown()
#
#     def shutdown(self):
#         """关闭Tracker，释放资源"""
#         print(f"[{self.process_name}] 正在关闭...")
#         self.running = False
#
#         if self.cap:
#             self.cap.release()
#
#         # 清理Redis中的活跃轨迹
#         if self.redis_client:
#             try:
#                 self.redis_client.clear_camera_tracks(self.camera_id)
#                 print(f"[{self.process_name}] 已清理Camera {self.camera_id} 的轨迹数据")
#             except Exception as e:
#                 print(f"[{self.process_name}] 清理Redis数据失败: {e}")
#
#         print(f"[{self.process_name}] 已关闭")
#
#
# def run_tracker(camera_config):
#     """
#     运行Tracker进程的入口函数
#     """
#     tracker = TrackerWorker(camera_config)
#
#     if tracker.startup():
#         try:
#             tracker.main_loop()
#         except KeyboardInterrupt:
#             print(f"\n[{tracker.process_name}] 被用户中断")
#             tracker.shutdown()
#         except Exception as e:
#             print(f"[{tracker.process_name}] 运行出错: {e}")
#             tracker.shutdown()
#     else:
#         print(f"[{tracker.process_name}] 启动失败")
"""
多车辆位置发布示例 - 展示如何为多个车辆发送位置信息
"""
import json
import time
import paho.mqtt.client as mqtt


class MultiVehiclePublisher:
    def __init__(self, broker_host='localhost', broker_port=1883):
        self.client = mqtt.Client()
        self.client.connect(broker_host, broker_port, 60)
        self.client.loop_start()

    def publish_vehicle_position(self, camera_id, vehicle_id, x_ratio, y_ratio):
        """
        发布单个车辆的位置信息

        Args:
            camera_id: 摄像头ID (如 'camera1')
            vehicle_id: 车辆唯一ID (如 'truck_001')
            x_ratio: 归一化X坐标 (0-1)
            y_ratio: 归一化Y坐标 (0-1)
        """
        topic = f"{camera_id}/truck_adjust"

        message = {
            'order': 'Update_Truck_fake_Coords',
            'info': [x_ratio, y_ratio],
            'vehicleId': vehicle_id,
            'timestamp': time.time()
        }

        self.client.publish(topic, json.dumps(message))
        print(f"发布车辆 {vehicle_id} 位置到 {camera_id}: ({x_ratio:.4f}, {y_ratio:.4f})")

    def publish_multiple_vehicles(self, camera_id, vehicles_data):
        """
        发布多个车辆的位置信息

        Args:
            camera_id: 摄像头ID
            vehicles_data: 车辆数据列表，格式为:
                [
                    {'vehicle_id': 'truck_001', 'x': 0.3, 'y': 0.5},
                    {'vehicle_id': 'truck_002', 'x': 0.6, 'y': 0.7},
                    ...
                ]
        """
        for vehicle in vehicles_data:
            self.publish_vehicle_position(
                camera_id,
                vehicle['vehicle_id'],
                vehicle['x'],
                vehicle['y']
            )

    def remove_vehicle(self, camera_id, vehicle_id):
        """
        移除指定车辆

        Args:
            camera_id: 摄像头ID
            vehicle_id: 要移除的车辆ID
        """
        topic = f"{camera_id}/truck_adjust"

        message = {
            'order': 'Remove_Vehicle',
            'vehicleId': vehicle_id,
            'timestamp': time.time()
        }

        self.client.publish(topic, json.dumps(message))
        print(f"发送移除车辆指令: {vehicle_id}")

    def disconnect(self):
        self.client.loop_stop()
        self.client.disconnect()


# 使用示例
if __name__ == '__main__':
    publisher = MultiVehiclePublisher()

    try:
        # 示例1: 发布单个车辆
        publisher.publish_vehicle_position('camera1', 'truck_001', 0.3, 0.5)

        time.sleep(1)

        # 示例2: 发布多个车辆
        vehicles = [
            {'vehicle_id': 'truck_001', 'x': 0.35, 'y': 0.52},
            {'vehicle_id': 'truck_002', 'x': 0.65, 'y': 0.48},
            {'vehicle_id': 'truck_003', 'x': 0.45, 'y': 0.62},
        ]
        publisher.publish_multiple_vehicles('camera1', vehicles)

        time.sleep(2)

        # 示例3: 移除车辆
        publisher.remove_vehicle('camera1', 'truck_003')

    finally:
        publisher.disconnect()
