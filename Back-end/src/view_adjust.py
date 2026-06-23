"""Cesium 前端固定摄像头视角调参窗口。"""

import base64
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from io import BytesIO
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from src.config import WEBSOCKET_CONFIG


CAMERA_TARGETS = ["camera1", "camera2", "camera3"]

ORDER_GROUPS = [
    ("定位/保存", [
        ("定位到该摄像头", "camera_focus_saved"),
        ("保存位置", "camera_save_position"),
    ]),
    ("视角俯仰/转向", [
        ("向下看", "camera_lookDown"),
        ("向上看", "camera_lookUp"),
        ("向左转", "camera_lookLeft"),
        ("向右转", "camera_lookRight"),
    ]),
    ("空间平移", [
        ("下移", "camera_moveDown"),
        ("上移", "camera_moveUp"),
        ("左移", "camera_moveLeft"),
        ("右移", "camera_moveRight"),
    ]),
    ("前后移动", [
        ("前进", "camera_moveForward"),
        ("后退", "camera_moveBackward"),
    ]),
]


class ViewAdjustWindow:
    def __init__(self):
        self.url = WEBSOCKET_CONFIG["url"]
        self.project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.workspace_root = os.path.dirname(self.project_root)
        self.frontend_app_path = os.path.join(self.workspace_root, "Front-end", "src", "App.vue")
        self.log_dir = os.path.join(self.project_root, "logs")
        self.camera_message_log = os.path.join(self.log_dir, "camera_view_messages.jsonl")
        self.camera_params_path = os.path.join(self.log_dir, "camera_view_params_latest.json")

        self.connection = None
        self.websocket = None
        self.connection_lock = threading.Lock()
        self.running = True
        self.relay_process = None
        self.relay_start_attempted = False
        self.frontend_connected = False
        self.latest_params = None
        self.frontend_image = None
        self.monitor_image = None
        self.latest_photo = None

        self.root = tk.Tk()
        self.root.title("Cesium 固定摄像头视角调参")
        self.root.geometry("1180x760")
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.target_var = tk.StringVar(value=CAMERA_TARGETS[0])
        self.status_var = tk.StringVar(value="正在连接 WebSocket 中转服务...")
        self.last_message_var = tk.StringVar(value="尚未发送命令")
        self.params_text_var = tk.StringVar(value="点击“保存位置”后，会把当前画面位置写入 App.vue。")
        self.overlay_alpha_var = tk.DoubleVar(value=0.45)

        self.build_ui()
        self.start_receiver_thread()

    def build_ui(self):
        self.root.columnconfigure(0, weight=3)
        self.root.columnconfigure(1, weight=2)
        self.root.rowconfigure(0, weight=1)

        preview = ttk.LabelFrame(self.root, text="前端画面 / 监控画面叠加预览", padding=8)
        preview.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        preview.columnconfigure(0, weight=1)
        preview.rowconfigure(0, weight=1)
        self.image_label = ttk.Label(preview, text="等待前端截图...", anchor="center")
        self.image_label.grid(row=0, column=0, sticky="nsew")

        panel = ttk.Frame(self.root, padding=(0, 10, 10, 10))
        panel.grid(row=0, column=1, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)

        target_row = ttk.LabelFrame(panel, text="目标固定摄像头", padding=8)
        target_row.grid(row=0, column=0, sticky="ew")
        target_row.columnconfigure(1, weight=1)
        ttk.Label(target_row, text="摄像头").grid(row=0, column=0, padx=(0, 8))
        self.target_box = ttk.Combobox(
            target_row,
            textvariable=self.target_var,
            values=CAMERA_TARGETS,
            state="readonly",
            width=18,
        )
        self.target_box.grid(row=0, column=1, sticky="ew")
        ttk.Button(target_row, text="刷新连接", command=self.refresh_frontends).grid(row=0, column=2, padx=(8, 0))

        media_row = ttk.LabelFrame(panel, text="监控画面对照", padding=8)
        media_row.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        media_row.columnconfigure(1, weight=1)
        ttk.Button(media_row, text="导入监控画面", command=self.import_monitor_image).grid(row=0, column=0, sticky="ew")
        ttk.Scale(
            media_row,
            from_=0.0,
            to=1.0,
            variable=self.overlay_alpha_var,
            command=lambda _value: self.update_preview(),
        ).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(media_row, text="清除", command=self.clear_monitor_image).grid(row=0, column=2, sticky="ew")

        button_area = ttk.Frame(panel)
        button_area.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        button_area.columnconfigure((0, 1), weight=1)
        for group_index, (title, buttons) in enumerate(ORDER_GROUPS):
            section = ttk.LabelFrame(button_area, text=title, padding=8)
            section.grid(
                row=group_index // 2,
                column=group_index % 2,
                sticky="nsew",
                padx=(0, 8) if group_index % 2 == 0 else (0, 0),
                pady=(0, 8),
            )
            section.columnconfigure((0, 1), weight=1)
            for index, (label, order) in enumerate(buttons):
                ttk.Button(
                    section,
                    text=label,
                    command=lambda selected_order=order: self.send_order(selected_order),
                ).grid(row=index // 2, column=index % 2, sticky="ew", padx=3, pady=3)

        params = ttk.LabelFrame(panel, text="最新保存的 CAMERA_VIEW_PARAMS 数据", padding=8)
        params.grid(row=3, column=0, sticky="nsew", pady=(0, 8))
        params.columnconfigure(0, weight=1)
        params.rowconfigure(0, weight=1)
        self.params_text = tk.Text(params, height=10, wrap="none")
        self.params_text.grid(row=0, column=0, sticky="nsew")
        self.params_text.insert("1.0", self.params_text_var.get())

        status = ttk.LabelFrame(panel, text="状态", padding=8)
        status.grid(row=4, column=0, sticky="ew")
        ttk.Label(status, textvariable=self.status_var, anchor="w").pack(fill="x")
        ttk.Label(status, textvariable=self.last_message_var, anchor="w").pack(fill="x", pady=(4, 0))

    def start_receiver_thread(self):
        try:
            import websocket

            self.websocket = websocket
        except Exception:
            self.status_var.set("未安装 websocket-client，无法发送调参命令。")
            return

        thread = threading.Thread(target=self.receiver_loop, daemon=True)
        thread.start()

    def receiver_loop(self):
        while self.running:
            if not self.ensure_connection():
                time.sleep(1.0)
                continue

            try:
                with self.connection_lock:
                    connection = self.connection
                message = connection.recv()
                self.handle_message(message)
            except (socket.timeout, TimeoutError):
                continue
            except Exception as exc:
                if self.is_websocket_timeout(exc):
                    continue
                self.close_connection()
                self.set_status("WebSocket 已断开，正在重连...")
                time.sleep(1.0)

    def is_websocket_timeout(self, exc):
        timeout_exception = getattr(self.websocket, "WebSocketTimeoutException", None)
        return timeout_exception is not None and isinstance(exc, timeout_exception)

    def ensure_connection(self):
        with self.connection_lock:
            if self.connection:
                return True

        try:
            connection = self.websocket.create_connection(
                self.url,
                timeout=WEBSOCKET_CONFIG["connect_timeout_seconds"],
            )
            connection.settimeout(1.0)
            with self.connection_lock:
                self.connection = connection
            self.set_status(f"已连接 WebSocket 中转：{self.url}")
            self.send_payload({"type": "register_request"}, ensure_ready=False)
            return True
        except Exception as exc:
            if not self.relay_start_attempted:
                self.start_relay_process()
                self.set_status("WebSocket 中转未启动，已尝试自动启动，请稍等...")
            else:
                self.set_status(f"未连接 WebSocket 中转：{exc}")
            return False

    def start_relay_process(self):
        self.relay_start_attempted = True
        command = [sys.executable, "-u", "-m", "src.websocket_relay"]
        try:
            self.relay_process = subprocess.Popen(
                command,
                cwd=self.project_root,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except Exception as exc:
            self.set_status(f"自动启动 WebSocket 中转失败：{exc}")

    def close_connection(self):
        with self.connection_lock:
            connection = self.connection
            self.connection = None
        if connection:
            try:
                connection.close()
            except Exception:
                pass

    def refresh_frontends(self):
        self.frontend_connected = False
        self.last_message_var.set("正在请求前端重新注册...")
        self.send_payload({"type": "register_request"})
        self.root.after(1200, self.finish_refresh_frontends)

    def finish_refresh_frontends(self):
        self.target_box["values"] = CAMERA_TARGETS
        if self.target_var.get() not in CAMERA_TARGETS:
            self.target_var.set(CAMERA_TARGETS[0])
        if not self.frontend_connected:
            self.last_message_var.set("已连接中转，但还没有收到前端注册；请确认浏览器页面已打开并刷新。")

    def camera_id_from_target(self, target):
        match = re.search(r"([1-3])$", str(target))
        return int(match.group(1)) if match else 1

    def send_order(self, order):
        selected_target = self.target_var.get()
        if selected_target not in CAMERA_TARGETS:
            messagebox.showwarning("未选择目标", "请先选择 camera1、camera2 或 camera3。")
            return

        payload = {
            "type": "view_adjust",
            "target": selected_target,
            "camera_id": self.camera_id_from_target(selected_target),
            "order": order,
            "timestamp": time.time(),
        }
        if self.send_payload(payload):
            self.last_message_var.set(
                f"已发送：{payload['target']} / {payload['order']} / {time.strftime('%H:%M:%S')}"
            )

    def send_payload(self, payload, ensure_ready=True):
        if ensure_ready and not self.ensure_connection():
            self.last_message_var.set("发送失败：WebSocket 中转未连接")
            return False
        try:
            with self.connection_lock:
                if not self.connection:
                    return False
                self.connection.send(json.dumps(payload, ensure_ascii=False))
            return True
        except Exception as exc:
            self.close_connection()
            self.last_message_var.set(f"发送失败：{exc}")
            return False

    def handle_message(self, message):
        try:
            payload = json.loads(message)
        except Exception:
            return

        message_type = payload.get("type")
        if message_type == "frontend_register":
            self.frontend_connected = True
            available_cameras = payload.get("available_cameras") or [1, 2, 3]
            values = [f"camera{camera_id}" for camera_id in available_cameras if int(camera_id) in {1, 2, 3}]
            if values:
                self.root.after(0, lambda: self.target_box.configure(values=values))
                if self.target_var.get() not in values:
                    self.root.after(0, lambda: self.target_var.set(values[0]))
            self.last_message_var.set(f"前端已连接：{payload.get('client_name', '-')}")
            return

        if message_type == "view_screenshot":
            self.save_camera_message(payload)
            self.root.after(0, lambda: self.show_screenshot(payload))
            return

        if message_type in {"camera_position", "camera_params", "camera_info"}:
            self.save_camera_message(payload)
            self.latest_params = payload
            self.root.after(0, lambda: self.show_camera_params(payload))
            self.root.after(0, lambda: self.write_latest_params_to_app(show_message=False))

    def save_camera_message(self, payload):
        os.makedirs(self.log_dir, exist_ok=True)
        payload.setdefault("received_at", time.time())
        with open(self.camera_message_log, "a", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False) + "\n")
        if payload.get("type") in {"camera_position", "camera_params", "camera_info"}:
            with open(self.camera_params_path, "w", encoding="utf-8") as file:
                json.dump(payload, file, ensure_ascii=False, indent=2)

    def show_screenshot(self, payload):
        image_data = payload.get("image")
        if not image_data:
            return
        try:
            self.frontend_image = Image.open(BytesIO(base64.b64decode(image_data))).convert("RGB")
            self.update_preview()
            self.last_message_var.set(f"已收到前端截图：{time.strftime('%H:%M:%S')}")
        except Exception as exc:
            self.last_message_var.set(f"截图解析失败：{exc}")

    def update_preview(self):
        if not self.frontend_image:
            return

        image = self.frontend_image.copy()
        image.thumbnail((800, 660), Image.Resampling.LANCZOS)

        if self.monitor_image:
            monitor = self.monitor_image.copy().convert("RGB").resize(image.size, Image.Resampling.LANCZOS)
            alpha = max(0.0, min(1.0, float(self.overlay_alpha_var.get())))
            image = Image.blend(image, monitor, alpha)

        self.latest_photo = ImageTk.PhotoImage(image)
        self.image_label.configure(image=self.latest_photo, text="")

    def import_monitor_image(self):
        file_path = filedialog.askopenfilename(
            title="选择监控画面",
            filetypes=[
                ("图片/视频", "*.png *.jpg *.jpeg *.bmp *.webp *.mp4 *.avi *.mov *.mkv"),
                ("所有文件", "*.*"),
            ],
        )
        if not file_path:
            return

        try:
            self.monitor_image = self.load_monitor_frame(file_path)
            self.update_preview()
            self.last_message_var.set(f"已导入监控画面：{os.path.basename(file_path)}")
        except Exception as exc:
            messagebox.showerror("导入失败", f"无法导入监控画面：{exc}")

    def load_monitor_frame(self, file_path):
        suffix = os.path.splitext(file_path)[1].lower()
        if suffix in {".mp4", ".avi", ".mov", ".mkv"}:
            try:
                import cv2
            except Exception as exc:
                raise RuntimeError("导入视频需要 opencv-python") from exc

            capture = cv2.VideoCapture(file_path)
            if not capture.isOpened():
                raise RuntimeError("视频无法打开")
            ok, frame = capture.read()
            capture.release()
            if not ok:
                raise RuntimeError("无法读取视频画面")
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            return Image.fromarray(frame)

        return Image.open(file_path).convert("RGB")

    def clear_monitor_image(self):
        self.monitor_image = None
        self.update_preview()
        self.last_message_var.set("已清除监控画面叠加。")

    def show_camera_params(self, payload):
        snippet = self.build_camera_params_snippet(payload)
        self.params_text.delete("1.0", "end")
        self.params_text.insert("1.0", snippet)
        self.last_message_var.set(
            f"已保存并写入：camera{self.camera_id_from_payload(payload)} / {time.strftime('%H:%M:%S')}"
        )

    def build_camera_params_snippet(self, payload):
        params = payload.get("cameraParams") or payload.get("camera_params") or payload
        position = params.get("position") or params.get("cameraPosition") or {}
        camera_id = self.camera_id_from_payload(payload)
        required = ["x", "y", "z"]
        if not all(key in position for key in required):
            return json.dumps(payload, ensure_ascii=False, indent=2)

        return (
            f"{camera_id}: {{\n"
            f"  position: new Cesium.Cartesian3({position['x']}, {position['y']}, {position['z']}),\n"
            f"  heading: {params.get('heading')},\n"
            f"  pitch: {params.get('pitch')},\n"
            f"  roll: {params.get('roll')},\n"
            f"  clientWidth: {params.get('clientWidth')},\n"
            f"  clientHeight: {params.get('clientHeight')},\n"
            f"}},"
        )

    @staticmethod
    def camera_id_from_payload(payload):
        camera_id = payload.get("camera_id") or payload.get("cameraId")
        if camera_id:
            return int(camera_id)
        target = str(payload.get("target") or "")
        match = re.search(r"([1-3])$", target)
        return int(match.group(1)) if match else 1

    def write_latest_params_to_app(self, show_message=True):
        if not self.latest_params:
            if show_message:
                messagebox.showwarning("没有参数", "还没有收到前端回传的摄像头参数。")
            return
        if not os.path.exists(self.frontend_app_path):
            if show_message:
                messagebox.showerror("找不到 App.vue", f"无法找到 {self.frontend_app_path}")
            return

        camera_id = self.camera_id_from_payload(self.latest_params)
        entry = self.build_camera_params_snippet(self.latest_params)
        if "new Cesium.Cartesian3" not in entry:
            if show_message:
                messagebox.showerror("参数不完整", "最新消息里没有完整的 Cesium 摄像头参数。")
            return

        with open(self.frontend_app_path, "r", encoding="utf-8") as file:
            content = file.read()

        pattern = re.compile(
            rf"(\s*){camera_id}:\s*\{{.*?\n\1\}},",
            re.DOTALL,
        )
        match = pattern.search(content)
        if not match:
            if show_message:
                messagebox.showerror("找不到参数项", f"无法找到 CAMERA_VIEW_PARAMS 中的第 {camera_id} 项。")
            return

        indent = match.group(1)
        replacement = "\n".join(f"{indent}{line}" if line else line for line in entry.splitlines())
        updated = content[:match.start()] + replacement + content[match.end():]

        with open(self.frontend_app_path, "w", encoding="utf-8", newline="") as file:
            file.write(updated)

        self.last_message_var.set(f"已写入 App.vue：CAMERA_VIEW_PARAMS[{camera_id}]")
        if show_message:
            messagebox.showinfo("写入完成", f"已把 CAMERA_VIEW_PARAMS[{camera_id}] 写入 App.vue。")

    def set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(text))

    def close(self):
        self.running = False
        self.close_connection()
        if self.relay_process and self.relay_process.poll() is None:
            try:
                self.relay_process.terminate()
            except Exception:
                pass
        time.sleep(0.05)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ViewAdjustWindow().run()
