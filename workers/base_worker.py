"""
工作线程基类
- 基于 QRunnable + Signal 的非阻塞任务
- 支持进度回调和结果返回
"""
import traceback
from PySide6.QtCore import QRunnable, QObject, Signal


class WorkerSignals(QObject):
    """工作线程信号"""

    # (message)
    progress = Signal(str)
    # (device_ip, message)
    device_progress = Signal(str, str)
    # (device_ip, result_dict)
    device_result = Signal(str, dict)
    # (result_object)
    finished = Signal(object)
    # (error_message)
    error = Signal(str)


class BaseWorker(QRunnable):
    """工作线程基类

    用法:
        worker = DetectWorker(devices, callback)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.device_result.connect(self._on_device_result)
        QThreadPool.globalInstance().start(worker)
    """

    def __init__(self):
        super().__init__()
        self.signals = WorkerSignals()

    def report_progress(self, message: str):
        """发送进度消息"""
        self.signals.progress.emit(message)

    def report_device_progress(self, ip: str, message: str):
        """发送设备级进度"""
        self.signals.device_progress.emit(ip, message)

    def report_device_result(self, ip: str, result: dict):
        """发送设备结果"""
        self.signals.device_result.emit(ip, result)

    def report_error(self, error: str):
        """发送错误"""
        self.signals.error.emit(error)

    def report_finished(self, result=None):
        """发送完成信号"""
        self.signals.finished.emit(result)

    def safe_run(self):
        """子类实现具体逻辑"""
        raise NotImplementedError

    def run(self):
        """QRunnable.run - 自动异常捕获"""
        try:
            self.safe_run()
        except Exception as e:
            tb = traceback.format_exc()
            self.report_error(f"线程异常: {e}\n{tb}")
