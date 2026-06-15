"""
诊断分析工作线程
- 读取诊断文件 → 执行结构化解析 → 返回结果
- 支持单台和批量分析
"""
import json
from pathlib import Path
from workers.base_worker import BaseWorker
from core.analyzer import parse_diag_text


class AnalyzeWorker(BaseWorker):
    """单台设备诊断分析"""

    def __init__(self, device_ip: str, diag_file_path: str,
                 result_dir: str = ""):
        """
        Args:
            device_ip: 设备 IP（用于标识）
            diag_file_path: 诊断文件路径
            result_dir: 不再使用，保留兼容
        """
        super().__init__()
        self.device_ip = device_ip
        self.diag_file_path = diag_file_path

    def safe_run(self):
        self.report_device_progress(
            self.device_ip, f"[系统] 开始分析: {Path(self.diag_file_path).name}")

        diag_path = Path(self.diag_file_path)
        if not diag_path.exists():
            error_msg = f"诊断文件不存在: {self.diag_file_path}"
            self.report_device_progress(self.device_ip, f"❌ {error_msg}")
            self.report_device_result(self.device_ip, {
                "device_ip": self.device_ip,
                "success": False,
                "error": error_msg,
                "summary": "文件不存在",
                "file_path": self.diag_file_path,
            })
            self.report_finished(None)
            return

        try:
            diag_text = diag_path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            self.report_device_progress(self.device_ip, f"❌ 读取文件失败: {e}")
            self.report_device_result(self.device_ip, {
                "device_ip": self.device_ip,
                "success": False,
                "error": str(e),
                "summary": "读取失败",
                "file_path": self.diag_file_path,
            })
            self.report_finished(None)
            return

        # 执行结构化解析
        self.report_device_progress(self.device_ip, "[系统] 执行分析...")
        try:
            result = parse_diag_text(diag_text, self.device_ip)
        except Exception as e:
            self.report_device_progress(self.device_ip, f"❌ 分析失败: {e}")
            self.report_device_result(self.device_ip, {
                "device_ip": self.device_ip,
                "success": False,
                "error": str(e),
                "summary": "分析异常",
                "file_path": self.diag_file_path,
            })
            self.report_finished(None)
            return

        # 补充元信息
        result["device_ip"] = self.device_ip
        result["file_path"] = self.diag_file_path
        result["success"] = True

        status_icon = {"normal": "✅", "warning": "⚠️", "critical": "❌"} \
            .get(result.get("overall_status", ""), "❓")
        self.report_device_progress(
            self.device_ip,
            f"[系统] {status_icon} 分析完成: {result.get('summary', '')}")

        self.report_device_result(self.device_ip, result)
        self.report_finished(result)


class BatchAnalyzeWorker(BaseWorker):
    """批量诊断分析（保留兼容）"""

    def __init__(self, devices_with_files: list, result_dir: str = ""):
        """
        Args:
            devices_with_files: [(ip, diag_file_path), ...]
            result_dir: 不再使用
        """
        super().__init__()
        self.devices = devices_with_files

    def safe_run(self):
        total = len(self.devices)
        if total == 0:
            self.report_progress("[系统] 没有需要分析的设备")
            self.report_finished(None)
            return

        self.report_progress(f"[系统] 开始批量分析 {total} 台设备...")

        for idx, (ip, diag_file) in enumerate(self.devices, start=1):
            self.report_device_progress(ip, f"[{idx}/{total}] 分析中...")
            worker = AnalyzeWorker(ip, diag_file)
            worker.safe_run()

        self.report_progress(f"[系统] ✅ 批量分析完成（{total} 台）")
        self.report_finished(None)
