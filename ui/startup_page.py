"""
开局配置页面（预留空白页面）
- 当前仅开发"信息采集分析"页面
- 此 Tab 预留为后续开发
"""
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QFrame)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from utils.i18n import tr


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
        self._title_label = QLabel(tr("startup_title"))
        self._title_label.setFont(QFont("Microsoft YaHei", 18))
        self._title_label.setAlignment(Qt.AlignCenter)
        self._title_label.setStyleSheet("color: #666;")
        layout.addWidget(self._title_label)

        self._hint_label = QLabel(tr("startup_hint"))
        self._hint_label.setFont(QFont("Microsoft YaHei", 10))
        self._hint_label.setAlignment(Qt.AlignCenter)
        self._hint_label.setStyleSheet("color: #999;")
        layout.addWidget(self._hint_label)

        layout.addSpacing(20)

        self._info_label = QLabel(tr("startup_features"))
        self._info_label.setFont(QFont("Microsoft YaHei", 9))
        self._info_label.setAlignment(Qt.AlignCenter)
        self._info_label.setStyleSheet("color: #aaa; line-height: 1.5;")
        layout.addWidget(self._info_label)

        line2 = QFrame()
        line2.setFrameShape(QFrame.HLine)
        line2.setStyleSheet("color: #ccc;")
        layout.addWidget(line2)

