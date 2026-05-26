import os
import subprocess

import paho.mqtt.client as mqtt
import json
import time
import threading
import random
import string
import base64
from io import BytesIO

import psutil
from PIL import Image
import matplotlib.pyplot as plt
from PIL import Image, ImageTk
import cv2
import tkinter as tk
from tkinter import ttk, messagebox, filedialog  # 添加filedialog导入
import numpy as np

from src.config import MQTT_CONFIG


class MQTTClient:
    def __init__(self, broker_host, broker_port, username, password):
        """
        初始化MQTT后台客户端基本信息
        :param broker_host:Broker IP
        :param broker_port:Broker TCP
        :param client_id: 默认为'emqx_ + 六位数字英文'
        :param username:emqx客户端认证用户名
        :param password:emqx客户端认证密码
        """
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.client_id = MQTT_CONFIG['client_prefix']+''.join(random.choices(string.ascii_letters + string.digits, k=6))
        self.username = username
        self.password = password

        # 链接EMQX
        self.client = mqtt.Client(client_id=self.client_id)
        self.client.username_pw_set(self.username, self.password)
        self.client.connect(broker_host, broker_port, 60)
        # 启动网络循环
        self.client.loop_start()

        # 设置回调函数
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message
        # self.client.on_publish = self.on_publish
        # self.client.on_subscribe = self.on_subscribe

        # 订阅主题列表
        self.subscriptions = []
        self.i = 0

        # GUI 相关变量
        self.gui_root = None
        self.image_label = None
        self.button_frame = None

        # 视频导入相关变量
        self.video_files = {}  # 存储导入的视频文件路径 {按钮名: 文件路径}
        self.video_frames = {}  # 存储视频最后一帧 {按钮名: PIL图像对象}
        self.video_buttons = {}  # 存储视频按钮控件 {按钮名: button控件}
        self.video_visibility = {}  # 存储视频显示状态 {按钮名: bool}
        self.max_videos = 10  # 最大支持的视频数量
        self.video_counter = 0  # 已导入视频计数器
        self.overlay_image = None  # 叠加显示的图像
        self.current_mqtt_image = None  # 当前MQTT接收的图像
        self.display_image = None  # 用于存储最终显示的图像
        self.image_ratio_locked = False  # 是否锁定图像比例

        # hostname相关变量
        self.hostname_list = []  # 存储可用的hostname
        self.refreshing = False  # 刷新状态标志
        self.refresh_timer = None  # 刷新定时器


    # 连接回调函数
    def on_connect(self,client, userdata, flags, rc):
        if rc == 0:
            print(f"连接回调反馈：MQTT客户端与{self.broker_host}:{self.broker_port}连接成功")
            # 重新订阅之前订阅的主题
            for topic in self.subscriptions:
                self.subscribe(topic)
        else:
            print(f"连接回调反馈：MQTT客户端与{self.broker_host}:{self.broker_port}连接失败:"+rc)

    # 断开连接回调函数
    def on_disconnect(self, client, userdata, rc):
        print("断开连接回调反馈：MQTT客户端与EMQX断开")

    # 消息接收回调函数
    def on_message(self, client, userdata, msg):
        try:
            payload = msg.payload.decode('utf-8')
            data = json.loads(payload)

            # 处理hostname确认消息
            if msg.topic == "hostname/confirm":
                remote_hostname = data.get('myHostname')
                if remote_hostname is None:
                    # 收到初始化请求，回复自己的hostname
                    if hasattr(self, 'my_hostname') and self.my_hostname:
                        reply_msg = {'myHostname': self.my_hostname}
                        self.client.publish('hostname/confirm', json.dumps(reply_msg))
                        print(f'收到注册请求，回复自己的名字：{self.my_hostname}')
                elif isinstance(remote_hostname, str):
                    # 收到其他客户端的hostname，添加到列表中
                    if remote_hostname not in self.hostname_list:
                        self.hostname_list.append(remote_hostname)
                        self.update_hostname_dropdown()
                        print(f'收到客户端名字，更新列表：{self.hostname_list}')
                return

            # 处理图像消息
            image_data = data.get('image')
            if image_data:
                img_bytes = base64.b64decode(image_data)
                nparr = np.frombuffer(img_bytes, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                mqtt_img = Image.fromarray(img_rgb)

                # 保存当前MQTT图像
                self.current_mqtt_image = mqtt_img

                # 创建最终显示图像：视频帧（背景）+ MQTT图像（30%透明前景）
                final_img = self.create_display_image(mqtt_img)

                # 更新显示
                self.display_image = final_img
                self.update_display()

        except Exception as e:
            print(f"图像处理失败: {e}")

    def create_display_image(self, mqtt_img):
        """创建显示图像：真正的智能等比缩放"""
        try:
            # 如果没有视频帧，只显示MQTT图像
            if not self.overlay_image:
                return mqtt_img

            # 固定显示区域尺寸
            display_width = 800
            display_height = 500

            # 视频帧（背景）：智能等比缩放
            bg_width, bg_height = self.overlay_image.size

            # 计算缩放比例：让图像的长或宽刚好等于显示区域的对应边
            scale_w = display_width / bg_width
            scale_h = display_height / bg_height

            # 选择较小的缩放比例（保证图像完整显示在区域内）
            scale = min(scale_w, scale_h)

            bg_display_width = int(bg_width * scale)
            bg_display_height = int(bg_height * scale)

            # MQTT图像（前景）：智能等比缩放
            fg_width, fg_height = mqtt_img.size

            scale_w_fg = display_width / fg_width
            scale_h_fg = display_height / fg_height

            # 选择较小的缩放比例
            scale_fg = min(scale_w_fg, scale_h_fg)

            fg_display_width = int(fg_width * scale_fg)
            fg_display_height = int(fg_height * scale_fg)

            # 调整图像大小（保持原始比例）
            background_resized = self.overlay_image.resize((bg_display_width, bg_display_height),
                                                           Image.Resampling.LANCZOS)
            foreground_resized = mqtt_img.copy()
            foreground_resized.putalpha(128)  # 50%透明度
            foreground_resized = foreground_resized.resize((fg_display_width, fg_display_height),
                                                           Image.Resampling.LANCZOS)

            # 创建合成图像（关键：先创建空白画布，再居中放置）
            # 创建800x500的空白画布
            canvas = Image.new('RGBA', (display_width, display_height), (0, 0, 0, 0))

            # 计算背景图像居中位置
            bg_x = (display_width - bg_display_width) // 2
            bg_y = (display_height - bg_display_height) // 2

            # 计算前景图像居中位置
            fg_x = (display_width - fg_display_width) // 2
            fg_y = (display_height - fg_display_height) // 2

            # 将背景图像粘贴到画布上
            background_rgba = background_resized.convert('RGBA')
            canvas.paste(background_rgba, (bg_x, bg_y), background_rgba)

            # 将前景图像粘贴到画布上（50%透明）
            canvas.paste(foreground_resized, (fg_x, fg_y), foreground_resized)

            return canvas.convert('RGB')
        except Exception as e:
            print(f"创建显示图像失败: {e}")
            return self.overlay_image if self.overlay_image else mqtt_img

    def update_display(self):
        """更新显示，保持原始比例"""
        if self.display_image and self.image_label:
            try:
                # 固定显示区域尺寸（800x500）
                frame_width = 800
                frame_height = 500

                img_width, img_height = self.display_image.size
                frame_ratio = frame_width / frame_height
                img_ratio = img_width / img_height

                # 计算保持比例的显示尺寸
                if frame_ratio > img_ratio:
                    # 框架更宽，以高度为准
                    display_height = frame_height - 20
                    display_width = int(display_height * img_ratio)
                else:
                    # 框架更高，以宽度为准
                    display_width = frame_width - 20
                    display_height = int(display_width / img_ratio)

                # 调整大小并显示
                resized_img = self.display_image.resize((display_width, display_height), Image.Resampling.LANCZOS)
                img_tk = ImageTk.PhotoImage(resized_img)

                self.image_label.configure(image=img_tk)
                self.image_label.image = img_tk

            except Exception as e:
                print(f"显示更新失败: {e}")

    def combine_images(self, base_img, overlay_img):
        """合并基础图像和叠加图像"""
        # 调整叠加图像大小以匹配基础图像
        overlay_resized = overlay_img.resize(base_img.size, Image.Resampling.LANCZOS)

        # 创建带有透明度的叠加层 (30% 不透明度)
        overlay_with_alpha = overlay_resized.copy()
        overlay_with_alpha.putalpha(77)  # 255 * 0.3 ≈ 77

        # 将基础图像转换为RGBA模式
        base_rgba = base_img.convert('RGBA')

        # 合并图像
        combined = Image.alpha_composite(base_rgba, overlay_with_alpha)

        return combined.convert('RGB')  # 转回RGB模式用于显示

    def import_video(self):
        """导入视频文件"""
        if self.video_counter >= self.max_videos:
            messagebox.showwarning("警告", f"最多只能导入{self.max_videos}个视频文件！")
            return

        # 打开文件选择对话框
        file_path = filedialog.askopenfilename(
            title="选择视频文件",
            filetypes=[("视频文件", "*.mp4 *.avi *.mov *.mkv"), ("所有文件", "*.*")]
        )

        if file_path:
            try:
                # 获取视频最后一帧
                last_frame = self.get_last_frame(file_path)
                if last_frame is not None:
                    self.video_counter += 1
                    button_name = f"监控画面{self.video_counter}"

                    # 保存视频信息
                    self.video_files[button_name] = file_path
                    self.video_frames[button_name] = last_frame
                    self.video_visibility[button_name] = False  # 默认不显示

                    # 创建按钮
                    self.create_video_button(button_name)

                    print(f"成功导入视频: {file_path}")
                else:
                    messagebox.showerror("错误", "无法读取视频文件或获取最后一帧！")
            except Exception as e:
                messagebox.showerror("错误", f"导入视频失败: {str(e)}")

    def get_last_frame(self, video_path):
        """获取视频的最后一帧"""
        try:
            cap = cv2.VideoCapture(video_path)
            if not cap.isOpened():
                return None

            # 获取总帧数
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            if total_frames <= 0:
                cap.release()
                return None

            # 定位到最后一帧
            cap.set(cv2.CAP_PROP_POS_FRAMES, total_frames - 1)

            # 读取最后一帧
            ret, frame = cap.read()
            cap.release()

            if ret:
                # 转换为RGB格式
                frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                return Image.fromarray(frame_rgb)
            else:
                return None
        except Exception as e:
            print(f"获取视频最后一帧失败: {e}")
            return None

    def create_video_button(self, button_name):
        """创建视频按钮"""
        # 创建新的按钮框架
        button_frame = tk.Frame(self.camera_control_frame)
        button_frame.pack(pady=5, fill="x")

        # 按钮标签
        label = tk.Label(button_frame, text=button_name, padx=10, pady=5)
        label.pack(side=tk.LEFT, padx=2)

        # 显示/隐藏按钮
        toggle_btn = tk.Button(
            button_frame,
            text="显示",
            command=lambda: self.toggle_video_display(button_name)
        )
        toggle_btn.pack(side=tk.LEFT, padx=2, fill="x", expand=True)

        # 删除按钮
        delete_btn = tk.Button(
            button_frame,
            text="删除",
            command=lambda: self.delete_video(button_name)
        )
        delete_btn.pack(side=tk.LEFT, padx=2, fill="x", expand=True)

        # 保存按钮引用
        self.video_buttons[button_name] = {
            'frame': button_frame,
            'toggle_btn': toggle_btn,
            'delete_btn': delete_btn,
            'label': label
        }

    def toggle_video_display(self, button_name):
        """切换视频显示状态"""
        current_state = self.video_visibility[button_name]
        new_state = not current_state

        # 更新显示状态
        self.video_visibility[button_name] = new_state

        # 更新按钮文本
        toggle_btn = self.video_buttons[button_name]['toggle_btn']
        toggle_btn.config(text="隐藏" if new_state else "显示")

        # 更新叠加图像
        self.update_overlay_image()

        print(f"{button_name} 显示状态: {'开启' if new_state else '关闭'}")

    def update_overlay_image(self):
        """更新叠加显示的图像"""
        # 收集所有需要显示的视频帧
        visible_frames = []
        for button_name, is_visible in self.video_visibility.items():
            if is_visible and button_name in self.video_frames:
                visible_frames.append(self.video_frames[button_name])

        # 如果没有需要显示的帧，则清空叠加图像
        if not visible_frames:
            self.overlay_image = None
        else:
            # 如果只有一个视频帧，直接使用
            if len(visible_frames) == 1:
                self.overlay_image = visible_frames[0]
            else:
                # 如果有多个视频帧，可以选择合并或者只显示第一个
                # 这里简单地只显示第一个可见的帧
                self.overlay_image = visible_frames[0]



    def delete_video(self, button_name):
        """删除视频"""
        # 确认删除
        if messagebox.askyesno("确认删除", f"确定要删除 {button_name} 吗？"):
            # 销毁按钮界面
            self.video_buttons[button_name]['frame'].destroy()

            # 清理数据
            del self.video_files[button_name]
            del self.video_frames[button_name]
            del self.video_visibility[button_name]
            del self.video_buttons[button_name]

            self.video_counter -= 1

            # 更新叠加图像
            self.update_overlay_image()

            print(f"已删除视频: {button_name}")


    # 断开连接
    def disconnect(self):
        self.client.loop_stop()
        self.client.disconnect()

    def publish(self, topic, message, qos=0, retain=False):
        """
        发布消息函数
        :param topic: 发布主题
        :param message: 发布内容
        :param qos: 服务质量等级
        QoS 0：最多一次（At most once）；消息发送后不确认；可能丢失，但不会重复；适用于对可靠性要求不高的场景
        QoS 1：至少一次（At least once）；发送方会等待接收方确认；如果未收到确认，会重发；可能重复，但不会丢失；适用于需要确保送达的场景
        QoS 2：恰好一次（Exactly once）；最严格的保证，确保消息只被处理一次；需要复杂的握手过程；适用于金融交易等关键业
        :param retain: 留消息标志
        True：将消息标记为保留消息；新连接的客户端订阅该主题时，会立即收到这条保留消息；适用于设备状态、配置信息等需要立即同步的数据；后续发布的消息会覆盖之前的保留消息
        False：普通消息；不会被保留；只有当前连接的客户端能收到
        """
        try:
            self.client.publish(topic, message, qos, retain)
            print(f"发布消息函数反馈：已发布消息{message}")
        except Exception as e:
            print(f"发布消息函数反馈：发布消息{message}失败")

    def subscribe(self, topic, qos=0):
        """
        订阅主题函数
        :param topic: 发布主题
        :param qos: 服务质量等级
        QoS 0：最多一次（At most once）；消息发送后不确认；可能丢失，但不会重复；适用于对可靠性要求不高的场景
        QoS 1：至少一次（At least once）；发送方会等待接收方确认；如果未收到确认，会重发；可能重复，但不会丢失；适用于需要确保送达的场景
        QoS 2：恰好一次（Exactly once）；最严格的保证，确保消息只被处理一次；需要复杂的握手过程；适用于金融交易等关键业
        """
        result = self.client.subscribe(topic, qos)
        if result[0] == 0:
            if topic not in self.subscriptions:
                self.subscriptions.append(topic)
            print("订阅主题函数反馈:已经订阅"+topic)
        else:
            print(f"订阅主题函数反馈:订阅{topic}失败")

    # 取消订阅主题函数
    def unsubscribe(self, topic):
        result = self.client.unsubscribe(topic)
        if result[0] == 0:
            if topic in self.subscriptions:
                self.subscriptions.remove(topic)
            print("取消订阅主题函数反馈:已经取消订阅" + topic)
        else:
            print(f"订阅主题函数反馈:取消订阅{topic}失败")

    def start_gui(self):
        """启动 GUI 界面"""
        self.gui_root = tk.Tk()
        self.gui_root.title("调试")
        self.gui_root.geometry("1400x600")  # 增加窗口宽度以容纳三列


        # 图像显示区
        self.image_frame = tk.Frame(self.gui_root, width=600, height=500)
        self.image_frame.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        self.image_label = tk.Label(self.image_frame, text="等待图像...")
        self.image_label.pack(expand=True)

        # 创建左侧控制区域框架（相机控制）
        left_control_frame = tk.Frame(self.gui_root, width=300, height=500)
        left_control_frame.grid(row=0, column=1, padx=10, pady=10, sticky="nsew")

        # 创建右侧控制区域框架（空间和视角移动）
        right_control_frame = tk.Frame(self.gui_root, width=300, height=500)
        right_control_frame.grid(row=0, column=2, padx=10, pady=10, sticky="nsew")

        # 左侧相机控制区域
        self.setup_camera_controls(left_control_frame)

        # 右侧空间和视角移动控制区域
        self.setup_movement_controls(right_control_frame)

        # 配置网格权重
        self.gui_root.columnconfigure(0, weight=1)
        self.gui_root.columnconfigure(1, weight=0)
        self.gui_root.columnconfigure(2, weight=0)
        self.gui_root.rowconfigure(0, weight=1)

        # 订阅图像主题
        self.subscribe("Adjust/view_send")
        self.subscribe("hostname/confirm")

        # 启动 GUI 主循环
        self.gui_root.mainloop()

    def setup_camera_controls(self, parent_frame):
        """设置相机控制区域"""
        # 相机选择区域标题
        tk.Label(parent_frame, text="相机选择", font=("Arial", 12, "bold")).pack(pady=10)

        # 导入视频按钮
        import_frame = tk.Frame(parent_frame)
        import_frame.pack(pady=5, fill="x")
        import_label = tk.Label(import_frame, text="视频导入", padx=10, pady=5)
        import_label.pack(side=tk.LEFT, padx=2)
        import_btn = tk.Button(import_frame, text="导入", command=self.import_video)
        import_btn.pack(side=tk.LEFT, padx=2, fill="x", expand=True)

        # 创建相机控制框架容器
        self.camera_control_frame = tk.Frame(parent_frame)
        self.camera_control_frame.pack(fill="both", expand=True, pady=10)

        # 原有的摄像头控制按钮
        self.create_original_camera_controls()

    def setup_movement_controls(self, parent_frame):
        """设置空间和视角移动控制区域"""
        # 空间移动区域
        tk.Label(parent_frame, text="空间移动", font=("Arial", 12, "bold")).pack(pady=(10, 5))

        # 创建空间移动控制框架
        space_frame = tk.Frame(parent_frame)
        space_frame.pack(fill="x", padx=10, pady=5)

        # 空间移动按钮布局（3行2列）
        space_row1 = tk.Frame(space_frame)
        space_row1.pack(fill="x", pady=2)
        self.create_movement_button("前进", "camera_moveForward", parent=space_row1)
        self.create_movement_button("后退", "camera_moveBackward", parent=space_row1)

        space_row2 = tk.Frame(space_frame)
        space_row2.pack(fill="x", pady=2)
        self.create_movement_button("左移", "camera_moveLeft", parent=space_row2)
        self.create_movement_button("右移", "camera_moveRight", parent=space_row2)

        space_row3 = tk.Frame(space_frame)
        space_row3.pack(fill="x", pady=2)
        self.create_movement_button("上移", "camera_moveUp", parent=space_row3)
        self.create_movement_button("下移", "camera_moveDown", parent=space_row3)

        # 添加分割线
        separator = tk.Frame(parent_frame, height=2, bg="gray")
        separator.pack(fill="x", pady=15)

        # 视角移动区域
        tk.Label(parent_frame, text="视角移动", font=("Arial", 12, "bold")).pack(pady=(5, 5))

        # 创建视角移动控制框架
        view_frame = tk.Frame(parent_frame)
        view_frame.pack(fill="x", padx=10, pady=5)

        # 视角移动按钮布局（2行2列）
        view_row1 = tk.Frame(view_frame)
        view_row1.pack(fill="x", pady=2)
        self.create_movement_button("上仰", "camera_lookUp", parent=view_row1)
        self.create_movement_button("下俯", "camera_lookDown", parent=view_row1)

        view_row2 = tk.Frame(view_frame)
        view_row2.pack(fill="x", pady=2)
        self.create_movement_button("左转", "camera_lookLeft", parent=view_row2)
        self.create_movement_button("右转", "camera_lookRight", parent=view_row2)

        # 添加分割线
        separator = tk.Frame(parent_frame, height=2, bg="gray")
        separator.pack(fill="x", pady=15)

        # 添加运行和停止按钮
        adjust_frame = tk.Frame(parent_frame)
        adjust_frame.pack(fill="x", padx=10, pady=5)

        run_btn = tk.Button(adjust_frame, text="运行",
                            command=self.run_obj_main,
                            width=12, height=2)
        run_btn.pack(side=tk.LEFT, padx=5)

        stop_btn = tk.Button(adjust_frame, text="停止运行",
                             command=self.stop_obj_main,
                             width=12, height=2)
        stop_btn.pack(side=tk.LEFT, padx=5)

    def create_movement_button(self, text, topic, parent=None):
        """创建移动控制按钮"""
        if parent is None:
            parent = self.button_frame
        btn = tk.Button(parent, text=text, command=lambda: self.send_command(topic),
                        width=8, height=2)
        btn.pack(side=tk.LEFT, padx=5, pady=2, expand=True, fill="x")

    def refresh_hostnames(self):
        """刷新hostname列表"""
        if self.refreshing:
            return

        self.refreshing = True
        self.hostname_list.clear()

        # 显示正在刷新提示
        original_text = self.hostname_dropdown.cget("values")
        self.hostname_dropdown["values"] = ["正在刷新..."]
        self.hostname_dropdown.set("正在刷新...")

        # 发送初始化消息
        init_msg = {"myHostname": None}
        self.client.publish("hostname/confirm", json.dumps(init_msg))
        print("发送hostname刷新请求")

        # 设置5秒定时器
        self.refresh_timer = threading.Timer(3.0, self.finish_refresh)
        self.refresh_timer.start()

    def finish_refresh(self):
        """完成刷新，更新下拉菜单"""
        self.refreshing = False

        # 更新下拉菜单选项
        self.update_hostname_dropdown()

        # 设置默认显示"请选择主机名"
        if self.hostname_list:
            self.hostname_dropdown.set("请选择主机名")
            print(f"刷新完成，找到 {len(self.hostname_list)} 个主机名: {self.hostname_list}")
        else:
            self.hostname_dropdown.set("未找到主机名")
            print("刷新完成，未找到任何主机名")

    def update_hostname_dropdown(self):
        """更新hostname下拉菜单"""
        if self.hostname_dropdown:
            self.hostname_dropdown["values"] = self.hostname_list
            # 不再自动选择第一个，让用户手动选择



    def create_original_camera_controls(self):
        """创建原有的摄像头控制按钮"""
        # 添加hostname刷新控制区域
        hostname_frame = tk.Frame(self.camera_control_frame)
        hostname_frame.pack(pady=5, fill="x")

        # hostname标签
        hostname_label = tk.Label(hostname_frame, text="主机名", padx=10, pady=5)
        hostname_label.pack(side=tk.LEFT, padx=2)

        # 下拉菜单
        self.hostname_var = tk.StringVar()
        self.hostname_dropdown = ttk.Combobox(hostname_frame, textvariable=self.hostname_var, state="readonly",
                                              width=15)
        self.hostname_dropdown.pack(side=tk.LEFT, padx=2, fill="x", expand=True)

        # 刷新按钮
        refresh_btn = tk.Button(hostname_frame, text="刷新", command=self.refresh_hostnames, width=8)
        refresh_btn.pack(side=tk.LEFT, padx=2)

        # 摄像头
        camera_frame1 = tk.Frame(self.camera_control_frame)
        camera_frame1.pack(pady=5, fill="x")
        camera_label1 = tk.Label(camera_frame1, text="摄像头      ", padx=10, pady=5)
        camera_label1.pack(side=tk.LEFT, padx=2)
        start_btn1 = tk.Button(camera_frame1, text="定位", command=lambda: self.send_command("camera_position"))
        start_btn1.pack(side=tk.LEFT, padx=2, fill="x", expand=True)
        end_btn1 = tk.Button(camera_frame1, text="重置", command=lambda: self.send_command("camera_reset"))
        end_btn1.pack(side=tk.LEFT, padx=2, fill="x", expand=True)



    def create_button(self, text, topic, parent=None):
        """创建按钮，支持指定父容器（主要用于相机控制）"""
        if parent is None:
            parent = self.button_frame
        btn = tk.Button(parent, text=text, command=lambda: self.send_command(topic))
        btn.pack(pady=5, fill="x")

    def send_command(self, topic):
        # 获取当前选中的主机名
        selected_hostname = self.hostname_var.get()

        # 检查是否选择了有效的主机名
        if not selected_hostname or selected_hostname == "请选择主机名" or selected_hostname == "正在刷新..." or selected_hostname == "未找到主机名":
            messagebox.showwarning("警告", "请先选择一个有效的主机名！")
            return

        # 根据选中的主机名构建主题
        full_topic = f"{selected_hostname}/view_adjust"

        message = {
            'order': topic,
        }
        self.publish(full_topic, json.dumps(message))
        print(f"发送指令到 {selected_hostname}: {topic}")

    def run_obj_main(self):
        """同时运行 obj_main.py 和 obj_main2.py"""
        try:
            import subprocess
            import sys
            import os
            import psutil

            # 获取当前工作目录
            current_dir = os.path.dirname(os.path.abspath(__file__))

            # 构建 obj_main.py 和 obj_main2.py 的完整路径
            obj_main_path = os.path.join(current_dir, "obj_main.py")
            obj_main2_path = os.path.join(current_dir, "obj_main2.py")

            # 检查是否已经有 obj_main.py 进程在运行
            process1_found = False
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    if proc.info['cmdline'] and any(
                            'obj_main.py' in arg and 'obj_main2.py' not in arg for arg in proc.info['cmdline']):
                        process1_found = True
                        print(f"发现已有 obj_main.py 进程运行 (PID: {proc.info['pid']})")
                        break
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue

            # 检查是否已经有 obj_main2.py 进程在运行
            process2_found = False
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                try:
                    if proc.info['cmdline'] and any('obj_main2.py' in arg for arg in proc.info['cmdline']):
                        process2_found = True
                        print(f"发现已有 obj_main2.py 进程运行 (PID: {proc.info['pid']})")
                        break
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue

            if process1_found and process2_found:
                messagebox.showwarning("警告", "obj_main.py 和 obj_main2.py 已经在运行中，请勿重复启动！")
                return

            # 启动 obj_main.py（如果未运行）
            if not process1_found:
                process1 = subprocess.Popen([sys.executable, obj_main_path])
                print(f"已启动 obj_main.py: {obj_main_path}")
            else:
                process1 = None

            # 启动 obj_main2.py（如果未运行）
            if not process2_found:
                process2 = subprocess.Popen([sys.executable, obj_main2_path])
                print(f"已启动 obj_main2.py: {obj_main2_path}")
            else:
                process2 = None

            # 保存进程对象
            if not hasattr(self, 'running_processes'):
                self.running_processes = []

            if process1:
                self.running_processes.append(process1)
            if process2:
                self.running_processes.append(process2)

            if not process1_found or not process2_found:
                messagebox.showinfo("提示", "已成功启动视频识别进程！")

        except ImportError:
            # 如果没有 psutil，使用简单方法
            try:
                import subprocess
                import sys
                import os

                current_dir = os.path.dirname(os.path.abspath(__file__))
                obj_main_path = os.path.join(current_dir, "obj_main.py")
                obj_main2_path = os.path.join(current_dir, "obj_main2.py")

                process1 = subprocess.Popen([sys.executable, obj_main_path])
                process2 = subprocess.Popen([sys.executable, obj_main2_path])

                if not hasattr(self, 'running_processes'):
                    self.running_processes = []
                self.running_processes.append(process1)
                self.running_processes.append(process2)

                print(f"已启动 obj_main.py 和 obj_main2.py")
                messagebox.showinfo("提示", "已成功启动视频识别进程！")

            except Exception as e:
                print(f"启动失败：{e}")
                messagebox.showerror("错误", f"启动失败：{e}")
        except Exception as e:
            print(f"启动失败：{e}")
            messagebox.showerror("错误", f"启动失败：{e}")

    def stop_obj_main(self):
        """停止正在运行的 obj_main.py 和 obj_main2.py 进程"""
        try:
            # 停止所有相关进程
            processes_to_stop = []

            # 收集需要停止的进程
            if hasattr(self, 'running_processes'):
                processes_to_stop.extend(self.running_processes)

            # 额外检查：查找所有相关的 Python 进程
            try:
                import psutil
                current_dir = os.path.dirname(os.path.abspath(__file__))
                obj_main_path = os.path.join(current_dir, "obj_main.py")
                obj_main2_path = os.path.join(current_dir, "obj_main2.py")

                for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                    try:
                        if proc.info['cmdline']:
                            cmdline_str = ' '.join(proc.info['cmdline'])
                            if 'obj_main.py' in cmdline_str or 'obj_main2.py' in cmdline_str:
                                processes_to_stop.append(proc)
                    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                        continue
            except:
                pass

            if not processes_to_stop:
                messagebox.showinfo("提示", "没有正在运行的 obj_main 进程")
                return

            # 终止所有进程
            stopped_count = 0
            for proc in processes_to_stop:
                try:
                    if isinstance(proc, subprocess.Popen):
                        proc.terminate()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                        stopped_count += 1
                    elif isinstance(proc, psutil.Process):
                        if proc.is_running():
                            proc.terminate()
                            proc.wait(3)
                        stopped_count += 1
                except Exception as e:
                    print(f"停止进程失败：{e}")
                    continue

            # 清理引用
            if hasattr(self, 'running_processes'):
                delattr(self, 'running_processes')

            print(f"已停止 {stopped_count} 个 obj_main 进程")
            messagebox.showinfo("提示", f"已成功停止 {stopped_count} 个视频识别进程！")

        except Exception as e:
            print(f"停止失败：{e}")
            messagebox.showerror("错误", f"停止失败：{e}")

    def stop_gui(self):
        """关闭 GUI"""
        if self.gui_root:
            self.gui_root.destroy()

if __name__ == '__main__':
    try:
        mqtt_client = MQTTClient(MQTT_CONFIG['broker_host'], MQTT_CONFIG['broker_port'], MQTT_CONFIG['username'], MQTT_CONFIG['password'])
        mqtt_client.start_gui()  # 启动 GUI
    except Exception as e:
        print(f"程序运行出错: {e}")
        if 'mqtt_client' in locals():
            mqtt_client.disconnect()
    except KeyboardInterrupt:
        print("程序被用户中断")
        if 'mqtt_client' in locals():
            mqtt_client.disconnect()