import multiprocessing
import os
import time

from src.config import CAMERA_CONFIGS, RUNTIME_CONFIG
from src.redis_client import RedisClient
from src.tracker import run_tracker


def _run_tracker_process(camera_config):
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(project_root)
    process_name = f"TrackerProcess_{camera_config['camera_id']}"
    print(f"[{process_name}] 已启动", flush=True)
    try:
        run_tracker(camera_config)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        print(f"[{process_name}] 进程异常：{exc}", flush=True)
    finally:
        print(f"[{process_name}] 已结束", flush=True)


class CameraWorker:
    def __init__(self):
        self.camera_configs = CAMERA_CONFIGS[:3]
        self.tracker_processes = []
        self.redis_client = RedisClient()
        self.running = False
        print("[摄像头管理进程] 初始化完成", flush=True)

    def start_tracker_process(self, camera_config):
        process_name = f"TrackerProcess_{camera_config['camera_id']}"
        process = multiprocessing.Process(
            target=_run_tracker_process,
            args=(camera_config,),
            name=process_name,
        )
        process.start()
        self.tracker_processes.append(process)
        print(f"[摄像头管理进程] 已启动 {process_name}，PID={process.pid}", flush=True)

    def start_all_trackers(self):
        print("[摄像头管理进程] 正在启动所有跟踪器进程", flush=True)
        self.running = True
        for config in self.camera_configs:
            self.start_tracker_process(config)
            time.sleep(0.1)
        print(f"[摄像头管理进程] 已启动 {len(self.tracker_processes)} 个跟踪器进程", flush=True)
        self.wait_until_trackers_ready_and_release()

    def wait_until_trackers_ready_and_release(self):
        expected_camera_ids = {config["camera_id"] for config in self.camera_configs}
        deadline = time.time() + RUNTIME_CONFIG["tracker_ready_timeout_seconds"]
        print("[摄像头管理进程] 正在等待三个跟踪器准备就绪", flush=True)

        while time.time() < deadline and self.running:
            ready_camera_ids = self.redis_client.get_ready_camera_ids()
            if expected_camera_ids.issubset(ready_camera_ids):
                start_time = time.time() + RUNTIME_CONFIG["sync_start_delay_seconds"]
                self.redis_client.set_sync_start_time(start_time)
                print(
                    f"[摄像头管理进程] 三个跟踪器已就绪，统一开始时间={start_time:.3f}",
                    flush=True,
                )
                return
            time.sleep(0.2)

        print("[摄像头管理进程] 等待跟踪器就绪超时，未下发同步开始时间", flush=True)

    def stop_all_trackers(self):
        print("[摄像头管理进程] 正在停止所有跟踪器进程", flush=True)
        self.running = False
        for process in self.tracker_processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5.0)
                if process.is_alive():
                    process.kill()
                    process.join(timeout=2.0)
        self.tracker_processes.clear()
        print("[摄像头管理进程] 所有跟踪器进程已停止", flush=True)

    def get_process_status(self):
        status = []
        for index, process in enumerate(self.tracker_processes):
            status.append({
                "process_name": process.name,
                "is_alive": process.is_alive(),
                "pid": process.pid,
                "camera_id": self.camera_configs[index]["camera_id"],
            })
        return status

    def run(self):
        print("[摄像头管理进程] 开始运行", flush=True)
        try:
            self.start_all_trackers()
            while self.running:
                time.sleep(5)
                for status in self.get_process_status():
                    if not status["is_alive"]:
                        print(
                            f"[摄像头管理进程] 警告：{status['process_name']} "
                            f"(PID={status['pid']}) 已停止"
                        )
        except KeyboardInterrupt:
            print("\n[摄像头管理进程] 收到中断信号", flush=True)
        finally:
            self.stop_all_trackers()
            print("[摄像头管理进程] 已停止", flush=True)


if __name__ == "__main__":
    multiprocessing.set_start_method("spawn", force=True)
    CameraWorker().run()
