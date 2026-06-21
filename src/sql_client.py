import time
from datetime import datetime

from src.config import MYSQL_CONFIG


class SQLClient:
    def __init__(self):
        self.enabled = MYSQL_CONFIG.get("enabled", False)
        self.connection = None
        if not self.enabled:
            print("MySQL 持久化未启用", flush=True)
            return

        try:
            import pymysql
        except ImportError:
            print("未安装 pymysql，MySQL 持久化已关闭", flush=True)
            self.enabled = False
            return

        self.pymysql = pymysql
        try:
            self.connect_with_retry()
            self.ensure_schema()
        except Exception as exc:
            print(f"MySQL 不可用，持久化已关闭：{exc}", flush=True)
            self.enabled = False

    def connect_with_retry(self, max_retries=3, interval=2):
        for attempt in range(1, max_retries + 1):
            try:
                self.connection = self.pymysql.connect(
                    host=MYSQL_CONFIG["host"],
                    port=MYSQL_CONFIG["port"],
                    user=MYSQL_CONFIG["user"],
                    password=MYSQL_CONFIG["password"],
                    database=MYSQL_CONFIG["database"],
                    charset=MYSQL_CONFIG["charset"],
                    autocommit=True,
                    cursorclass=self.pymysql.cursors.DictCursor,
                )
                print("MySQL 连接成功", flush=True)
                return
            except self.pymysql.MySQLError as exc:
                print(f"MySQL 连接失败（{attempt}/{max_retries}）：{exc}", flush=True)
                time.sleep(interval)
        raise RuntimeError("MySQL 连接失败")

    def ensure_connection(self):
        if not self.enabled:
            return False
        try:
            self.connection.ping(reconnect=True)
            return True
        except self.pymysql.MySQLError:
            self.connect_with_retry()
            return True

    def ensure_schema(self):
        if not self.ensure_connection():
            return
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS vehicle_records (
                    global_id VARCHAR(64) PRIMARY KEY,
                    camera_id INT NOT NULL,
                    position_x DOUBLE NOT NULL,
                    position_y DOUBLE NOT NULL,
                    first_seen DATETIME NOT NULL,
                    last_updated DATETIME NOT NULL,
                    INDEX idx_last_updated (last_updated),
                    INDEX idx_camera_id (camera_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
                """
            )

    def upsert_vehicle_record(self, global_id, camera_id, position, event_time=None):
        if not self.ensure_connection():
            return
        if not global_id or not isinstance(position, list) or len(position) < 2:
            return

        timestamp = datetime.fromtimestamp(event_time or time.time())
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO vehicle_records (
                    global_id, camera_id, position_x, position_y, first_seen, last_updated
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    camera_id = VALUES(camera_id),
                    position_x = VALUES(position_x),
                    position_y = VALUES(position_y),
                    last_updated = VALUES(last_updated);
                """,
                (
                    global_id,
                    int(camera_id),
                    float(position[0]),
                    float(position[1]),
                    timestamp,
                    timestamp,
                ),
            )

    def list_vehicle_records(self, limit=200):
        if not self.ensure_connection():
            return []
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    global_id,
                    camera_id,
                    position_x,
                    position_y,
                    UNIX_TIMESTAMP(first_seen) AS first_seen,
                    UNIX_TIMESTAMP(last_updated) AS last_updated
                FROM vehicle_records
                ORDER BY last_updated DESC
                LIMIT %s;
                """,
                (int(limit),),
            )
            return cursor.fetchall()
