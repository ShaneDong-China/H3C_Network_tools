"""
列设置对话框
- 勾选/取消勾选显示的列
- 实时预览效果
"""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                                QCheckBox, QDialogButtonBox, QPushButton,
                                QLabel, QScrollArea, QWidget)
from PySide6.QtCore import Qt

from ui.device_table_model import ALL_COLUMNS
from utils.i18n import tr


class ColumnSettingsDialog(QDialog):
    """列设置弹窗"""

    def __init__(self, visible_fields: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("column_title"))
        self.setMinimumWidth(380)
        self.setModal(True)

        self._visible_fields = visible_fields.copy()
        self._checkboxes = {}

        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # 说明
        layout.addWidget(QLabel(tr("column_hint")))

        # 滚动区域
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)

        container = QWidget()
        grid_layout = QVBoxLayout(container)
        grid_layout.setSpacing(4)

        # 按定义顺序显示
        for field_key, display_name, default_visible, width in ALL_COLUMNS:
            # 复选框列不在设置中显示（始终显示）
            if field_key == "checked":
                continue

            cb = QCheckBox(tr(f"col_{field_key}"))
            if field_key in self._visible_fields:
                cb.setChecked(True)

            # 这些列必须显示，不允许取消
            if field_key in ("ip", "action"):
                cb.setEnabled(False)
                tips = {"ip": tr("column_ip_required"), "action": tr("column_action_required")}
                cb.setToolTip(tips[field_key])

            self._checkboxes[field_key] = cb
            grid_layout.addWidget(cb)

        grid_layout.addStretch()
        scroll.setWidget(container)
        layout.addWidget(scroll)

        # 按钮
        btn_layout = QHBoxLayout()
        btn_select_all = QPushButton(tr("column_select_all"))
        btn_select_all.clicked.connect(self._select_all)
        btn_deselect_all = QPushButton(tr("column_deselect_all"))
        btn_deselect_all.clicked.connect(self._deselect_all)
        btn_reset = QPushButton(tr("column_reset"))
        btn_reset.clicked.connect(self._reset_default)
        btn_layout.addWidget(btn_select_all)
        btn_layout.addWidget(btn_deselect_all)
        btn_layout.addWidget(btn_reset)
        btn_layout.addStretch()

        button_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        btn_layout.addWidget(button_box)

        layout.addLayout(btn_layout)

    def _select_all(self):
        for key, cb in self._checkboxes.items():
            if key not in ("ip", "action"):
                cb.setChecked(True)

    def _deselect_all(self):
        for key, cb in self._checkboxes.items():
            if key not in ("ip", "action"):
                cb.setChecked(False)

    def _reset_default(self):
        from ui.device_table_model import FIELD_DEFAULT_VISIBLE
        for key, cb in self._checkboxes.items():
            cb.setChecked(FIELD_DEFAULT_VISIBLE.get(key, True))

    def get_visible_fields(self) -> list:
        """获取最终选中的字段列表"""
        result = []
        for field_key, cb in self._checkboxes.items():
            if cb.isChecked():
                result.append(field_key)
        return result
