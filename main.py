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


def main():
    """程序入口"""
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
    app.setApplicationVersion("1.0.0")

    # 设置全局字体
    app.setFont(QFont("Microsoft YaHei", 9))

    # 导入主窗口（延迟导入确保 path 已设置）
    from ui.main_window import MainWindow

    win = MainWindow()
    win.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
