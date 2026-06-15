"""
设备详情对话框
- 以列表形式展示设备所有字段
- 底部显示诊断文件路径
"""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                                QFormLayout, QLabel, QPushButton,
                                QDialogButtonBox)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


class DeviceDetailDialog(QDialog):
    """设备详情弹窗"""

    def __init__(self, device: dict, parent=None):
        super().__init__(parent)
        self.device = device
        self.setWindowTitle(f"设备详情 - {device.get('ip', '')}")
        self.setMinimumWidth(450)
        self.setModal(True)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)

        # 字段显示名称映射
        from ui.device_table_model import FIELD_DISPLAY

        # 字段显示顺序（与表格一致）
        field_order = [
            "ip", "hostname", "type", "model", "version",
            "cpu", "memory", "serial",
            "port", "username",
            "status", "collect_status",
        ]

        # 表单布局
        form = QFormLayout()
        form.setSpacing(8)
        form.setContentsMargins(10, 10, 10, 6)
        form.setLabelAlignment(Qt.AlignRight)

        for field in field_order:
            name = FIELD_DISPLAY.get(field, field)
            value = self.device.get(field, "")
            if value == "" or value is None:
                value = "N/A"

            label = QLabel(str(value))
            label.setFont(QFont("Consolas", 10))
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            label.setStyleSheet("color: #333;")

            # 状态字段带颜色
            if field == "status":
                label.setStyleSheet(self._color_style(value, {
                    "在线": "#00AA00", "离线": "#CC0000",
                }))
            elif field == "collect_status":
                label.setStyleSheet(self._color_style(value, {
                    "未采集": "#888888", "采集中": "#0078D4",
                    "已完成": "#00AA00", "失败": "#CC0000",
                }))

            form.addRow(f"{name}:", label)

        layout.addLayout(form)

        # 分割线
        sep = QLabel()
        sep.setFrameShape(QLabel.HLine)
        sep.setStyleSheet("color: #ddd; max-height: 1px;")
        layout.addWidget(sep)

        # 诊断文件路径
        diag_file = self.device.get("diag_file", "")
        file_layout = QHBoxLayout()
        file_layout.addWidget(QLabel("诊断文件:"))
        file_path = QLabel(diag_file if diag_file else "无")
        file_path.setFont(QFont("Consolas", 9))
        file_path.setWordWrap(True)
        file_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        file_path.setStyleSheet(
            "color: #0078D4;" if diag_file else "color: #999;")
        file_layout.addWidget(file_path, 1)
        layout.addLayout(file_layout)

        layout.addStretch()

        # 关闭按钮
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok)
        btn_box.accepted.connect(self.accept)
        layout.addWidget(btn_box)

    def _color_style(self, value, color_map):
        color = color_map.get(str(value), "#333")
        return f"color: {color}; font-weight: bold;"
