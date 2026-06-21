import base64
import json
import os
import subprocess
import sys
import time
import tkinter as tk
from datetime import datetime
from io import BytesIO
from tkinter import ttk

from PIL import Image, ImageTk

from src.config import CAMERA_CONFIGS, REDIS_KEYS, WEBSOCKET_CONFIG
from src.redis_client import RedisClient


class OptionalWebSocketPublisher:
    def __init__(self):
        self.enabled = WEBSOCKET_CONFIG["enabled"]
        self.url = WEBSOCKET_CONFIG["url"]
        self.connect_timeout = WEBSOCKET_CONFIG["connect_timeout_seconds"]
        self.send_interval = WEBSOCKET_CONFIG["send_interval_seconds"]
        self.connection = None
        self.last_attempt_at = 0.0
        self.last_sent_at = 0.0
        self.status = "未连接"
        try:
            import websocket

            self.websocket = websocket
        except Exception:
            self.websocket = None
            self.status = "未安装 websocket-client"

    def close(self):
        if self.connection:
            try:
                self.connection.close()
            except Exception:
                pass
        self.connection = None

    def connect_if_needed(self):
        if not self.enabled:
            self.status = "未启用"
            return False
        if self.websocket is None:
            self.status = "未安装 websocket-client"
            return False
        if self.connection:
            return True

        now = time.time()
        if now - self.last_attempt_at < 3.0:
            return False
        self.last_attempt_at = now

        try:
            self.connection = self.websocket.create_connection(
                self.url,
                timeout=self.connect_timeout,
            )
            self.status = "已连接"
            print(f"[WebSocket] 已连接前端：{self.url}", flush=True)
            return True
        except Exception:
            self.connection = None
            self.status = "未连接"
            return False

    def publish(self, payload):
        now = time.time()
        if now - self.last_sent_at < self.send_interval:
            return
        if not self.connect_if_needed():
            return

        try:
            self.connection.send(json.dumps(payload, ensure_ascii=False))
            self.last_sent_at = now
            self.status = "已连接"
        except Exception:
            self.close()
            self.status = "未连接"


class BackendWindow:
    def __init__(self, refresh_ms=100):
        self.redis_client = RedisClient()
        self.project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.refresh_ms = refresh_ms
        self.root = tk.Tk()
        self.root.title("MCMOT 后端监控")
        self.root.geometry("1500x900")
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.running = True
        self.photo_refs = {}
        self.camera_views = {}
        self.track_tree = None
        self.vehicle_tree = None
        self.status_var = tk.StringVar(value="正在启动...")
        self.backend_processes = []
        self.old_vehicle_ids = set()
        self.websocket_publisher = OptionalWebSocketPublisher()

        self.build_ui()
        self.start_backend()
        self.refresh()

    def start_backend(self):
        deleted_keys = self.redis_client.clear_runtime_state()
        self.status_var.set(f"已清理旧的 Redis 运行缓存：{deleted_keys} 个键")

        commands = [
            ("WebSocket中转服务", [sys.executable, "-u", "-m", "src.websocket_relay"]),
            ("摄像头管理进程", [sys.executable, "-u", "-m", "src.camera_worker"]),
            ("重识别匹配进程", [sys.executable, "-u", "-m", "src.reid_matcher"]),
        ]
        for name, command in commands:
            process = subprocess.Popen(command, cwd=self.project_root)
            self.backend_processes.append((name, process))
            print(f"[后端监控窗口] 已启动{name}，PID={process.pid}", flush=True)

    def open_view_adjust_window(self):
        command = [sys.executable, "-u", "-m", "src.view_adjust_window"]
        process = subprocess.Popen(command, cwd=self.project_root)
        self.backend_processes.append(("摄像头视角调整窗口", process))
        print(f"[后端监控窗口] 已启动摄像头视角调整窗口，PID={process.pid}", flush=True)

    def stop_backend(self):
        for name, process in self.backend_processes:
            if process.poll() is None:
                print(f"[后端监控窗口] 正在停止{name}，PID={process.pid}", flush=True)
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    process.terminate()

        for name, process in self.backend_processes:
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                print(f"[后端监控窗口] 强制结束{name}，PID={process.pid}", flush=True)
                process.kill()
                process.wait(timeout=3)

        self.backend_processes.clear()

    def build_ui(self):
        self.root.columnconfigure(0, weight=3)
        self.root.columnconfigure(1, weight=2)
        self.root.rowconfigure(0, weight=1)

        camera_frame = ttk.Frame(self.root, padding=8)
        camera_frame.grid(row=0, column=0, sticky="nsew")
        camera_frame.columnconfigure(0, weight=1)
        camera_frame.rowconfigure((0, 1, 2), weight=1)

        for row_index, camera_config in enumerate(CAMERA_CONFIGS[:3]):
            camera_id = camera_config["camera_id"]
            section = ttk.LabelFrame(camera_frame, text=f"摄像头 {camera_id}", padding=6)
            section.grid(row=row_index, column=0, sticky="nsew", pady=(0, 8))
            section.columnconfigure(0, weight=1)
            section.rowconfigure(0, weight=1)

            image_label = ttk.Label(section, anchor="center")
            image_label.grid(row=0, column=0, sticky="nsew")
            info_var = tk.StringVar(value="暂无画面")
            info_label = ttk.Label(section, textvariable=info_var, anchor="w")
            info_label.grid(row=1, column=0, sticky="ew", pady=(4, 0))
            self.camera_views[camera_id] = {
                "image_label": image_label,
                "info_var": info_var,
            }

        data_frame = ttk.Frame(self.root, padding=(0, 8, 8, 8))
        data_frame.grid(row=0, column=1, sticky="nsew")
        data_frame.columnconfigure(0, weight=1)
        data_frame.rowconfigure(0, weight=1)
        data_frame.rowconfigure(1, weight=1)
        data_frame.rowconfigure(2, weight=0)

        track_section = ttk.LabelFrame(data_frame, text="跟踪器输出", padding=6)
        track_section.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        track_section.columnconfigure(0, weight=1)
        track_section.rowconfigure(0, weight=1)
        self.track_tree = self.create_tree(
            track_section,
            ("camera", "track", "vehicle", "status", "position", "bbox", "time"),
            ("摄像头ID", "跟踪ID", "全局ID", "身份状态", "位置", "检测框", "时间"),
        )

        vehicle_section = ttk.LabelFrame(data_frame, text="重识别车辆输出", padding=6)
        vehicle_section.grid(row=1, column=0, sticky="nsew")
        vehicle_section.columnconfigure(0, weight=1)
        vehicle_section.rowconfigure(0, weight=1)
        self.vehicle_tree = self.create_tree(
            vehicle_section,
            ("vehicle", "usage", "id_type", "camera", "track", "position", "time"),
            ("全局ID", "使用状态", "ID类型", "当前摄像头ID", "当前跟踪ID", "位置", "更新时间"),
        )

        control_frame = ttk.Frame(data_frame)
        control_frame.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(
            control_frame,
            text="打开摄像头视角调整窗口",
            command=self.open_view_adjust_window,
        ).pack(side="left")

        status_label = ttk.Label(self.root, textvariable=self.status_var, anchor="w", padding=(8, 4))
        status_label.grid(row=1, column=0, columnspan=2, sticky="ew")

    @staticmethod
    def create_tree(parent, columns, headings):
        tree = ttk.Treeview(parent, columns=columns, show="headings", height=10)
        for column, heading in zip(columns, headings):
            tree.heading(column, text=heading)
            width = 150 if column in {"vehicle", "status", "bbox"} else 95
            tree.column(column, width=width, anchor="center")
        tree.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)
        return tree

    @staticmethod
    def format_time(timestamp):
        if not timestamp:
            return "-"
        return datetime.fromtimestamp(float(timestamp)).strftime("%H:%M:%S")

    @staticmethod
    def fit_image(image, max_width=820, max_height=230):
        image.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)
        return image

    def read_frame_payload(self, camera_id):
        camera_id = int(camera_id)
        key = REDIS_KEYS["latest_frame"].format(camera_id=camera_id)
        raw_payload = self.redis_client.client.get(key)
        if not raw_payload:
            return None
        return json.loads(raw_payload)

    def active_track_count(self, camera_id):
        camera_id = int(camera_id)
        active_key = REDIS_KEYS["active_tracks"].format(camera_id=camera_id)
        return self.redis_client.client.hlen(active_key)

    def update_camera_images(self):
        for camera_config in CAMERA_CONFIGS[:3]:
            camera_id = camera_config["camera_id"]
            view = self.camera_views[camera_id]
            payload = self.read_frame_payload(camera_id)
            if not payload or not payload.get("image"):
                active_count = self.active_track_count(camera_id)
                view["info_var"].set(
                    f"暂无画面数据 | Redis 当前活跃轨迹数：{active_count}"
                )
                continue

            image_bytes = base64.b64decode(payload["image"])
            image = Image.open(BytesIO(image_bytes)).convert("RGB")
            image = self.fit_image(image)
            photo = ImageTk.PhotoImage(image)
            self.photo_refs[camera_id] = photo
            view["image_label"].configure(image=photo)
            view["info_var"].set(
                f"帧号 {payload.get('frame_count')} | "
                f"活跃轨迹 {payload.get('active_track_count', 0)} | "
                f"{self.format_time(payload.get('timestamp'))}"
            )

    def read_active_tracks(self):
        rows = []
        for camera_config in CAMERA_CONFIGS[:3]:
            camera_id = camera_config["camera_id"]
            active_key = REDIS_KEYS["active_tracks"].format(camera_id=camera_id)
            for track_id, track_json in self.redis_client.client.hgetall(active_key).items():
                data = json.loads(track_json)
                local_track_id = data.get("track_id", track_id)
                vehicle_id = self.redis_client.get_global_id_mapping(camera_id, local_track_id) or "-"
                identity_status = self.redis_client.get_identity_status(camera_id, local_track_id) or "等待重识别"
                rows.append((
                    data.get("camera_id"),
                    local_track_id,
                    vehicle_id,
                    identity_status,
                    data.get("position"),
                    data.get("bbox"),
                    f"{self.format_time(data.get('timestamp'))} ({time.time() - float(data.get('timestamp', 0)):.1f}s)",
                ))
        rows.sort(key=lambda item: (int(item[0] or 0), int(item[1] or 0)))
        return rows

    def read_vehicle_positions(self):
        pattern = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id="*")
        rows = []
        active_vehicle_ids = self.read_active_vehicle_ids()
        for key in self.redis_client.client.scan_iter(match=pattern):
            raw_payload = self.redis_client.client.get(key)
            if not raw_payload:
                continue
            data = json.loads(raw_payload)
            vehicle_id = data.get("vehicle_id")
            is_active = vehicle_id in active_vehicle_ids
            if not is_active:
                self.old_vehicle_ids.add(vehicle_id)
            id_type = "旧ID" if vehicle_id in self.old_vehicle_ids else "新ID"
            rows.append((
                vehicle_id,
                "正在使用" if is_active else "未被当前轨迹使用",
                id_type,
                data.get("camera_id"),
                data.get("track_id"),
                data.get("position"),
                self.format_time(data.get("timestamp")),
            ))
        rows.sort(key=lambda item: (int(item[3] or 0), str(item[0])))
        return rows

    def read_active_vehicle_ids(self):
        active_vehicle_ids = set()
        for camera_config in CAMERA_CONFIGS[:3]:
            camera_id = camera_config["camera_id"]
            active_key = REDIS_KEYS["active_tracks"].format(camera_id=camera_id)
            for track_id in self.redis_client.client.hkeys(active_key):
                vehicle_id = self.redis_client.get_global_id_mapping(camera_id, track_id)
                if vehicle_id:
                    active_vehicle_ids.add(vehicle_id)
        return active_vehicle_ids

    def build_websocket_payload(self, track_rows, vehicle_rows):
        return {
            "type": "mcmot_backend_snapshot",
            "timestamp": time.time(),
            "tracks": [
                {
                    "camera_id": row[0],
                    "track_id": row[1],
                    "vehicle_id": row[2],
                    "identity_status": row[3],
                    "position": row[4],
                    "bbox": row[5],
                    "time": row[6],
                }
                for row in track_rows
            ],
            "vehicles": [
                {
                    "vehicle_id": row[0],
                    "usage_status": row[1],
                    "id_type": row[2],
                    "camera_id": row[3],
                    "track_id": row[4],
                    "position": row[5],
                    "time": row[6],
                }
                for row in vehicle_rows
            ],
        }

    @staticmethod
    def replace_tree_rows(tree, rows):
        for item in tree.get_children():
            tree.delete(item)
        for row in rows:
            tree.insert("", "end", values=row)

    def refresh(self):
        if not self.running:
            return
        try:
            self.update_camera_images()
            track_rows = self.read_active_tracks()
            vehicle_rows = self.read_vehicle_positions()
            self.replace_tree_rows(self.track_tree, track_rows)
            self.replace_tree_rows(self.vehicle_tree, vehicle_rows)
            self.websocket_publisher.publish(self.build_websocket_payload(track_rows, vehicle_rows))
            process_status = []
            for name, process in self.backend_processes:
                state = "运行中" if process.poll() is None else f"已停止({process.returncode})"
                process_status.append(f"{name}:{state}")
            self.status_var.set(
                f"最近刷新：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | "
                f"{' | '.join(process_status)} | "
                f"WebSocket：{self.websocket_publisher.status} | Redis 摄像头编号：1、2、3"
            )
        except Exception as exc:
            self.status_var.set(f"刷新失败：{exc}")
        self.root.after(self.refresh_ms, self.refresh)

    def close(self):
        self.running = False
        self.websocket_publisher.close()
        self.stop_backend()
        time.sleep(0.05)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    BackendWindow().run()
