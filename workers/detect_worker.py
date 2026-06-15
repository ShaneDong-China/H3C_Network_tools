"""
设备状态检测工作线程
- DetectWorker: 单台设备检测（由 QThreadPool 并发管理）
- 不再使用串行的 BatchDetectWorker
"""
import time
from workers.base_worker import BaseWorker
from core.collector import DeviceCollector


class DetectWorker(BaseWorker):
    """单台设备状态检测工作线程"""

    def __init__(self, ip: str, port: int, username: str, password: str):
        """
        Args:
            ip: 设备 IP
            port: SSH 端口
            username: 用户名
            password: 密码
        """
        super().__init__()
        self.ip = ip
        self.port = port
        self.username = username
        self.password = password
        self.collector = DeviceCollector()

    def safe_run(self):
        """执行单台设备检测"""
        import time as _time
        _t0 = _time.time()
        self.report_device_progress(self.ip, "检测中...")

        def _cb(msg):
            elapsed = int(_time.time() - _t0)
            self.report_device_progress(self.ip, f"[{elapsed}s] {msg}")

        info = self.collector.detect(
            host=self.ip, port=self.port,
            username=self.username, password=self.password,
            progress_callback=_cb,
        )

        result = {"ip": self.ip, "info": info}
        self.report_device_result(self.ip, result)
        self.report_finished(result)
