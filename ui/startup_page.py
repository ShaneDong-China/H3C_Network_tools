"""
开局配置页面（预留空白页面）
- 当前仅开发"信息采集分析"页面
- 此 Tab 预留为后续开发
"""
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel,
                                QPushButton, QFrame)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


class StartupPage(QWidget):
    """开局配置 - 预留页面"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)

        # 分隔线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #ccc;")
        layout.addWidget(line)

        # 提示文本
        label = QLabel("开局配置")
        label.setFont(QFont("Microsoft YaHei", 18))
        label.setAlignment(Qt.AlignCenter)
        label.setStyleSheet("color: #666;")
        layout.addWidget(label)

        sublabel = QLabel("此功能正在开发中...")
        sublabel.setFont(QFont("Microsoft YaHei", 10))
        sublabel.setAlignment(Qt.AlignCenter)
        sublabel.setStyleSheet("color: #999;")
        layout.addWidget(sublabel)

        layout.addSpacing(20)

        info_label = QLabel(
            "后续将支持:\n"
            "• 串口开局配置\n"
            "• IRF 堆叠配置\n"
            "• MAD BFD 配置\n"
            "• SSH 基础配置\n"
            "• 配置脚本生成与推送")
        info_label.setFont(QFont("Microsoft YaHei", 9))
        info_label.setAlignment(Qt.AlignCenter)
        info_label.setStyleSheet("color: #aaa; line-height: 1.5;")
        layout.addWidget(info_label)

        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        line2.setStyleSheet("color: #ccc;")
        layout.addWidget(line2)
