"""Tkinter camera view adjustment window for the Cesium frontend."""

import json
import os
import threading
import time
import tkinter as tk
from tkinter import ttk

from src.config import WEBSOCKET_CONFIG


CAMERA_TARGETS = ["camera0", "camera1", "camera2"]

ORDER_GROUPS = [
    ("视角俯仰", [
        ("向下看", "camera_lookDown"),
        ("向上看", "camera_lookUp"),
        ("向左看", "camera_lookLeft"),
        ("向右看", "camera_lookRight"),
    ]),
    ("平移", [
        ("下移", "camera_moveDown"),
        ("上移", "camera_moveUp"),
        ("左移", "camera_moveLeft"),
        ("右移", "camera_moveRight"),
    ]),
    ("前后", [
        ("前进", "camera_moveForward"),
        ("后退", "camera_moveBackward"),
    ]),
    ("保存/查看", [
        ("重置并保存", "camera_reset"),
        ("请求当前参数", "camera_position"),
    ]),
]


class ViewAdjustWindow:
    def __init__(self):
        self.url = WEBSOCKET_CONFIG["url"]
        self.project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.log_dir = os.path.join(self.project_root, "logs")
        self.camera_message_log = os.path.join(self.log_dir, "camera_view_messages.jsonl")
        self.connection = None
        self.websocket = None
        self.connection_lock = threading.Lock()
        self.running = True

        self.root = tk.Tk()
        self.root.title("Cesium 摄像头视角调整")
        self.root.geometry("520x430")
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.target_var = tk.StringVar(value=CAMERA_TARGETS[0])
        self.status_var = tk.StringVar(value="正在连接 WebSocket...")
        self.last_message_var = tk.StringVar(value="尚未发送命令")

        self.build_ui()
        self.start_receiver_thread()

    def build_ui(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)

        target_row = ttk.Frame(main)
        target_row.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(target_row, text="目标摄像头：").pack(side="left")
        target_box = ttk.Combobox(
            target_row,
            textvariable=self.target_var,
            values=CAMERA_TARGETS,
            width=12,
            state="readonly",
        )
        target_box.pack(side="left")

        button_area = ttk.Frame(main)
        button_area.grid(row=1, column=0, sticky="nsew")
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
                button = ttk.Button(
                    section,
                    text=label,
                    command=lambda selected_order=order: self.send_order(selected_order),
                )
                button.grid(row=index // 2, column=index % 2, sticky="ew", padx=3, pady=3)

        status_section = ttk.LabelFrame(main, text="状态", padding=8)
        status_section.grid(row=2, column=0, sticky="ew", pady=(6, 0))
        ttk.Label(status_section, textvariable=self.status_var, anchor="w").pack(fill="x")
        ttk.Label(status_section, textvariable=self.last_message_var, anchor="w").pack(fill="x", pady=(4, 0))

    def start_receiver_thread(self):
        try:
            import websocket

            self.websocket = websocket
        except Exception:
            self.status_var.set("未安装 websocket-client，无法发送调整命令")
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
                self.save_camera_message_if_needed(message)
            except Exception:
                self.close_connection()
                self.set_status("WebSocket 已断开，正在重连...")
                time.sleep(1.0)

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
            self.set_status(f"已连接：{self.url}")
            return True
        except Exception as exc:
            self.set_status(f"未连接：{exc}")
            return False

    def close_connection(self):
        with self.connection_lock:
            connection = self.connection
            self.connection = None
        if connection:
            try:
                connection.close()
            except Exception:
                pass

    def send_order(self, order):
        if not self.ensure_connection():
            self.last_message_var.set("发送失败：WebSocket 未连接")
            return

        payload = {
            "type": "view_adjust",
            "target": self.target_var.get(),
            "order": order,
            "timestamp": time.time(),
        }
        try:
            with self.connection_lock:
                self.connection.send(json.dumps(payload, ensure_ascii=False))
            self.last_message_var.set(
                f"已发送：{payload['target']} / {payload['order']} / {time.strftime('%H:%M:%S')}"
            )
        except Exception as exc:
            self.close_connection()
            self.last_message_var.set(f"发送失败：{exc}")

    def save_camera_message_if_needed(self, message):
        try:
            payload = json.loads(message)
        except Exception:
            return

        message_type = payload.get("type")
        if message_type not in {"view_screenshot", "camera_position", "camera_params", "camera_info"}:
            return

        os.makedirs(self.log_dir, exist_ok=True)
        payload.setdefault("received_at", time.time())
        with open(self.camera_message_log, "a", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.root.after(
            0,
            lambda: self.last_message_var.set(
                f"收到并保存前端相机参数：{message_type} / {time.strftime('%H:%M:%S')}"
            ),
        )

    def set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(text))

    def close(self):
        self.running = False
        self.close_connection()
        time.sleep(0.05)
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ViewAdjustWindow().run()
