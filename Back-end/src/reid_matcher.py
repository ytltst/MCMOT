import json
import time
from datetime import datetime

import numpy as np

from src.config import REID_CONFIG, REDIS_KEYS
from src.redis_client import RedisClient
from src.sql_client import SQLClient


STATUS_WAITING_MATCH = "暂时分配新ID，正在等待匹配"
STATUS_NEW_ID = "经过匹配分配新ID"
STATUS_REUSED_ID = "经过匹配分配新ID"
STATUS_MATCHED_EXISTING = "经过匹配分配已有ID"


class ReIDMatcher:
    def __init__(self):
        self.redis_client = RedisClient()
        self.sql_client = SQLClient()
        self.last_cleanup_time = 0
        print("[重识别匹配进程] 初始化完成", flush=True)

    def generate_global_vehicle_id(self, camera_id):
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
        return f"CAM{int(camera_id)}_{timestamp}"

    def cosine_similarity(self, feat1, feat2):
        if feat1 is None or feat2 is None:
            return 0.0

        feat1 = np.array(feat1)
        feat2 = np.array(feat2)
        norm1 = np.linalg.norm(feat1)
        norm2 = np.linalg.norm(feat2)
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return float(np.dot(feat1, feat2) / (norm1 * norm2))

    def find_best_match(self, current_vehicle_id, current_features):
        best_match_id = None
        best_similarity = 0.0
        active_vehicle_ids = self.redis_client.get_active_vehicle_ids()

        for vehicle_data in self.redis_client.get_all_vehicle_features():
            vehicle_id = vehicle_data["vehicle_id"]
            if vehicle_id == current_vehicle_id:
                continue
            # 只有已经不在当前活跃轨迹里的全局ID，才算“已有老车”候选。
            if vehicle_id in active_vehicle_ids:
                continue
            if vehicle_data.get("has_matched") is not True:
                continue

            features_list = vehicle_data.get("features", [])
            if not features_list and "feature" in vehicle_data:
                features_list = [vehicle_data["feature"]]

            max_similarity_for_vehicle = 0.0
            for current_feature in current_features:
                for stored_feature in features_list:
                    similarity = self.cosine_similarity(current_feature, stored_feature)
                    max_similarity_for_vehicle = max(max_similarity_for_vehicle, similarity)

            if max_similarity_for_vehicle > best_similarity:
                best_similarity = max_similarity_for_vehicle
                best_match_id = vehicle_id

        return best_match_id, best_similarity

    def match_vehicle_if_ready(self, vehicle_id, camera_id, track_id):
        vehicle_data = self.redis_client.get_vehicle_feature(vehicle_id)
        if not vehicle_data or vehicle_data.get("has_matched") is True:
            return vehicle_id, None, None

        features = vehicle_data.get("features", [])
        if len(features) < REID_CONFIG["max_features_per_vehicle"]:
            print(
                f"[重识别匹配进程] 等待特征积累：摄像头 {camera_id} 跟踪ID {track_id}，"
                f"当前 {len(features)}/{REID_CONFIG['max_features_per_vehicle']}",
                flush=True,
            )
            return vehicle_id, None, None

        print(
            f"[重识别匹配进程] 特征已满，开始匹配：摄像头 {camera_id} 跟踪ID {track_id}，"
            f"全局ID={vehicle_id}",
            flush=True,
        )
        matched_existing_id, similarity = self.find_best_match(vehicle_id, features)
        if matched_existing_id and similarity >= REID_CONFIG["feature_similarity_threshold"]:
            self.redis_client.replace_vehicle_identity(
                vehicle_id,
                matched_existing_id,
                camera_id=camera_id,
                track_id=track_id,
            )
            self.redis_client.save_global_id_mapping(
                camera_id,
                track_id,
                matched_existing_id,
                ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )
            self.redis_client.save_identity_status(
                camera_id,
                track_id,
                STATUS_MATCHED_EXISTING,
                ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )
            print(
                f"[重识别匹配进程] 匹配已有车辆ID：摄像头 {camera_id} 跟踪ID {track_id}，"
                f"{vehicle_id} -> {matched_existing_id}，相似度={similarity:.3f}",
                flush=True,
            )
            return matched_existing_id, similarity, STATUS_MATCHED_EXISTING

        self.redis_client.mark_vehicle_as_matched(vehicle_id)
        print(
            f"[重识别匹配进程] 未匹配到老ID，保持新ID：摄像头 {camera_id} 跟踪ID {track_id}，"
            f"全局ID={vehicle_id}，最高相似度={similarity:.3f}",
            flush=True,
        )
        return vehicle_id, similarity, STATUS_NEW_ID

    def assign_vehicle_id(self, camera_id, track_id, feature, position):
        vehicle_id = self.redis_client.get_global_id_mapping(camera_id, track_id)
        if not vehicle_id:
            vehicle_id = self.generate_global_vehicle_id(camera_id)
            identity_status = STATUS_WAITING_MATCH
            print(
                f"[重识别匹配进程] 新建全局ID：摄像头 {camera_id} 跟踪ID {track_id} -> {vehicle_id}",
                flush=True,
            )
        else:
            identity_status = self.redis_client.get_identity_status(camera_id, track_id) or STATUS_REUSED_ID
            print(
                f"[重识别匹配进程] 继续使用全局ID：摄像头 {camera_id} 跟踪ID {track_id} "
                f"-> {vehicle_id}，状态={identity_status}",
                flush=True,
            )

        self.redis_client.save_global_id_mapping(
            camera_id,
            track_id,
            vehicle_id,
            ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
        )
        self.redis_client.save_identity_status(
            camera_id,
            track_id,
            identity_status,
            ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
        )
        self.redis_client.save_vehicle_feature(vehicle_id, feature, camera_id, track_id)
        self.redis_client.save_vehicle_position(vehicle_id, {
            "vehicle_id": vehicle_id,
            "camera_id": camera_id,
            "track_id": track_id,
            "position": position,
            "identity_status": identity_status,
        })

        matched_vehicle_id, _, matched_status = self.match_vehicle_if_ready(vehicle_id, camera_id, track_id)
        if matched_status:
            identity_status = matched_status
            vehicle_id = matched_vehicle_id
            self.redis_client.save_identity_status(
                camera_id,
                track_id,
                identity_status,
                ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )
            self.redis_client.save_vehicle_position(vehicle_id, {
                "vehicle_id": vehicle_id,
                "camera_id": camera_id,
                "track_id": track_id,
                "position": position,
                "identity_status": identity_status,
            })

        self.sql_client.upsert_vehicle_record(vehicle_id, camera_id, position)
        return vehicle_id

    def process_active_tracks(self):
        for camera_id in [1, 2, 3]:
            try:
                active_key = REDIS_KEYS["active_tracks"].format(camera_id=camera_id)
                tracks_data = self.redis_client.client.hgetall(active_key)

                for track_json in tracks_data.values():
                    track_info = json.loads(track_json)
                    timestamp = track_info["timestamp"]
                    if time.time() - timestamp > REID_CONFIG["temporal_window"]:
                        continue

                    self.assign_vehicle_id(
                        track_info["camera_id"],
                        track_info["track_id"],
                        track_info["feature"],
                        track_info["position"],
                    )
            except Exception as exc:
                print(f"[重识别匹配进程] 处理摄像头 {camera_id} 轨迹失败：{exc}", flush=True)

    def cleanup_stale_vehicle_data_if_needed(self):
        now = time.time()
        cleanup_interval = REID_CONFIG["cleanup_interval_seconds"]
        if now - self.last_cleanup_time < cleanup_interval:
            return

        self.last_cleanup_time = now
        try:
            result = self.redis_client.cleanup_stale_vehicle_data(REID_CONFIG["stale_vehicle_seconds"])
            if result["stale_vehicle_count"] > 0:
                print(
                    f"[重识别匹配进程] 已清理过期车辆：{result['stale_vehicle_count']} 个，"
                    f"删除 Redis 键：{result['deleted_key_count']} 个",
                    flush=True,
                )
        except Exception as exc:
            print(f"[重识别匹配进程] 清理过期车辆失败：{exc}", flush=True)

    def run(self):
        print("[重识别匹配进程] 开始运行", flush=True)
        try:
            while True:
                self.process_active_tracks()
                self.cleanup_stale_vehicle_data_if_needed()
                time.sleep(REID_CONFIG["reid_check_interval"])
        except KeyboardInterrupt:
            print("\n[重识别匹配进程] 收到中断信号", flush=True)
        finally:
            print("[重识别匹配进程] 已停止", flush=True)


if __name__ == "__main__":
    ReIDMatcher().run()
