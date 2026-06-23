"""
诊断采集工作线程
- 使用 collect_diag() 采集诊断信息
"""
import time
from pathlib import Path
from datetime import datetime
from workers.base_worker import BaseWorker
from core.collector import collect_diag


class CollectWorker(BaseWorker):
    """单台设备诊断信息采集"""

    def __init__(self, ip: str, port: int,
                 username: str, password: str,
                 device_name: str = "",
                 timeout: int = 900):
        super().__init__()
        self.ip = ip
        self.port = port
        self.username = username
        self.password = password
        self.device_name = device_name
        self.timeout = timeout

    def safe_run(self):
        import time as _time
        _t0 = _time.time()
        self.report_device_progress(self.ip, "[系统] 开始采集诊断信息...")

        # 输出目录 & 文件名
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = "data/auto"

        def _cb(msg):
            elapsed = int(_time.time() - _t0)
            self.report_device_progress(self.ip, f"[{elapsed}s] {msg}")

        try:
            result = collect_diag(
                ip=self.ip, port=self.port,
                username=self.username, password=self.password,
                output_dir=out_dir,
                device_name=self.device_name,
                timestamp=ts,
                timeout=self.timeout,
                progress_callback=_cb,
            )
        except Exception as e:
            result = {
                "status": "failed",
                "file_path": None,
                "file_size": None,
                "duration_seconds": 0,
                "error": f"采集线程异常: {e}",
            }

        # 转换为 UI 兼容格式
        result["ip"] = self.ip
        result["success"] = result["status"] == "success"
        result["diag_file"] = result.get("file_path") or ""

        self.report_device_result(self.ip, result)
        self.report_finished(result)


class BatchCollectWorker(BaseWorker):
    """批量诊断采集"""

    def __init__(self, devices: list, timeout: int = 900):
        """
        Args:
            devices: [(ip, port, username, password, hostname), ...]
            timeout: 每台设备采集总超时秒数（默认 900=15min）
        """
        super().__init__()
        self.devices = devices
        self.timeout = timeout

    def safe_run(self):
        total = len(self.devices)
        if total == 0:
            self.report_progress("[系统] 没有需要采集的设备")
            self.report_finished(None)
            return

        self.report_progress(f"[系统] 开始批量采集 {total} 台设备诊断信息...")

        # 所有设备共用同一个时间戳
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        out_dir = "data/auto"

        for idx, device in enumerate(self.devices, start=1):
            ip, port, username, password, hostname = device
            _d0 = time.time()

            def _cb(msg, _ip=ip):
                elapsed = int(time.time() - _d0)
                self.report_device_progress(_ip, f"[{elapsed}s] {msg}")

            self.report_device_progress(
                ip, f"[{idx}/{total}] 开始采集诊断信息...")

            try:
                result = collect_diag(
                    ip=ip, port=port,
                    username=username, password=password,
                    output_dir=out_dir,
                    device_name=hostname,
                    timestamp=ts,
                    timeout=self.timeout,
                    progress_callback=_cb,
                )
            except Exception as e:
                # 单台设备异常隔离：不中断后续设备采集
                result = {
                    "status": "failed",
                    "file_path": None,
                    "file_size": None,
                    "duration_seconds": 0,
                    "error": f"采集线程异常: {e}",
                }

            # 转换为 UI 兼容格式
            result["ip"] = ip
            result["success"] = result["status"] == "success"
            result["diag_file"] = result.get("file_path") or ""

            self.report_device_result(ip, result)
            self.report_progress(f"[系统] [{idx}/{total}] {ip} 采集完成")

        self.report_progress(f"[系统] ✅ 批量采集完成（{total} 台）")
        self.report_finished(None)
