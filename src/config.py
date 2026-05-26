"""
全局配置文件 ——  M C M O T项目

"""

# Redis数据库配置
REDIS_CONFIG = {
    'host': 'localhost',
    'port': 6379,
    'db': 0,
    'password': None,
    'decode_responses': True
}

# EMQX配置
MQTT_CONFIG = {
    'broker_host': 'localhost',
    'broker_port': 1883,
    'username': 'lmf',
    'password': 'lmf',
    'client_prefix': 'MCMOT_CV_'
}

# 摄像头配置 (3个摄像头)
CAMERA_CONFIGS = [
    {
        'camera_id': 1,
        'video_path': 'D:/lmf/MCMOT/mcmot-server/database/1.mp4',
        'mqtt_topic_publish': 'camera1/truck_adjust',
        'mqtt_topic_subscribe': 'camera1/control',
        'process_name': 'CameraWorker_1',
        'tracker_process_name': 'TrackerWorker_1'
    },
    {
        'camera_id': 2,
        'video_path': 'D:/lmf/MCMOT/mcmot_server/database/2.mp4',
        'mqtt_topic_publish': 'camera2/truck_adjust',
        'mqtt_topic_subscribe': 'camera2/control',
        'process_name': 'CameraWorker_2',
        'tracker_process_name': 'TrackerWorker_2'
    },
    {
        'camera_id': 3,
        'video_path': 'D:/lmf/MCMOT/mcmot_server/database/3.mp4',
        'mqtt_topic_publish': 'camera3/truck_adjust',
        'mqtt_topic_subscribe': 'camera3/control',
        'process_name': 'CameraWorker_3',
        'tracker_process_name': 'TrackerWorker_3'
    },
]

# YOLO模型配置
YOLO_CONFIG = {
    'model_path': 'D:/lmf/MCMOT/mcmot_server/model/YOLO.pt',
    'confidence_threshold': 0.75,
    'target_class': 'truck',
    'target_class_id': 0,
    'iou_threshold': 0.4,
    'process_every_n_frames': 15
}

# DeepSORT配置 - 基于deepsort_tracker.py的参数
DEEPSORT_CONFIG = {
    'max_iou_distance': 0.7,# 最大 IoU 距离阈值
    'max_age': 30, # 最大年龄，超过该值的轨迹将被删除
    'n_init': 3,# 初始化阶段的帧数
    'nms_max_overlap': 1.0,# 非极大值抑制的最大重叠阈值
    'max_cosine_distance': 0.2, # 余弦距离阈值
    'nn_budget': 100,# 最近邻预算
    'gating_only_position': False,# 是否仅在位置上进行门控
    'embedder': 'swinv2',# 嵌入器类型
    'half': True, # 是否使用半精度
    'bgr': True,# 图像是否为 BGR 格式
    'embedder_gpu': True, # 嵌入器是否使用 GPU
    'polygon': False,# 是否使用多边形检测
    'embedder_model_path': 'D:/lmf/MCMOT/mcmot_server/model/Deepsort/embedder/weights/swinv2_tiny_window8_256.pth'
}

# 重识别匹配配置
REID_CONFIG = {
    'feature_similarity_threshold': 0.85,
    'temporal_window': 5.0,
    'min_feature_length': 2048,
    'reid_check_interval': 2,
    'global_id_prefix': 'VEHICLE',
    'max_features_per_vehicle': 5,
    'portreid_weight_path': 'D:/lmf/MCMOT/mcmot_server/model/portreid/weights/resnet50_checkpoint_2040.pt'
}

# Redis键命名规范
REDIS_KEYS = {
    'track_features': 'track:features:{camera_id}:{track_id}',
    'vehicle_features': 'vehicle:features:{vehicle_global_id}',
    'cross_camera_matches': 'match:cross_camera:{vehicle_global_id}',
    'active_tracks': 'tracks:active:{camera_id}',
    'system_status': 'system:status',
    'global_id_mapping': 'mapping:global_id:{camera_id}:{track_id}',
    'vehicle_positions': 'vehicle:positions:{vehicle_global_id}'
}

# 线程配置
THREAD_CONFIG = {
    'num_tracker_threads': 3,
    'thread_names': ['TrackerThread_1', 'TrackerThread_2', 'TrackerThread_3']
}
