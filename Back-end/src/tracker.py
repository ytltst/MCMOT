"""单摄像头跟踪器工作进程。"""

import base64
import json
import os
import time

os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import cv2
import torch
from ultralytics import YOLO

from model.Deepsort.deepsort_tracker import DeepSort
from src.config import DEEPSORT_CONFIG, REDIS_KEYS, RUNTIME_CONFIG, YOLO_CONFIG
from src.redis_client import RedisClient


class FrameDispatcher:
    """跳过中间帧，只解码本轮需要识别的画面。"""

    def __init__(self, cap, frame_interval):
        self.cap = cap
        self.frame_interval = max(1, int(frame_interval))
        self.source_frame_index = -1

    def read_next(self):
        while True:
            grabbed = self.cap.grab()
            if not grabbed:
                return False, None, self.source_frame_index

            self.source_frame_index += 1
            if self.source_frame_index % self.frame_interval != 0:
                continue

            ret, frame = self.cap.retrieve()
            return ret, frame, self.source_frame_index

    def reset(self):
        self.source_frame_index = -1

    def read_at(self, source_frame_index):
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, int(source_frame_index))
        ret, frame = self.cap.read()
        if ret:
            self.source_frame_index = int(source_frame_index)
        return ret, frame, self.source_frame_index


class TrackerWorker:
    def __init__(self, camera_config):
        self.camera_id = camera_config["camera_id"]
        self.video_path = camera_config["video_path"]
        self.process_name = camera_config.get("tracker_process_name", f"TrackerWorker_{self.camera_id}")

        self.model = None
        self.yolo_device = "cpu"
        self.tracker = None
        self.redis_client = None
        self.cap = None
        self.total_frames = 0
        self.frame_count = 0
        self.running = False
        self.last_console_log_at = 0.0
        self.last_source_frame_index = -1

        self.track_colors = {}
        self.color_palette = [
            (0, 255, 0), (255, 0, 0), (0, 0, 255), (255, 255, 0),
            (0, 255, 255), (255, 0, 255), (128, 255, 0), (255, 128, 0),
            (0, 128, 255), (128, 0, 255), (255, 128, 128), (128, 255, 128),
        ]

        print(f"[{self.process_name}] 初始化完成，摄像头 {self.camera_id}", flush=True)

    def resolve_yolo_device(self):
        configured_device = str(YOLO_CONFIG.get("device", "auto")).strip()
        if configured_device and configured_device.lower() != "auto":
            if configured_device.startswith("cuda") and not torch.cuda.is_available():
                print(f"[{self.process_name}] 未检测到可用 GPU，YOLO 自动改用 CPU", flush=True)
                return "cpu"
            if configured_device.startswith("cuda"):
                try:
                    device_index = int(configured_device.split(":", 1)[1]) if ":" in configured_device else 0
                except ValueError:
                    device_index = 0

                cuda_count = torch.cuda.device_count()
                if device_index < 0 or device_index >= cuda_count:
                    fallback_device = "cuda:0" if cuda_count > 0 else "cpu"
                    print(
                        f"[{self.process_name}] 配置的 YOLO 设备 {configured_device} 不存在，"
                        f"当前可用 CUDA 设备数：{cuda_count}，自动改用 {fallback_device}",
                        flush=True,
                    )
                    return fallback_device
            return configured_device

        return "cuda:0" if torch.cuda.is_available() else "cpu"

    def startup(self):
        print(f"[{self.process_name}] 正在启动，工作目录：{os.getcwd()}", flush=True)

        try:
            self.yolo_device = self.resolve_yolo_device()
            self.model = YOLO(YOLO_CONFIG["model_path"])
            self.model.to(self.yolo_device)
            print(f"[{self.process_name}] YOLO 模型加载成功：{YOLO_CONFIG['model_path']}", flush=True)
            print(f"[{self.process_name}] YOLO 推理设备：{self.yolo_device}", flush=True)
        except Exception as exc:
            print(f"[{self.process_name}] YOLO 模型加载失败：{exc}", flush=True)
            return False

        try:
            self.tracker = DeepSort(
                max_iou_distance=DEEPSORT_CONFIG["max_iou_distance"],
                max_age=DEEPSORT_CONFIG["max_age"],
                n_init=DEEPSORT_CONFIG["n_init"],
                nms_max_overlap=DEEPSORT_CONFIG["nms_max_overlap"],
                max_cosine_distance=DEEPSORT_CONFIG["max_cosine_distance"],
                nn_budget=DEEPSORT_CONFIG["nn_budget"],
                gating_only_position=DEEPSORT_CONFIG["gating_only_position"],
                embedder=DEEPSORT_CONFIG["embedder"],
                half=DEEPSORT_CONFIG["half"],
                bgr=DEEPSORT_CONFIG["bgr"],
                embedder_gpu=DEEPSORT_CONFIG["embedder_gpu"],
                polygon=DEEPSORT_CONFIG["polygon"],
                embedder_wts=DEEPSORT_CONFIG.get("embedder_model_path"),
            )
            print(f"[{self.process_name}] DeepSORT 跟踪器初始化成功", flush=True)
            embedder_device = getattr(getattr(self.tracker, "embedder", None), "device", None)
            if embedder_device is not None:
                print(f"[{self.process_name}] DeepSORT 特征提取设备：{embedder_device}", flush=True)
        except Exception as exc:
            print(f"[{self.process_name}] DeepSORT 跟踪器初始化失败：{exc}", flush=True)
            return False

        try:
            self.redis_client = RedisClient()
        except Exception as exc:
            print(f"[{self.process_name}] Redis 连接失败：{exc}", flush=True)
            return False

        try:
            self.cap = cv2.VideoCapture(self.video_path)
            if not self.cap.isOpened():
                print(f"[{self.process_name}] 无法打开视频：{self.video_path}", flush=True)
                return False

            fps = self.cap.get(cv2.CAP_PROP_FPS)
            width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            self.total_frames = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
            print(f"[{self.process_name}] 视频打开成功：FPS={fps}，分辨率={width}x{height}", flush=True)
        except Exception as exc:
            print(f"[{self.process_name}] 视频打开失败：{exc}", flush=True)
            return False

        self.running = True
        return True

    def mark_ready_and_wait_for_sync_start(self):
        self.redis_client.mark_tracker_ready(self.camera_id, {
            "process_name": self.process_name,
            "video_path": self.video_path,
            "total_frames": self.total_frames,
        })
        print(f"[{self.process_name}] 已准备就绪，等待统一开始信号", flush=True)

        while self.running:
            sync_start_time = self.redis_client.get_sync_start_time()
            if sync_start_time is not None:
                wait_seconds = sync_start_time - time.time()
                if wait_seconds > 0:
                    time.sleep(wait_seconds)
                print(f"[{self.process_name}] 收到统一开始信号，开始时间={sync_start_time:.3f}", flush=True)
                return sync_start_time
            time.sleep(0.1)

        return time.time()

    def reset_loop_state(self, frame_dispatcher):
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        frame_dispatcher.reset()
        self.frame_count = 0
        self.track_colors.clear()
        if self.redis_client:
            self.redis_client.clear_camera_tracks(self.camera_id)
        print(f"[{self.process_name}] 视频到达结尾，已从头继续播放", flush=True)

    def detect_trucks(self, frame):
        results = self.model(
            frame,
            iou=YOLO_CONFIG["iou_threshold"],
            conf=YOLO_CONFIG["confidence_threshold"],
            device=self.yolo_device,
            half=YOLO_CONFIG.get("half", False) and self.yolo_device != "cpu",
            verbose=YOLO_CONFIG.get("verbose", False),
        )

        detections = []
        for result in results:
            boxes = result.boxes.xyxy.cpu().numpy()
            confs = result.boxes.conf.cpu().numpy()
            classes = result.boxes.cls.cpu().numpy()

            for box, conf, cls in zip(boxes, confs, classes):
                if int(cls) != YOLO_CONFIG["target_class_id"]:
                    continue
                x1, y1, x2, y2 = box.astype(int)
                width = x2 - x1
                height = y2 - y1
                if width > 0 and height > 0:
                    detections.append(([x1, y1, width, height], float(conf), YOLO_CONFIG["target_class"]))

        return detections

    @staticmethod
    def bbox_iou(box_a, box_b):
        ax1, ay1, aw, ah = box_a
        bx1, by1, bw, bh = box_b
        ax2, ay2 = ax1 + aw, ay1 + ah
        bx2, by2 = bx1 + bw, by1 + bh

        inter_x1 = max(ax1, bx1)
        inter_y1 = max(ay1, by1)
        inter_x2 = min(ax2, bx2)
        inter_y2 = min(ay2, by2)
        inter_w = max(0, inter_x2 - inter_x1)
        inter_h = max(0, inter_y2 - inter_y1)
        intersection = inter_w * inter_h
        union = aw * ah + bw * bh - intersection
        return intersection / union if union > 0 else 0

    def log_overlapping_boxes(self, label, boxes):
        threshold = RUNTIME_CONFIG["duplicate_box_log_iou"]
        if threshold <= 0 or len(boxes) < 2:
            return

        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                iou = self.bbox_iou(boxes[i], boxes[j])
                if iou >= threshold:
                    print(
                        f"[{self.process_name}] 检测框重叠排查 | 帧={self.frame_count} | "
                        f"类型={label} | IoU={iou:.3f} | 框A={boxes[i]} | 框B={boxes[j]}"
                    )

    def calculate_position(self, bbox, frame_width, frame_height):
        x1, y1, width, height = bbox
        center_x = x1 + width / 2
        center_y = y1 + height / 2
        return [round(center_x / frame_width, 4), round(center_y / frame_height, 4)]

    def save_latest_frame(self, frame, active_track_count):
        if not self.redis_client or not RUNTIME_CONFIG["save_latest_frames"]:
            return

        success, buffer = cv2.imencode(
            ".jpg",
            frame,
            [cv2.IMWRITE_JPEG_QUALITY, RUNTIME_CONFIG["frame_jpeg_quality"]],
        )
        if not success:
            print(f"[{self.process_name}] 最新画面编码失败", flush=True)
            return

        self.redis_client.save_camera_frame(self.camera_id, {
            "camera_id": int(self.camera_id),
            "frame_count": int(self.frame_count),
            "active_track_count": int(active_track_count),
            "timestamp": time.time(),
            "image": base64.b64encode(buffer).decode("ascii"),
        })
        if active_track_count > 0 and self.should_log_tracks_to_console():
            print(
                f"[{self.process_name}] 已写入最新画面，帧号={self.frame_count}，"
                f"活跃轨迹数={active_track_count}",
                flush=True,
            )

    def should_log_tracks_to_console(self):
        if not RUNTIME_CONFIG["console_track_log"]:
            return False
        now = time.time()
        if now - self.last_console_log_at < RUNTIME_CONFIG["console_track_log_interval"]:
            return False
        self.last_console_log_at = now
        return True

    def main_loop(self):
        print(f"[{self.process_name}] 开始处理视频", flush=True)

        frame_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        frame_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        show_windows = RUNTIME_CONFIG["show_windows"]
        window_name = f"Camera {self.camera_id} - Tracking"
        if show_windows:
            cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
            cv2.resizeWindow(window_name, 1280, 720)

        frame_dispatcher = FrameDispatcher(
            self.cap,
            frame_interval=RUNTIME_CONFIG["frame_dispatch_interval"],
        )
        print(
            f"[{self.process_name}] 帧分发器启动：每 {frame_dispatcher.frame_interval} 个源视频帧识别 1 帧"
            ,
            flush=True,
        )

        sync_start_time = self.mark_ready_and_wait_for_sync_start()
        next_tick = 0

        while self.running:
            target_cycle_seconds = RUNTIME_CONFIG["target_cycle_seconds"]
            elapsed_since_sync = max(0.0, time.time() - sync_start_time)
            current_tick = int(elapsed_since_sync // target_cycle_seconds) if target_cycle_seconds > 0 else next_tick
            tick = max(next_tick, current_tick)

            target_time = sync_start_time + tick * target_cycle_seconds
            wait_seconds = target_time - time.time()
            if wait_seconds > 0:
                time.sleep(wait_seconds)

            source_frame_index = tick * frame_dispatcher.frame_interval
            if self.total_frames > 0 and RUNTIME_CONFIG["loop_videos"]:
                source_frame_index = source_frame_index % self.total_frames
                if source_frame_index < self.last_source_frame_index:
                    self.reset_loop_state(frame_dispatcher)
            self.last_source_frame_index = source_frame_index

            ret, frame, source_frame_index = frame_dispatcher.read_at(source_frame_index)
            if not ret:
                print(f"[{self.process_name}] 视频处理完成，已处理到源视频帧 {self.frame_count}", flush=True)
                break

            self.frame_count = source_frame_index
            detections = self.detect_trucks(frame)
            self.log_overlapping_boxes("YOLO检测", [detection[0] for detection in detections])

            tracks = self.tracker.update_tracks(detections, frame=frame)
            active_track_ids = set()
            active_track_boxes = []
            console_rows = []
            active_key = REDIS_KEYS["active_tracks"].format(camera_id=self.camera_id)
            self.redis_client.client.delete(active_key)

            for track in tracks:
                if not track.is_confirmed() or track.time_since_update > 0:
                    continue

                ltrb = track.to_tlbr(orig=True, orig_strict=True)
                if ltrb is None:
                    continue

                track_id = int(track.track_id) if isinstance(track.track_id, str) else track.track_id
                x1, y1, x2, y2 = ltrb.astype(int)
                bbox = [int(x1), int(y1), int(x2 - x1), int(y2 - y1)]
                active_track_ids.add(track_id)
                active_track_boxes.append(bbox)

                if track_id not in self.track_colors:
                    self.track_colors[track_id] = self.color_palette[
                        len(self.track_colors) % len(self.color_palette)
                    ]

                try:
                    feature = track.get_feature()
                    feature_list = feature.tolist() if hasattr(feature, "tolist") else feature
                except Exception as exc:
                    print(f"[{self.process_name}] 读取 DeepSORT 特征失败：{exc}", flush=True)
                    continue

                if feature_list is None:
                    continue

                position = self.calculate_position(bbox, frame_width, frame_height)
                try:
                    self.redis_client.client.hset(
                        active_key,
                        str(track_id),
                        json.dumps({
                            "camera_id": int(self.camera_id),
                            "track_id": int(track_id),
                            "bbox": bbox,
                            "position": position,
                            "feature": feature_list,
                            "timestamp": time.time(),
                        }),
                    )
                except Exception as exc:
                    print(f"[{self.process_name}] 保存轨迹信息失败：{exc}", flush=True)

                console_rows.append({
                    "局部轨迹ID": track_id,
                    "检测框": bbox,
                    "位置": position,
                    "置信度": round(float(track.det_conf), 4) if track.det_conf is not None else None,
                })

                color = self.track_colors.get(track_id, (0, 255, 0))
                cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
                label = f"ID:{track_id}"
                label_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)[0]
                cv2.rectangle(frame, (x1, y1 - 25), (x1 + label_size[0] + 5, y1), color, -1)
                cv2.putText(frame, label, (x1 + 2, y1 - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
                cv2.putText(
                    frame,
                    f"({position[0]:.2f}, {position[1]:.2f})",
                    (x1, y2 + 20),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    color,
                    2,
                )

            self.log_overlapping_boxes("DeepSORT轨迹", active_track_boxes)

            if console_rows and self.should_log_tracks_to_console():
                print(
                    f"[{self.process_name}] 帧号={self.frame_count}，"
                    f"识别轨迹数={len(console_rows)}，数据={json.dumps(console_rows, ensure_ascii=False)}",
                    flush=True,
                )

            cv2.putText(
                frame,
                f"摄像头 {self.camera_id} | 帧号: {self.frame_count} | 轨迹数: {len(active_track_ids)}",
                (10, 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 0, 255),
                2,
            )

            try:
                self.save_latest_frame(frame, len(active_track_ids))
            except Exception as exc:
                print(f"[{self.process_name}] 保存最新画面失败：{exc}", flush=True)

            if show_windows:
                cv2.imshow(window_name, frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    print(f"[{self.process_name}] 收到 q 键中断", flush=True)
                    break

            next_tick = tick + 1

        if show_windows:
            cv2.destroyAllWindows()
        self.shutdown()

    def shutdown(self):
        print(f"[{self.process_name}] 正在关闭", flush=True)
        self.running = False
        if self.cap:
            self.cap.release()
        if self.redis_client:
            try:
                self.redis_client.clear_camera_tracks(self.camera_id)
            except Exception as exc:
                print(f"[{self.process_name}] 清理 Redis 数据失败：{exc}", flush=True)
        print(f"[{self.process_name}] 已停止", flush=True)


def run_tracker(camera_config):
    tracker = TrackerWorker(camera_config)
    if tracker.startup():
        try:
            tracker.main_loop()
        except KeyboardInterrupt:
            print(f"\n[{tracker.process_name}] 收到中断信号", flush=True)
            tracker.shutdown()
        except Exception as exc:
            print(f"[{tracker.process_name}] 运行出错：{exc}", flush=True)
            tracker.shutdown()
    else:
        print(f"[{tracker.process_name}] 启动失败", flush=True)
