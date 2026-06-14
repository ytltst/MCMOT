
"""
Tracker工作进程 - 单摄像头目标追踪
每个tracker实例作为一个独立进程运行
"""
import json
import os
os.environ['KMP_DUPLICATE_LIB_OK'] = 'TRUE'
import time
import cv2
import numpy as np
from ultralytics import YOLO
from model.Deepsort.deepsort_tracker import DeepSort
from model.portreid.extract_feature import extract_feature
from src.config import YOLO_CONFIG, DEEPSORT_CONFIG, REDIS_KEYS, REID_CONFIG
from src.redis_client import RedisClient


class TrackerWorker:
    def __init__(self, camera_config):
        self.camera_id = camera_config['camera_id']
        self.video_path = camera_config['video_path']
        self.mqtt_topic = camera_config['mqtt_topic_publish']
        self.process_name = camera_config.get('tracker_process_name', f'TrackerWorker_{self.camera_id}')

        # 初始化模型
        self.model = None
        self.tracker = None
        self.redis_client = None

        # PortReID 模型（只加载一次）
        self.portreid_model_loaded = False
        self.portreid_weight_path = REID_CONFIG['portreid_weight_path']

        # 视频处理状态
        self.cap = None
        self.frame_count = 0
        self.running = False

        # 缓存已提取的特征，避免重复提取
        self.feature_cache = {}  # {track_id: {'frame_count': xxx, 'feature': xxx}}

        # 可视化颜色池
        self.track_colors = {}
        self.color_palette = [
            (0, 255, 0), (255, 0, 0), (0, 0, 255), (255, 255, 0),
            (0, 255, 255), (255, 0, 255), (128, 255, 0), (255, 128, 0),
            (0, 128, 255), (128, 0, 255), (255, 128, 128), (128, 255, 128)
        ]

        print(f"[{self.process_name}] 初始化完成 - Camera ID: {self.camera_id}")

    def startup(self):
        """启动Tracker，初始化模型和资源"""
        print(f"[{self.process_name}] 正在启动...")
        print(f"[{self.process_name}] 当前工作目录: {os.getcwd()}")
        # 初始化YOLO模型
        try:
            self.model = YOLO(YOLO_CONFIG['model_path'])
            print(f"[{self.process_name}] YOLO模型加载成功: {YOLO_CONFIG['model_path']}")
        except Exception as e:
            print(f"[{self.process_name}] YOLO模型加载失败: {e}")
            return False

        # 初始化DeepSORT跟踪器
        try:
            self.tracker = DeepSort(
                max_iou_distance=DEEPSORT_CONFIG['max_iou_distance'],
                max_age=DEEPSORT_CONFIG['max_age'],
                n_init=DEEPSORT_CONFIG['n_init'],
                nms_max_overlap=DEEPSORT_CONFIG['nms_max_overlap'],
                max_cosine_distance=DEEPSORT_CONFIG['max_cosine_distance'],
                nn_budget=DEEPSORT_CONFIG['nn_budget'],
                gating_only_position=DEEPSORT_CONFIG['gating_only_position'],
                embedder=DEEPSORT_CONFIG['embedder'],
                half=DEEPSORT_CONFIG['half'],
                bgr=DEEPSORT_CONFIG['bgr'],
                embedder_gpu=DEEPSORT_CONFIG['embedder_gpu'],
                polygon=DEEPSORT_CONFIG['polygon'],
                embedder_wts=DEEPSORT_CONFIG.get('embedder_model_path')
            )
            print(f"[{self.process_name}] DeepSORT跟踪器初始化成功")
        except Exception as e:
            print(f"[{self.process_name}] DeepSORT跟踪器初始化失败: {e}")
            return False

        # 初始化Redis客户端
        try:
            self.redis_client = RedisClient()
            print(f"[{self.process_name}] Redis客户端连接成功")
        except Exception as e:
            print(f"[{self.process_name}] Redis客户端连接失败: {e}")
            return False

        # 打开视频文件
        try:
            self.cap = cv2.VideoCapture(self.video_path)
            if not self.cap.isOpened():
                print(f"[{self.process_name}] 错误: 无法打开视频文件 {self.video_path}")
                return False

            fps = self.cap.get(cv2.CAP_PROP_FPS)
            width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            print(f"[{self.process_name}] 视频打开成功 - FPS: {fps}, 分辨率: {width}x{height}")
        except Exception as e:
            print(f"[{self.process_name}] 视频文件打开失败: {e}")
            return False

        self.running = True
        print(f"[{self.process_name}] 启动成功")
        return True

    def extract_portreid_feature(self, frame, bbox):
        """
        使用 PortReID 提取车辆特征
        """
        try:
            x1, y1, w, h = bbox
            x1, y1, x2, y2 = int(x1), int(y1), int(x1 + w), int(y1 + h)

            # 确保边界在图像范围内
            h_frame, w_frame = frame.shape[:2]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w_frame, x2), min(h_frame, y2)

            # 裁剪车辆区域
            vehicle_crop = frame[y1:y2, x1:x2]

            if vehicle_crop.size == 0:
                return None

            # 保存为临时文件
            temp_image_path = f"temp_vehicle_{self.camera_id}_{int(time.time() * 1000)}.jpg"
            cv2.imwrite(temp_image_path, vehicle_crop)

            # 使用 PortReID 提取特征
            feature = extract_feature(
                image_path=temp_image_path,
                weight_path=self.portreid_weight_path,
                normalize=True
            )

            # 删除临时文件
            if os.path.exists(temp_image_path):
                os.remove(temp_image_path)

            return feature


        except Exception as e:
            print(f"[{self.process_name}] PortReID 特征提取失败: {e}")
            return None
        finally:
            # 确保临时文件被清理（无论成功还是失败）
            if temp_image_path and os.path.exists(temp_image_path):
                try:
                    os.remove(temp_image_path)
                except Exception as e:
                    print(f"[{self.process_name}] 清理临时文件失败: {temp_image_path}, 错误: {e}")


    def detect_trucks(self, frame):
        """
        使用YOLO模型检测卡车
        """
        results = self.model(
            frame,
            iou=YOLO_CONFIG['iou_threshold'],
            conf=YOLO_CONFIG['confidence_threshold']
        )

        detections = []
        for result in results:
            boxes = result.boxes.xyxy.cpu().numpy()
            confs = result.boxes.conf.cpu().numpy()
            clss = result.boxes.cls.cpu().numpy()

            for box, conf, cls in zip(boxes, confs, clss):
                if int(cls) == YOLO_CONFIG['target_class_id']:
                    x1, y1, x2, y2 = box.astype(int)
                    w = x2 - x1
                    h = y2 - y1
                    if w > 0 and h > 0:
                        detections.append(([x1, y1, w, h], conf, 'truck'))

        return detections

    def calculate_position(self, bbox, frame_width, frame_height):
        """
        计算目标位置信息（归一化坐标）
        """
        x1, y1, w, h = bbox
        center_x = x1 + w / 2
        center_y = y1 + h / 2

        ratio_x = center_x / frame_width
        ratio_y = center_y / frame_height

        return [round(ratio_x, 4), round(ratio_y, 4)]

    def main_loop(self):
        """
        Tracker主循环 - 处理视频帧并进行目标跟踪
        """
        print(f"[{self.process_name}] 开始处理视频...")

        frame_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        frame_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        # 创建可视化窗口
        window_name = f"Camera {self.camera_id} - Tracking"
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, 1280, 720)

        while self.running:
            ret, frame = self.cap.read()
            if not ret:
                print(f"[{self.process_name}] 视频处理完成，共处理 {self.frame_count} 帧")
                break

            # 每隔N帧处理一次
            if self.frame_count % YOLO_CONFIG['process_every_n_frames'] != 0:
                self.frame_count += 1
                continue

            # 检测目标
            detections = self.detect_trucks(frame)

            # 更新跟踪器
            tracks = self.tracker.update_tracks(detections, frame=frame)

            # 获取当前活跃的 track_id 列表
            active_track_ids = set()

            # 处理每个跟踪目标
            for track in tracks:
                if not track.is_confirmed():
                    continue

                track_id = track.track_id
                ltrb = track.to_tlbr()

                # 转换边界框格式: [x1, y1, x2, y2] -> [x1, y1, w, h]
                x1, y1, x2, y2 = ltrb.astype(int)
                w = x2 - x1
                h = y2 - y1
                bbox = [x1, y1, w, h]

                # 将track_id转换为整数（如果是字符串）
                track_id_int = int(track_id) if isinstance(track_id, str) else track_id

                # 记录当前活跃的 track_id
                active_track_ids.add(track_id_int)

                # 为Track分配颜色
                if track_id_int not in self.track_colors:
                    self.track_colors[track_id_int] = self.color_palette[
                        len(self.track_colors) % len(self.color_palette)]

                # 检查是否需要重新提取特征（每30帧或首次出现）
                should_extract = False
                if track_id_int not in self.feature_cache:
                    should_extract = True
                elif self.frame_count - self.feature_cache[track_id_int]['frame_count'] >= 45:
                    should_extract = True

                if should_extract:
                    # 使用 PortReID 提取特征
                    feature = self.extract_portreid_feature(frame, bbox)

                    if feature is not None:
                        # 更新缓存
                        self.feature_cache[track_id_int] = {
                            'frame_count': self.frame_count,
                            'feature': feature
                        }
                    else:
                        # 如果提取失败，使用缓存（如果有）
                        if track_id_int in self.feature_cache:
                            feature = self.feature_cache[track_id_int]['feature']
                        else:
                            continue
                else:
                    # 使用缓存的特征
                    feature = self.feature_cache[track_id_int]['feature']

                if feature is not None:
                    # 计算位置信息
                    position = self.calculate_position(bbox, frame_width, frame_height)

                    # 转换bbox中的NumPy类型为Python原生类型
                    bbox_native = [int(x) for x in bbox]

                    # 保存特征到Redis
                    try:
                        # 保存活跃轨迹信息
                        track_info = {
                            'camera_id': int(self.camera_id),
                            'track_id': int(track_id_int),
                            'bbox': bbox_native,
                            'position': position,
                            'feature': feature.tolist(),
                            'timestamp': time.time()
                        }

                        active_key = REDIS_KEYS['active_tracks'].format(camera_id=self.camera_id)
                        self.redis_client.client.hset(
                            active_key,
                            str(track_id_int),
                            json.dumps(track_info)
                        )

                    except Exception as e:
                        print(f"[{self.process_name}] 保存轨迹信息失败: {e}")

                    # 绘制边界框
                    color = self.track_colors.get(track_id_int, (0, 255, 0))
                    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)

                    # 绘制Track ID和类别标签
                    label = f'ID:{track_id_int}'
                    label_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)[0]

                    # 绘制标签背景
                    cv2.rectangle(frame, (x1, y1 - 25), (x1 + label_size[0] + 5, y1), color, -1)

                    # 绘制标签文字
                    cv2.putText(frame, label, (x1 + 2, y1 - 8),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)

                    # 绘制位置信息
                    pos_text = f'({position[0]:.2f}, {position[1]:.2f})'
                    cv2.putText(frame, pos_text, (x1, y2 + 20),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)

            # 清理已消失的 track 的缓存
            cached_track_ids = set(self.feature_cache.keys())
            disappeared_tracks = cached_track_ids - active_track_ids
            for track_id in disappeared_tracks:
                del self.feature_cache[track_id]

            # 显示帧信息
            info_text = f"Camera {self.camera_id} | Frame: {self.frame_count} | Tracks: {len(active_track_ids)}"
            cv2.putText(frame, info_text, (10, 30),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)

            # 只显示处理过的帧
            cv2.imshow(window_name, frame)

            # 按 q 键退出
            if cv2.waitKey(1) & 0xFF == ord('q'):
                print(f"[{self.process_name}] 用户中断（按下q键）")
                break

            self.frame_count += 1

            # 控制处理速度
            time.sleep(0.01)

        # 关闭所有窗口
        cv2.destroyAllWindows()
        self.shutdown()

    def shutdown(self):
        """关闭Tracker，释放资源"""
        print(f"[{self.process_name}] 正在关闭...")
        self.running = False

        if self.cap:
            self.cap.release()

        # 清理Redis中的活跃轨迹
        if self.redis_client:
            try:
                self.redis_client.clear_camera_tracks(self.camera_id)
                print(f"[{self.process_name}] 已清理Camera {self.camera_id} 的轨迹数据")
            except Exception as e:
                print(f"[{self.process_name}] 清理Redis数据失败: {e}")

        print(f"[{self.process_name}] 已关闭")


def run_tracker(camera_config):
    """
    运行Tracker进程的入口函数
    """
    tracker = TrackerWorker(camera_config)

    if tracker.startup():
        try:
            tracker.main_loop()
        except KeyboardInterrupt:
            print(f"\n[{tracker.process_name}] 被用户中断")
            tracker.shutdown()
        except Exception as e:
            print(f"[{tracker.process_name}] 运行出错: {e}")
            tracker.shutdown()
    else:
        print(f"[{tracker.process_name}] 启动失败")
