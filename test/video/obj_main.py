# import cv2
# from ultralytics import YOLO
# from client import MQTTClient
# import json
# import time
#
# mqtt_client = MQTTClient("localhost", 1883, "lmf", "lmf")
# # 加载YOLOv11模型
# model = YOLO('D:/lmf/MCMOT/Server/model/YOLO.pt')  # 请确保已下载对应的模型权重文件
#
# # 打开视频文件
# video_path = "D:/lmf/MCMOT/Server/database/2.mp4"
# cap = cv2.VideoCapture(video_path)
#
# # 获取视频基本信息
# fps = int(cap.get(cv2.CAP_PROP_FPS))
# width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
# height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
#
# frame_count = 0
# process_frame_count = 0  # 用于计数实际处理的帧数
#
# # 创建可调整大小的窗口
# cv2.namedWindow('Truck Detection', cv2.WINDOW_NORMAL)
# # 设置初始窗口大小
# cv2.resizeWindow('Truck Detection', 400, 200)
#
# # 记录上一次处理的结果，用于在未处理帧中显示
# last_detections = []
#
# while True:
#     ret, frame = cap.read()
#     if not ret:
#         break
#
#
#     if frame_count % 15 == 0:
#         # 使用YOLOv11进行目标检测
#         results = model(frame)
#
#         # 清空上一次的检测结果
#         last_detections = []
#
#         # 处理检测结果，只保留truck类别
#         for result in results:
#             boxes = result.boxes
#             if boxes is not None:
#                 for box in boxes:
#                     cls_id = int(box.cls[0])  # 类别ID
#                     class_name = model.names[cls_id]  # 类别名称
#
#                     # 只处理truck类别
#                     if class_name == 'truck':
#                         confidence = float(box.conf[0])
#                         if confidence > 0.82:
#                             # 获取边界框坐标
#                             x1, y1, x2, y2 = map(int, box.xyxy[0])
#                             confidence = float(box.conf[0])
#
#                             # 保存检测结果
#                             last_detections.append({
#                                 'bbox': (x1, y1, x2, y2),
#                                 'confidence': confidence
#                             })
#
#         process_frame_count += 1
#
#     # 在每一帧（包括处理帧和未处理帧）中显示检测结果
#     for detection in last_detections:
#         x1, y1, x2, y2 = detection['bbox']
#         confidence = detection['confidence']
#
#         # 计算底端中心点坐标（x坐标居中，y坐标为底部）
#         center_x = (x1 + x2) // 2
#         bottom_y = (y1 + y2) // 2
#
#         # 绘制底端中心点（红色圆点）
#         cv2.circle(frame, (int(center_x), int(bottom_y)), 5, (0, 0, 255), -1)  # 红色实心圆点
#
#         # 添加标签（可选）
#         label = f'truck {(x1 + x2)/2/width:.2f}'
#         cv2.putText(frame, label, (int(center_x), int(bottom_y) - 10),
#                     cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
#
#     # 显示结果帧
#     cv2.imshow('Truck Detection', frame)
#
#     for detection in last_detections:
#         x1, y1, x2, y2 = detection['bbox']
#         # 计算中心点坐标
#         center_x = (x1 + x2) / 2
#         center_y = (y1 + y2) / 2
#         # 计算相对于图像尺寸的0~1范围位置
#         ratio_x = center_x / width  # X1: 从左到右的比例位置
#         ratio_y = center_y / height  # X2: 从上到下的比例位置
#         # position=[X1,X2] X1:从左到右比例位置, X2:从上到下比例位置
#         position = [ratio_x, ratio_y]
#
#         print(f"Detected truck position: {position}")
#         # 准备要发送的JSON数据，采用send.py格式  Update_Truck_Coords
#         message = {
#             'order': 'Update_Truck_fake_Coords',
#             'info': position  # 0~1范围的位置数组
#         }
#
#         # 发布消息
#         mqtt_client.publish("camera1/truck_adjust", json.dumps(message))
#         print(f"Published truck position: {position}")
#
#     frame_count += 1
#
#     # 根据视频帧率调整显示延迟
#     delay = int(1000 / fps)
#     if cv2.waitKey(delay) & 0xFF == ord('q'):
#         break
#
# # 释放资源
# cap.release()
# cv2.destroyAllWindows()
#
# print(f"处理完成，共读取 {frame_count} 帧，实际处理 {process_frame_count} 帧")
