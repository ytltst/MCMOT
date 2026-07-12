"""MCMOT 本地运行配置。"""

REDIS_CONFIG = {
    "host": "localhost",
    "port": 6379,
    "db": 0,
    "password": None,
    "decode_responses": True,
}

MYSQL_CONFIG = {
    "enabled": False,
    "host": "localhost",
    "port": 3306,
    "database": "MCMOT_Database",
    "user": "root",
    "password": "0082155@Bjut",
    "charset": "utf8mb4",
}

WEBSOCKET_CONFIG = {
    "enabled": True,
    "url": "ws://localhost:8000/ws",
    "relay_host": "localhost",
    "relay_port": 8000,
    "relay_path": "/ws",
    "connect_timeout_seconds": 1.0,
    "send_interval_seconds": 1.0,
}

CAMERA_CONFIGS = [
    {
        "camera_id": 1,
        "video_path": "./database/1.mp4",
        "process_name": "CameraWorker_1",
        "tracker_process_name": "TrackerWorker_1",
    },
    {
        "camera_id": 2,
        "video_path": "./database/2.mp4",
        "process_name": "CameraWorker_2",
        "tracker_process_name": "TrackerWorker_2",
    },
    {
        "camera_id": 3,
        "video_path": "./database/3.mp4",
        "process_name": "CameraWorker_3",
        "tracker_process_name": "TrackerWorker_3",
    },
]

YOLO_CONFIG = {
    "model_path": "./model/YOLO.pt",
    "device": "cuda:0",
    "half": True,
    "verbose": False,
    "confidence_threshold": 0.75,
    "target_class": "truck",
    "target_class_id": 0,
    "iou_threshold": 0.4,
    "process_every_n_frames": 15,
}

DEEPSORT_CONFIG = {
    "max_iou_distance": 0.7,
    "max_age": 30,
    "n_init": 3,
    "nms_max_overlap": 1.0,
    "max_cosine_distance": 0.2,
    "nn_budget": 100,
    "gating_only_position": False,
    "embedder": "portreid",
    "half": True,
    "bgr": True,
    "embedder_gpu": True,
    "polygon": False,
    "embedder_model_path": "./model/portreid/weights/resnet50_checkpoint_2040.pt",
}

LOCAL_TRACK_STITCH_CONFIG = {
    "enabled": True,
    "enabled_camera_ids": [2],
    "max_gap_ticks": 24,
    "max_center_distance": 0.55,
    "strong_motion_distance": 0.18,
    "min_feature_similarity": 0.45,
    "score_threshold": 0.62,
    "feature_weight": 0.45,
    "motion_weight": 0.55,
}

REID_CONFIG = {
    "feature_similarity_threshold": 0.85,
    "temporal_window": 5.0,
    "min_feature_length": 2048,
    "reid_check_interval": 0.5,
    "global_id_prefix": "VEHICLE",
    "max_features_per_vehicle": 5,
    "stale_vehicle_seconds": 180,
    "cleanup_interval_seconds": 180,
    "mapping_ttl_seconds": 180,
    "portreid_weight_path": "./model/portreid/weights/resnet50_checkpoint_2040.pt",
}

CROSS_CAMERA_SPATIAL_CONFIG = {
    "enabled": True,
    "authority_enabled": True,
    "handoff_camera_priority": [2, 1, 3],
    "min_features_for_spatial_match": 1,
    "bootstrap_handoff": {
        "enabled": False,
        "source_camera_id": 1,
        "target_camera_id": 2,
        "max_candidate_age_seconds": 30,
        "max_normalized_distance": 0.20,
    },
    "pairs": {
        "1-2": {
            "enabled": True,
            "max_distance": 0.35,
            "min_feature_similarity": 0.0,
            "spatial_score_weight": 0.45,
            "feature_score_weight": 0.55,
            "score_threshold": 0.25,
            "overlap_regions": {
                "1": [[0.35, 0.0], [1.0, 0.0], [1.0, 1.0], [0.35, 1.0]],
                "2": [[0.0, 0.0], [0.65, 0.0], [0.65, 1.0], [0.0, 1.0]],
            },
            "transforms": {
                "1": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                "2": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            },
        },
    },
}

MAP_CONFIG = {
    "map_width": 1000,
    "map_height": 600,
    "background_url": None,
    "camera_transforms": {
        "1": [[1000, 0, 0], [0, 600, 0], [0, 0, 1]],
        "2": [[1000, 0, 0], [0, 600, 0], [0, 0, 1]],
        "3": [[1000, 0, 0], [0, 600, 0], [0, 0, 1]],
    },
}

REDIS_KEYS = {
    "track_features": "track:features:{camera_id}:{track_id}",
    "vehicle_features": "vehicle:features:{vehicle_global_id}",
    "cross_camera_matches": "match:cross_camera:{vehicle_global_id}",
    "active_tracks": "tracks:active:{camera_id}",
    "system_status": "system:status",
    "global_id_mapping": "mapping:global_id:{camera_id}:{track_id}",
    "identity_status": "mapping:identity_status:{camera_id}:{track_id}",
    "vehicle_positions": "vehicle:positions:{vehicle_global_id}",
    "vehicle_authority": "vehicle:authority:{vehicle_global_id}",
    "latest_frame": "camera:frame:{camera_id}",
    "tracker_ready": "tracker:ready:{camera_id}",
    "sync_start_time": "system:sync_start_time",
}

THREAD_CONFIG = {
    "num_tracker_threads": 3,
    "thread_names": ["TrackerThread_1", "TrackerThread_2", "TrackerThread_3"],
}

RUNTIME_CONFIG = {
    "show_windows": False,
    "loop_videos": True,
    "save_latest_frames": True,
    "frame_jpeg_quality": 70,
    "frame_dispatch_interval": YOLO_CONFIG["process_every_n_frames"],
    "target_cycle_seconds": 0.5,
    "sync_start_delay_seconds": 2.0,
    "tracker_ready_timeout_seconds": 180.0,
    "duplicate_box_log_iou": 0.35,
    "console_track_log": True,
    "console_track_log_interval": 1.0,
}
