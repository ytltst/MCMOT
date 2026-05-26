import json
import time
from collections import deque

import pandas as pd
from test.video.client import MQTTClient


mqtt_client = MQTTClient("localhost", 1883, "lmf", "lmf")
class MovingAverageFilter:
    def __init__(self, window_size=5):
        self.window_size = window_size
        self.points = deque(maxlen=window_size)

    def filter_point(self, x, y):
        self.points.append((x, y))
        if len(self.points) > 0:
            avg_x = sum(p[0] for p in self.points) / len(self.points)
            avg_y = sum(p[1] for p in self.points) / len(self.points)
            return avg_x, avg_y
        return x, y

trajectory_filter = MovingAverageFilter(window_size=3)

try:
    df = pd.read_excel("real_data.xlsx")

    for index, row in df.iterrows():
        filtered_x, filtered_y = trajectory_filter.filter_point(row.iloc[1], row.iloc[2])

        message = {
            'order': 'Update_Truck_Coords',
            'name': str(row.iloc[0]),
            'info': [filtered_x, filtered_y]  # 使用滤波后的坐标
        }


        mqtt_client.publish("Adjust/view_adjust", json.dumps(message))
        print(f"发送数据{index}: {message}")

        time.sleep(0.1)

except FileNotFoundError:
    print("Error: real_data.xlsx file not found")
except Exception as e:
    print(f"Error reading or sending data: {e}")


