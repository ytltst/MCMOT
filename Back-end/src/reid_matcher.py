import json
import math
import time
from datetime import datetime

import numpy as np

from src.config import CROSS_CAMERA_SPATIAL_CONFIG, REID_CONFIG, REDIS_KEYS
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
        print("[ReIDMatcher] initialized", flush=True)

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

    @staticmethod
    def normalize_pair_key(camera_id_a, camera_id_b):
        ordered = sorted([int(camera_id_a), int(camera_id_b)])
        return f"{ordered[0]}-{ordered[1]}"

    @staticmethod
    def point_in_polygon(point, polygon):
        if not point or len(point) < 2 or not polygon:
            return False

        x, y = float(point[0]), float(point[1])
        inside = False
        j = len(polygon) - 1
        for i in range(len(polygon)):
            xi, yi = float(polygon[i][0]), float(polygon[i][1])
            xj, yj = float(polygon[j][0]), float(polygon[j][1])
            intersects = ((yi > y) != (yj > y)) and (
                x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi
            )
            if intersects:
                inside = not inside
            j = i
        return inside

    @staticmethod
    def transform_point(point, matrix):
        if not point or len(point) < 2 or not matrix:
            return None
        x, y = float(point[0]), float(point[1])
        denominator = matrix[2][0] * x + matrix[2][1] * y + matrix[2][2]
        if abs(denominator) < 1e-12:
            return None
        return [
            (matrix[0][0] * x + matrix[0][1] * y + matrix[0][2]) / denominator,
            (matrix[1][0] * x + matrix[1][1] * y + matrix[1][2]) / denominator,
        ]

    def get_spatial_pair_config(self, camera_id_a, camera_id_b):
        if not CROSS_CAMERA_SPATIAL_CONFIG.get("enabled", False):
            return None
        pair_key = self.normalize_pair_key(camera_id_a, camera_id_b)
        pair_config = CROSS_CAMERA_SPATIAL_CONFIG.get("pairs", {}).get(pair_key)
        if not pair_config or not pair_config.get("enabled", False):
            return None
        return pair_config

    def latest_vehicle_observation(self, vehicle_id, vehicle_data):
        live_position = self.redis_client.get_vehicle_position(vehicle_id)
        if live_position and live_position.get("position"):
            return {
                "camera_id": live_position.get("camera_id"),
                "track_id": live_position.get("track_id"),
                "position": live_position.get("position"),
                "timestamp": live_position.get("timestamp", 0),
            }

        metadata = [
            item for item in vehicle_data.get("metadata", [])
            if item.get("position") and item.get("camera_id") is not None
        ]
        if not metadata:
            return None
        return max(metadata, key=lambda item: float(item.get("timestamp", 0)))

    def compute_spatial_match(self, current_camera_id, current_position, candidate_observation):
        if not current_position or not candidate_observation:
            return None

        candidate_camera_id = candidate_observation.get("camera_id")
        candidate_position = candidate_observation.get("position")
        if candidate_camera_id is None or candidate_position is None:
            return None
        if int(current_camera_id) == int(candidate_camera_id):
            return None

        pair_config = self.get_spatial_pair_config(current_camera_id, candidate_camera_id)
        if not pair_config:
            return None

        current_camera_key = str(int(current_camera_id))
        candidate_camera_key = str(int(candidate_camera_id))
        overlap_regions = pair_config.get("overlap_regions", {})
        if not self.point_in_polygon(current_position, overlap_regions.get(current_camera_key)):
            return None
        if not self.point_in_polygon(candidate_position, overlap_regions.get(candidate_camera_key)):
            return None

        transforms = pair_config.get("transforms", {})
        current_projected = self.transform_point(current_position, transforms.get(current_camera_key))
        candidate_projected = self.transform_point(candidate_position, transforms.get(candidate_camera_key))
        if not current_projected or not candidate_projected:
            return None

        max_distance = float(pair_config.get("max_distance", 0))
        if max_distance <= 0:
            return None

        distance = math.hypot(
            current_projected[0] - candidate_projected[0],
            current_projected[1] - candidate_projected[1],
        )
        spatial_score = max(0.0, 1.0 - distance / max_distance)
        return {
            "distance": distance,
            "max_distance": max_distance,
            "spatial_score": spatial_score,
            "config": pair_config,
            "candidate_camera_id": int(candidate_camera_id),
        }

    def should_take_authority(self, vehicle_id, camera_id):
        if not CROSS_CAMERA_SPATIAL_CONFIG.get("authority_enabled", True):
            return True

        authority = self.redis_client.get_vehicle_authority(vehicle_id)
        if not authority:
            return True
        if int(authority.get("camera_id")) == int(camera_id):
            return True

        priority = [int(item) for item in CROSS_CAMERA_SPATIAL_CONFIG.get("handoff_camera_priority", [])]
        current_camera_id = int(camera_id)
        authority_camera_id = int(authority.get("camera_id"))
        if current_camera_id not in priority or authority_camera_id not in priority:
            return False
        return priority.index(current_camera_id) <= priority.index(authority_camera_id)

    @staticmethod
    def normalized_position_distance(position_a, position_b):
        if not position_a or not position_b:
            return float("inf")
        return math.hypot(float(position_a[0]) - float(position_b[0]), float(position_a[1]) - float(position_b[1]))

    def find_bootstrap_handoff_vehicle_id(self, camera_id, position):
        config = CROSS_CAMERA_SPATIAL_CONFIG.get("bootstrap_handoff", {})
        if not config.get("enabled", False):
            return None
        if int(camera_id) != int(config.get("target_camera_id")):
            return None

        candidates = self.redis_client.get_recent_vehicle_positions_by_camera(
            config.get("source_camera_id"),
            float(config.get("max_candidate_age_seconds", 30)),
        )
        max_distance = float(config.get("max_normalized_distance", 1.0))
        best_candidate = None
        best_distance = float("inf")

        for candidate in candidates:
            candidate_vehicle_id = candidate.get("vehicle_id")
            if not candidate_vehicle_id:
                continue
            authority = self.redis_client.get_vehicle_authority(candidate_vehicle_id)
            if authority and int(authority.get("camera_id", -1)) == int(camera_id):
                continue
            distance = self.normalized_position_distance(position, candidate.get("position"))
            if distance <= max_distance and distance < best_distance:
                best_distance = distance
                best_candidate = candidate

        if best_candidate:
            print(
                f"[ReIDMatcher] bootstrap handoff camera={camera_id} "
                f"track inherits vehicle={best_candidate.get('vehicle_id')} "
                f"from camera={best_candidate.get('camera_id')} track={best_candidate.get('track_id')} "
                f"distance={best_distance:.3f}",
                flush=True,
            )
            return best_candidate.get("vehicle_id")
        return None

    def find_best_match(self, current_vehicle_id, current_features, current_camera_id, current_position):
        best_match = None
        best_rejected_similarity = 0.0

        for vehicle_data in self.redis_client.get_all_vehicle_features():
            vehicle_id = vehicle_data["vehicle_id"]
            if vehicle_id == current_vehicle_id:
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

            best_rejected_similarity = max(best_rejected_similarity, max_similarity_for_vehicle)
            final_score = max_similarity_for_vehicle
            match_reason = "feature"

            spatial_result = self.compute_spatial_match(
                current_camera_id,
                current_position,
                self.latest_vehicle_observation(vehicle_id, vehicle_data),
            )
            if spatial_result:
                pair_config = spatial_result["config"]
                if (
                    spatial_result["distance"] <= spatial_result["max_distance"]
                    and max_similarity_for_vehicle >= float(pair_config.get("min_feature_similarity", 0))
                ):
                    final_score = (
                        float(pair_config.get("feature_score_weight", 0.55)) * max_similarity_for_vehicle
                        + float(pair_config.get("spatial_score_weight", 0.45)) * spatial_result["spatial_score"]
                    )
                    if final_score >= float(pair_config.get("score_threshold", 0.62)):
                        match_reason = "spatial"

            accepted = (
                max_similarity_for_vehicle >= REID_CONFIG["feature_similarity_threshold"]
                or match_reason == "spatial"
            )
            if not accepted:
                continue

            if not best_match or final_score > best_match["score"]:
                best_match = {
                    "vehicle_id": vehicle_id,
                    "similarity": max_similarity_for_vehicle,
                    "score": final_score,
                    "reason": match_reason,
                    "spatial": spatial_result,
                }

        return best_match, best_rejected_similarity

    def match_vehicle_if_ready(self, vehicle_id, camera_id, track_id, position):
        vehicle_data = self.redis_client.get_vehicle_feature(vehicle_id)
        if not vehicle_data or vehicle_data.get("has_matched") is True:
            return vehicle_id, None, None

        features = vehicle_data.get("features", [])
        min_features_for_spatial = int(CROSS_CAMERA_SPATIAL_CONFIG.get("min_features_for_spatial_match", 1))
        if len(features) < min_features_for_spatial:
            print(
                f"[ReIDMatcher] waiting features camera={camera_id} track={track_id} "
                f"{len(features)}/{min_features_for_spatial}",
                flush=True,
            )
            return vehicle_id, None, None

        print(
            f"[ReIDMatcher] matching camera={camera_id} track={track_id} vehicle={vehicle_id}",
            flush=True,
        )
        match, best_similarity = self.find_best_match(vehicle_id, features, camera_id, position)
        if match:
            matched_existing_id = match["vehicle_id"]
            similarity = match["similarity"]
            self.redis_client.replace_vehicle_identity(
                vehicle_id,
                matched_existing_id,
                camera_id=camera_id,
                track_id=track_id,
            )
            if self.should_take_authority(matched_existing_id, camera_id):
                self.redis_client.save_vehicle_authority(
                    matched_existing_id,
                    camera_id,
                    track_id,
                    ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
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

            spatial = match.get("spatial") or {}
            print(
                f"[ReIDMatcher] matched camera={camera_id} track={track_id} "
                f"{vehicle_id}->{matched_existing_id} reason={match['reason']} "
                f"similarity={similarity:.3f} distance={spatial.get('distance', -1):.3f} "
                f"score={match['score']:.3f}",
                flush=True,
            )
            return matched_existing_id, similarity, STATUS_MATCHED_EXISTING

        self.redis_client.mark_vehicle_as_matched(vehicle_id)
        if self.should_take_authority(vehicle_id, camera_id):
            self.redis_client.save_vehicle_authority(
                vehicle_id,
                camera_id,
                track_id,
                ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )
        print(
            f"[ReIDMatcher] no match camera={camera_id} track={track_id} "
            f"vehicle={vehicle_id} best_similarity={best_similarity:.3f}",
            flush=True,
        )
        return vehicle_id, best_similarity, STATUS_NEW_ID

    def assign_vehicle_id(self, camera_id, track_id, feature, position):
        vehicle_id = self.redis_client.get_global_id_mapping(camera_id, track_id)
        if not vehicle_id:
            vehicle_id = self.redis_client.find_recent_vehicle_id_by_track(
                camera_id,
                track_id,
                max_age_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )
            if vehicle_id:
                identity_status = self.redis_client.get_identity_status(camera_id, track_id) or STATUS_REUSED_ID
                print(f"[ReIDMatcher] recovered vehicle camera={camera_id} track={track_id} -> {vehicle_id}", flush=True)
            else:
                vehicle_id = self.find_bootstrap_handoff_vehicle_id(camera_id, position)
                if vehicle_id:
                    identity_status = STATUS_MATCHED_EXISTING
                    self.redis_client.save_vehicle_authority(
                        vehicle_id,
                        camera_id,
                        track_id,
                        ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
                    )
                else:
                    vehicle_id = self.generate_global_vehicle_id(camera_id)
                    identity_status = STATUS_WAITING_MATCH
                    print(f"[ReIDMatcher] new vehicle camera={camera_id} track={track_id} -> {vehicle_id}", flush=True)
        else:
            identity_status = self.redis_client.get_identity_status(camera_id, track_id) or STATUS_REUSED_ID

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
        self.redis_client.save_vehicle_feature(vehicle_id, feature, camera_id, track_id, position=position)

        matched_vehicle_id, _, matched_status = self.match_vehicle_if_ready(vehicle_id, camera_id, track_id, position)
        if matched_status:
            identity_status = matched_status
            vehicle_id = matched_vehicle_id
            self.redis_client.save_identity_status(
                camera_id,
                track_id,
                identity_status,
                ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )

        vehicle_data = self.redis_client.get_vehicle_feature(vehicle_id)
        is_ready_to_display = bool(matched_status) or bool(vehicle_data and vehicle_data.get("has_matched") is True)
        if is_ready_to_display and not self.redis_client.get_vehicle_authority(vehicle_id):
            self.redis_client.save_vehicle_authority(
                vehicle_id,
                camera_id,
                track_id,
                ttl_seconds=REID_CONFIG["mapping_ttl_seconds"],
            )

        has_authority = self.redis_client.current_track_has_authority(vehicle_id, camera_id, track_id)
        if is_ready_to_display and has_authority:
            self.redis_client.save_vehicle_position(vehicle_id, {
                "vehicle_id": vehicle_id,
                "entity_key": vehicle_id,
                "camera_id": camera_id,
                "track_id": track_id,
                "position": position,
                "identity_status": identity_status,
            })
            self.sql_client.upsert_vehicle_record(vehicle_id, camera_id, position)
        elif not is_ready_to_display:
            self.redis_client.delete_vehicle_position(vehicle_id)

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
                print(f"[ReIDMatcher] failed camera={camera_id}: {exc}", flush=True)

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
                    f"[ReIDMatcher] cleaned stale vehicles={result['stale_vehicle_count']} "
                    f"deleted_keys={result['deleted_key_count']}",
                    flush=True,
                )
        except Exception as exc:
            print(f"[ReIDMatcher] cleanup failed: {exc}", flush=True)

    def run(self):
        print("[ReIDMatcher] running", flush=True)
        try:
            while True:
                self.process_active_tracks()
                self.cleanup_stale_vehicle_data_if_needed()
                time.sleep(REID_CONFIG["reid_check_interval"])
        except KeyboardInterrupt:
            print("\n[ReIDMatcher] interrupted", flush=True)
        finally:
            print("[ReIDMatcher] stopped", flush=True)


if __name__ == "__main__":
    ReIDMatcher().run()
