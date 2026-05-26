import cv2
import os
from pathlib import Path


def extract_frames_from_videos(file_path, output_folder, frame_rate=30, interval_seconds=3):
    """
    从输入文件夹中的视频文件中每隔指定秒数提取一帧图像

    Args:
        file_path (str): 包含视频的输入路径
        output_folder (str): 输出图像的文件夹路径
        frame_rate (int): 视频的帧率，默认为30
        interval_seconds (int): 提取帧的时间间隔（秒），默认为3秒
    """
    # 创建输出文件夹（如果不存在）
    Path(output_folder).mkdir(parents=True, exist_ok=True)

    # 支持的视频格式
    video_extensions = ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm']

    # 从文件路径获取文件名
    filename = os.path.basename(file_path)

    # 检查是否是视频文件
    if os.path.isfile(file_path) and any(filename.lower().endswith(ext) for ext in video_extensions):
        print(f"正在处理视频: {filename}")

        # 打开视频文件
        cap = cv2.VideoCapture(file_path)

        if not cap.isOpened():
            print(f"无法打开视频文件: {filename}")
            return  # 替换 continue 语句

        # 获取视频的基本信息
        fps = int(cap.get(cv2.CAP_PROP_FPS))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        video_name = Path(filename).stem  # 获取不带扩展名的文件名

        # 计算每秒的帧数和提取帧的间隔
        frames_per_interval = fps * interval_seconds

        frame_count = 0
        extracted_count = 0

        while True:
            ret, frame = cap.read()

            if not ret:
                break

            # 检查当前帧是否应该被提取（每interval_seconds秒提取一次）
            if frame_count % frames_per_interval == 0:
                # 生成输出图像文件名
                output_filename = f"{video_name}_frame_{frame_count:06d}.jpg"
                output_path = os.path.join(output_folder, output_filename)

                # 保存图像
                success = cv2.imwrite(output_path, frame)

                if success:
                    print(f"已保存帧: {output_filename}")
                    extracted_count += 1
                else:
                    print(f"保存失败: {output_filename}")

            frame_count += 1

        cap.release()
        print(f"完成处理视频 {filename}，共提取了 {extracted_count} 张图像")

    print("视频处理完成！")


if __name__ == "__main__":
    # 设置输入和输出文件夹路径
    file_path = "D:/lmf/MCMOT/港口视频-仅限北工大科研使用/4307/罗东_进场道口东_02Y_GG29_2枪_20241211105423/罗东_进场道口东_02Y_GG29_2枪_20241210121020-20241210121220_1.mp4"
    output_folder = "D:/lmf/MCMOT/Server/output"  # 您的输出文件夹

    # 调用函数处理视频
    extract_frames_from_videos(file_path, output_folder)



'''import paho.mqtt.client as mqtt
import json
import time
import threading
import random
import string
import base64
from io import BytesIO
from PIL import Image
import matplotlib.pyplot as plt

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
        self.client_id = 'emqx_'+''.join(random.choices(string.ascii_letters + string.digits, k=6))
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
            # 解析json格式文件
            payload = msg.payload.decode('utf-8')
            print(f"消息接收回调反馈：收到主题{msg.topic}，QoS{msg.qos}")
            data = json.loads(payload)
            if 'image' in data:
                try:
                    # 解码base64图像数据
                    image_data = base64.b64decode(data['image'])
                    # 使用BytesIO读取图像数据
                    image_buffer = BytesIO(image_data)
                    # 尝试识别图像格式
                    image = Image.open(image_buffer)
                    print(f"成功加载图像，格式: {image.format}, 大小: {image.size}")
                    print(self.i)
                    self.i = self.i+1
                except Exception as e:
                    pass
        except Exception as e:
            print("消息接收回调反馈: MQTT客户端处理EMQX信息出错:", e)

    # # 消息接收回调函数保存图像到本地
    # timestamp = time.strftime("%Y%m%d_%H%M%S")
    # filename = f"received_image_{timestamp}.jpg"
    # image.save(filename, "JPEG")
    # print(f"图像已保存到: {filename}")
    # # 发布消息回调函数
    # def on_publish(self, client, userdata, mid):
    #     print(f"发布消息回调反馈：消息发布成功，消息ID{mid}")
    #
    # # 订阅主题回调函数
    # def on_subscribe(self, client, userdata, mid, granted_qos):
    #     print(f"订阅主题回调反馈：订阅成功，消息ID{mid}, QoS{granted_qos}")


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

#
if __name__ == '__main__':
    try:
        mqtt_client = MQTTClient("localhost", 1883, "lmf", "lmf")
        mqtt_client.subscribe("Adjust/view_send")
        x = 0.3453645345
        y = 0.45678453453
        while True:
            x = x + 0.0001
            y = y + 0.0001
            message = {
                'order': 'Update_Truck_Coords',
                'info': [x, y]  # 0~1范围的位置数组
            }
            time.sleep(0.000001)
            # 发布消息
            mqtt_client.publish("Adjust/view_adjust", json.dumps(message))
    except Exception as e:
        print(f"程序运行出错: {e}")
        if 'mqtt_client' in locals():
            mqtt_client.disconnect()
        print(e)
    except KeyboardInterrupt:
        print("程序被用户中断")
        mqtt_client.disconnect()'''