import json
import time

import numpy as np
import redis

from src.config import REDIS_CONFIG, REDIS_KEYS, REID_CONFIG


class RedisClient:
    def __init__(self):
        self.client = redis.Redis(
            host=REDIS_CONFIG["host"],
            port=REDIS_CONFIG["port"],
            db=REDIS_CONFIG["db"],
            password=REDIS_CONFIG["password"],
            decode_responses=REDIS_CONFIG["decode_responses"],
        )
        self.client.ping()
        print("Redis 连接成功", flush=True)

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

    def save_vehicle_feature(self, vehicle_global_id, feature_vector, camera_id, track_id, position=None):
        key = REDIS_KEYS["vehicle_features"].format(vehicle_global_id=vehicle_global_id)
        existing_data = self.client.get(key)

        if existing_data:
            vehicle_data = json.loads(existing_data)
            features_list = vehicle_data.get("features", [])
        else:
            vehicle_data = {
                "vehicle_id": vehicle_global_id,
                "features": [],
                "metadata": [],
                "has_matched": False,
            }
            features_list = []

        vehicle_data["vehicle_id"] = vehicle_global_id
        vehicle_data.setdefault("metadata", [])
        vehicle_data.setdefault("has_matched", False)

        if len(features_list) < REID_CONFIG["max_features_per_vehicle"]:
            features_list.append(feature_vector)
            vehicle_data["metadata"].append({
                "camera_id": camera_id,
                "track_id": track_id,
                "position": position,
                "timestamp": time.time(),
            })
        else:
            similarities = [
                (index, self.cosine_similarity(feature_vector, stored_feature))
                for index, stored_feature in enumerate(features_list)
            ]
            similarities.sort(key=lambda item: item[1], reverse=True)
            replace_index = similarities[0][0]
            features_list[replace_index] = feature_vector
            if len(vehicle_data["metadata"]) > replace_index:
                vehicle_data["metadata"][replace_index] = {
                    "camera_id": camera_id,
                    "track_id": track_id,
                    "position": position,
                    "timestamp": time.time(),
                }

        vehicle_data["features"] = features_list
        vehicle_data["timestamp"] = time.time()
        self.client.set(key, json.dumps(vehicle_data))
        return vehicle_data

    def get_vehicle_feature(self, vehicle_global_id):
        key = REDIS_KEYS["vehicle_features"].format(vehicle_global_id=vehicle_global_id)
        data = self.client.get(key)
        return json.loads(data) if data else None

    def save_global_id_mapping(self, camera_id, track_id, vehicle_global_id, ttl_seconds=None):
        key = REDIS_KEYS["global_id_mapping"].format(camera_id=camera_id, track_id=track_id)
        if ttl_seconds and ttl_seconds > 0:
            self.client.setex(key, int(ttl_seconds), vehicle_global_id)
        else:
            self.client.set(key, vehicle_global_id)

    def get_global_id_mapping(self, camera_id, track_id):
        key = REDIS_KEYS["global_id_mapping"].format(camera_id=camera_id, track_id=track_id)
        return self.client.get(key)

    def save_identity_status(self, camera_id, track_id, status, ttl_seconds=None):
        key = REDIS_KEYS["identity_status"].format(camera_id=camera_id, track_id=track_id)
        if ttl_seconds and ttl_seconds > 0:
            self.client.setex(key, int(ttl_seconds), status)
        else:
            self.client.set(key, status)

    def get_identity_status(self, camera_id, track_id):
        key = REDIS_KEYS["identity_status"].format(camera_id=camera_id, track_id=track_id)
        return self.client.get(key)

    def save_vehicle_position(self, vehicle_global_id, position_data):
        key = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id=vehicle_global_id)
        position_data["timestamp"] = time.time()
        self.client.set(key, json.dumps(position_data))

    def get_vehicle_position(self, vehicle_global_id):
        key = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id=vehicle_global_id)
        data = self.client.get(key)
        return json.loads(data) if data else None

    def delete_vehicle_position(self, vehicle_global_id):
        key = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id=vehicle_global_id)
        self.client.delete(key)

    def save_vehicle_authority(self, vehicle_global_id, camera_id, track_id, ttl_seconds=None):
        key = REDIS_KEYS["vehicle_authority"].format(vehicle_global_id=vehicle_global_id)
        payload = {
            "vehicle_id": vehicle_global_id,
            "camera_id": int(camera_id),
            "track_id": int(track_id),
            "timestamp": time.time(),
        }
        if ttl_seconds and ttl_seconds > 0:
            self.client.setex(key, int(ttl_seconds), json.dumps(payload))
        else:
            self.client.set(key, json.dumps(payload))
        return payload

    def get_vehicle_authority(self, vehicle_global_id):
        key = REDIS_KEYS["vehicle_authority"].format(vehicle_global_id=vehicle_global_id)
        data = self.client.get(key)
        return json.loads(data) if data else None

    def current_track_has_authority(self, vehicle_global_id, camera_id, track_id):
        authority = self.get_vehicle_authority(vehicle_global_id)
        if not authority:
            return True
        return (
            int(authority.get("camera_id")) == int(camera_id)
            and int(authority.get("track_id")) == int(track_id)
        )

    def get_all_vehicle_features(self):
        pattern = REDIS_KEYS["vehicle_features"].format(vehicle_global_id="*")
        vehicles = []
        for key in self.client.scan_iter(match=pattern):
            data = self.client.get(key)
            if not data:
                continue
            vehicle_data = json.loads(data)
            if "features" in vehicle_data and vehicle_data["features"]:
                vehicle_data["feature"] = vehicle_data["features"][0]
            vehicles.append(vehicle_data)
        return vehicles

    def find_recent_vehicle_id_by_track(self, camera_id, track_id, max_age_seconds=None):
        now = time.time()
        best_vehicle_id = None
        best_timestamp = 0.0

        position_pattern = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id="*")
        for key in self.client.scan_iter(match=position_pattern):
            data = self.client.get(key)
            if not data:
                continue
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                continue
            if int(payload.get("camera_id", -1)) != int(camera_id) or int(payload.get("track_id", -1)) != int(track_id):
                continue
            timestamp = float(payload.get("timestamp", 0))
            if max_age_seconds and now - timestamp > max_age_seconds:
                continue
            if timestamp > best_timestamp:
                best_timestamp = timestamp
                best_vehicle_id = payload.get("vehicle_id")

        for vehicle_data in self.get_all_vehicle_features():
            for metadata in vehicle_data.get("metadata", []):
                if int(metadata.get("camera_id", -1)) != int(camera_id) or int(metadata.get("track_id", -1)) != int(track_id):
                    continue
                timestamp = float(metadata.get("timestamp", 0))
                if max_age_seconds and now - timestamp > max_age_seconds:
                    continue
                if timestamp > best_timestamp:
                    best_timestamp = timestamp
                    best_vehicle_id = vehicle_data.get("vehicle_id")

        return best_vehicle_id

    def get_recent_vehicle_positions_by_camera(self, camera_id, max_age_seconds):
        now = time.time()
        positions = []
        pattern = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id="*")
        for key in self.client.scan_iter(match=pattern):
            data = self.client.get(key)
            if not data:
                continue
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                continue
            if int(payload.get("camera_id", -1)) != int(camera_id):
                continue
            timestamp = float(payload.get("timestamp", 0))
            if max_age_seconds and now - timestamp > max_age_seconds:
                continue
            positions.append(payload)
        return positions

    def get_active_vehicle_ids(self):
        active_vehicle_ids = set()
        active_pattern = REDIS_KEYS["active_tracks"].format(camera_id="*")
        for active_key in self.client.scan_iter(match=active_pattern):
            try:
                camera_id = active_key.rsplit(":", 1)[-1]
            except Exception:
                continue
            for track_id in self.client.hkeys(active_key):
                vehicle_id = self.get_global_id_mapping(camera_id, track_id)
                if vehicle_id:
                    active_vehicle_ids.add(vehicle_id)
        return active_vehicle_ids

    def mark_vehicle_as_matched(self, vehicle_global_id):
        key = REDIS_KEYS["vehicle_features"].format(vehicle_global_id=vehicle_global_id)
        data = self.client.get(key)
        if not data:
            return
        vehicle_data = json.loads(data)
        vehicle_data["has_matched"] = True
        self.client.set(key, json.dumps(vehicle_data))

    def replace_vehicle_identity(self, source_vehicle_id, target_vehicle_id, camera_id=None, track_id=None):
        if source_vehicle_id == target_vehicle_id:
            return

        source_feature_key = REDIS_KEYS["vehicle_features"].format(vehicle_global_id=source_vehicle_id)
        target_feature_key = REDIS_KEYS["vehicle_features"].format(vehicle_global_id=target_vehicle_id)
        source_position_key = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id=source_vehicle_id)
        target_position_key = REDIS_KEYS["vehicle_positions"].format(vehicle_global_id=target_vehicle_id)
        source_match_key = REDIS_KEYS["cross_camera_matches"].format(vehicle_global_id=source_vehicle_id)
        target_match_key = REDIS_KEYS["cross_camera_matches"].format(vehicle_global_id=target_vehicle_id)
        source_authority_key = REDIS_KEYS["vehicle_authority"].format(vehicle_global_id=source_vehicle_id)

        source_feature_data = self.client.get(source_feature_key)
        source_position_data = self.client.get(source_position_key)

        if source_feature_data:
            vehicle_data = json.loads(source_feature_data)
            vehicle_data["vehicle_id"] = target_vehicle_id
            vehicle_data["has_matched"] = True
            vehicle_data["replaced_temporary_vehicle_id"] = source_vehicle_id
            vehicle_data["timestamp"] = time.time()
            self.client.set(target_feature_key, json.dumps(vehicle_data))

        if source_position_data:
            position_data = json.loads(source_position_data)
            position_data["vehicle_id"] = target_vehicle_id
            position_data["timestamp"] = time.time()
            self.client.set(target_position_key, json.dumps(position_data))

        self.client.delete(source_feature_key, source_position_key, source_match_key, target_match_key, source_authority_key)

        current_mapping_key = None
        current_status_key = None
        if camera_id is not None and track_id is not None:
            current_mapping_key = REDIS_KEYS["global_id_mapping"].format(
                camera_id=camera_id,
                track_id=track_id,
            )
            current_status_key = REDIS_KEYS["identity_status"].format(
                camera_id=camera_id,
                track_id=track_id,
            )

        mapping_pattern = REDIS_KEYS["global_id_mapping"].format(camera_id="*", track_id="*")
        for key in self.client.scan_iter(match=mapping_pattern):
            mapped_vehicle_id = self.client.get(key)
            if key == current_mapping_key:
                self.client.setex(key, REID_CONFIG["mapping_ttl_seconds"], target_vehicle_id)
            elif mapped_vehicle_id in {source_vehicle_id, target_vehicle_id}:
                self.client.delete(key)

        if current_status_key:
            self.client.setex(
                current_status_key,
                REID_CONFIG["mapping_ttl_seconds"],
                "经过匹配分配已有ID",
            )

    def cleanup_stale_vehicle_data(self, stale_seconds):
        now = time.time()
        cutoff = now - stale_seconds
        stale_vehicle_ids = set()

        for key_name in ("vehicle_positions", "vehicle_features"):
            pattern = REDIS_KEYS[key_name].format(vehicle_global_id="*")
            for key in self.client.scan_iter(match=pattern):
                data = self.client.get(key)
                if not data:
                    continue
                try:
                    payload = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if payload.get("timestamp", 0) < cutoff:
                    stale_vehicle_ids.add(payload.get("vehicle_id") or key.rsplit(":", 1)[-1])

        deleted_keys = 0
        for vehicle_id in stale_vehicle_ids:
            deleted_keys += self.client.delete(
                REDIS_KEYS["vehicle_positions"].format(vehicle_global_id=vehicle_id),
                REDIS_KEYS["vehicle_authority"].format(vehicle_global_id=vehicle_id),
                REDIS_KEYS["vehicle_features"].format(vehicle_global_id=vehicle_id),
                REDIS_KEYS["cross_camera_matches"].format(vehicle_global_id=vehicle_id),
            )

        mapping_pattern = REDIS_KEYS["global_id_mapping"].format(camera_id="*", track_id="*")
        for key in self.client.scan_iter(match=mapping_pattern):
            if self.client.get(key) in stale_vehicle_ids:
                deleted_keys += self.client.delete(key)

        return {
            "stale_vehicle_count": len(stale_vehicle_ids),
            "deleted_key_count": int(deleted_keys),
        }

    def clear_camera_tracks(self, camera_id):
        pattern = REDIS_KEYS["track_features"].format(camera_id=camera_id, track_id="*")
        keys = list(self.client.scan_iter(match=pattern))
        keys.append(REDIS_KEYS["active_tracks"].format(camera_id=camera_id))
        keys.append(REDIS_KEYS["latest_frame"].format(camera_id=camera_id))
        keys.extend(list(self.client.scan_iter(match=REDIS_KEYS["identity_status"].format(camera_id=camera_id, track_id="*"))))
        if keys:
            self.client.delete(*keys)

    def clear_runtime_state(self):
        keys = []
        patterns = [
            REDIS_KEYS["track_features"].format(camera_id="*", track_id="*"),
            REDIS_KEYS["active_tracks"].format(camera_id="*"),
            REDIS_KEYS["latest_frame"].format(camera_id="*"),
            REDIS_KEYS["global_id_mapping"].format(camera_id="*", track_id="*"),
            REDIS_KEYS["identity_status"].format(camera_id="*", track_id="*"),
            REDIS_KEYS["vehicle_positions"].format(vehicle_global_id="*"),
            REDIS_KEYS["vehicle_authority"].format(vehicle_global_id="*"),
            REDIS_KEYS["vehicle_features"].format(vehicle_global_id="*"),
            REDIS_KEYS["cross_camera_matches"].format(vehicle_global_id="*"),
            REDIS_KEYS["tracker_ready"].format(camera_id="*"),
        ]
        for pattern in patterns:
            keys.extend(list(self.client.scan_iter(match=pattern)))
        if keys:
            self.client.delete(*keys)
        self.client.delete(REDIS_KEYS["sync_start_time"])
        return len(keys)

    def save_camera_frame(self, camera_id, frame_payload):
        key = REDIS_KEYS["latest_frame"].format(camera_id=camera_id)
        self.client.set(key, json.dumps(frame_payload))

    def mark_tracker_ready(self, camera_id, payload=None):
        key = REDIS_KEYS["tracker_ready"].format(camera_id=camera_id)
        ready_payload = payload or {}
        ready_payload["camera_id"] = int(camera_id)
        ready_payload["timestamp"] = time.time()
        self.client.set(key, json.dumps(ready_payload))

    def get_ready_camera_ids(self):
        ready_ids = set()
        pattern = REDIS_KEYS["tracker_ready"].format(camera_id="*")
        for key in self.client.scan_iter(match=pattern):
            try:
                ready_ids.add(int(key.rsplit(":", 1)[-1]))
            except ValueError:
                continue
        return ready_ids

    def set_sync_start_time(self, start_time):
        self.client.set(REDIS_KEYS["sync_start_time"], str(float(start_time)))

    def get_sync_start_time(self):
        value = self.client.get(REDIS_KEYS["sync_start_time"])
        return float(value) if value else None

    def ping(self):
        return self.client.ping()
