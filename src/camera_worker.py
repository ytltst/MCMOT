import os
import threading
import multiprocessing
import time
from src.config import CAMERA_CONFIGS, THREAD_CONFIG
from src.tracker import run_tracker, TrackerWorker


def _run_tracker_process(camera_config):
    """全局函数，用于在子进程中运行tracker"""
    # 设置工作目录为项目根目录（src的上一级）
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(project_root)
    process_name = f"TrackerProcess_{camera_config['camera_id']}"
    print(f"[{process_name}] 进程启动")
    try:
        run_tracker(camera_config)
    except Exception as e:
        print(f"[{process_name}] 进程异常: {e}")
    finally:
        print(f"[{process_name}] 进程结束")


class CameraWorker:
    def __init__(self):
        """初始化CameraWorker，管理三个tracker进程"""
        self.camera_configs = CAMERA_CONFIGS[:3]  # 取前3个摄像头配置
        self.tracker_threads = []
        self.tracker_processes = []
        self.running = False

        print("[CameraWorker] 初始化完成")

    def start_tracker_process(self, camera_config):
        """
        在单独进程中启动tracker
        """
        process_name = f"TrackerProcess_{camera_config['camera_id']}"

        process = multiprocessing.Process(target=_run_tracker_process, args=(camera_config,), name=process_name)
        process.start()

        self.tracker_processes.append(process)
        print(f"[CameraWorker] 已启动进程: {process_name} (PID: {process.pid})")

    def start_all_trackers(self):
        """启动所有tracker进程"""
        print("[CameraWorker] 启动所有Tracker进程...")
        self.running = True

        for config in self.camera_configs:
            self.start_tracker_process(config)
            time.sleep(0.5)  # 稍微延迟启动，避免资源竞争

        print(f"[CameraWorker] 所有Tracker进程已启动，共 {len(self.tracker_processes)} 个进程")

    def stop_all_trackers(self):
        """停止所有tracker进程"""
        print("[CameraWorker] 停止所有Tracker进程...")
        self.running = False

        # 等待所有进程结束
        for process in self.tracker_processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=5.0)

        self.tracker_processes.clear()
        print("[CameraWorker] 所有Tracker进程已停止")

    def get_process_status(self):
        """获取所有进程的状态"""
        status = []
        for i, process in enumerate(self.tracker_processes):
            status.append({
                'process_name': process.name,
                'is_alive': process.is_alive(),
                'pid': process.pid,
                'camera_id': self.camera_configs[i]['camera_id']
            })
        return status

    def run(self):
        """运行CameraWorker"""
        print("[CameraWorker] CameraWorker开始运行")

        try:
            # 启动所有tracker进程
            self.start_all_trackers()

            # 主循环 - 监控进程状态
            while self.running:
                time.sleep(10)

                # 检查进程状态
                status = self.get_process_status()
                for s in status:
                    if not s['is_alive']:
                        print(f"[CameraWorker] 警告: {s['process_name']} (PID: {s['pid']}) 已停止")

        except KeyboardInterrupt:
            print("\n[CameraWorker] 被用户中断")
        except Exception as e:
            print(f"[CameraWorker] 运行出错: {e}")
        finally:
            self.stop_all_trackers()
            print("[CameraWorker] CameraWorker已停止")


if __name__ == '__main__':
    multiprocessing.set_start_method('spawn', force=True)
    worker = CameraWorker()
    worker.run()
