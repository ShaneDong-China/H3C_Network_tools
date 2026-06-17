#!/usr/bin/env python3
"""
H3C 网络设备批量诊断采集分析工具

启动入口:
    python main.py

依赖:
    pip install PySide6 paramiko openpyxl
"""
import sys
import os
import json

# 确保项目根目录在 sys.path 中
_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


def check_dependencies():
    """检查必需依赖"""
    missing = []
    try:
        from PySide6 import QtWidgets
    except ImportError:
        missing.append("PySide6")
    try:
        import paramiko
    except ImportError:
        missing.append("paramiko")
    try:
        import openpyxl
    except ImportError:
        missing.append("openpyxl")

    if missing:
        print("❌ 缺少依赖包:")
        for pkg in missing:
            print(f"   - {pkg}")
        print(f"\n请运行: pip install {' '.join(missing)}")
        sys.exit(1)


def _read_app_version() -> str:
    """从 config/version.json 读取版本号"""
    ver_file = os.path.join(_PROJECT_ROOT, "config", "version.json")
    try:
        with open(ver_file, "r", encoding="utf-8") as f:
            return json.load(f).get("version", "1.0.0")
    except Exception:
        return "1.0.0"


def main():
    """程序入口"""
    # 清除 Launcher 创建的崩溃检测标记（如果有）
    # 尝试多个路径：开发模式用 __file__，编译 exe 用 sys.argv[0]
    _crash_search_paths = {
        os.path.join(_PROJECT_ROOT, ".crash_check"),
        os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), ".crash_check"),
    }
    for _marker_path in _crash_search_paths:
        if os.path.exists(_marker_path):
            try:
                os.remove(_marker_path)
            except OSError:
                pass

    check_dependencies()

    # 高 DPI 支持
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName("H3C 网络设备诊断采集工具")
    app.setOrganizationName("GenTools")
    app.setApplicationVersion(_read_app_version())

    # 设置全局字体
    app.setFont(QFont("Microsoft YaHei", 9))

    # 导入主窗口（延迟导入确保 path 已设置）
    from ui.main_window import MainWindow

    win = MainWindow()
    win.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
