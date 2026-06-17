"""
手动添加设备对话框
- 输入 IP、端口、用户名、密码
- 输入验证
"""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout,
                                QLineEdit, QSpinBox, QDialogButtonBox,
                                QLabel, QMessageBox)
from PySide6.QtCore import Qt

from core.excel_loader import ManualDeviceInput
from utils.i18n import tr


class AddDeviceDialog(QDialog):
    """手动添加设备"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("add_device_title"))
        self.setMinimumWidth(380)
        self.setModal(True)

        self._device_data = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        form = QFormLayout()
        form.setSpacing(10)

        # IP 地址
        self.ip_edit = QLineEdit()
        self.ip_edit.setPlaceholderText(tr("add_ip_ph"))
        form.addRow(tr("add_ip"), self.ip_edit)

        # 端口
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(22)
        form.addRow(tr("add_port"), self.port_spin)

        # 用户名
        self.user_edit = QLineEdit("admin")
        form.addRow(tr("add_username"), self.user_edit)

        # 密码
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.Password)
        self.pass_edit.setPlaceholderText(tr("add_password_ph"))
        form.addRow(tr("add_password"), self.pass_edit)

        layout.addLayout(form)

        layout.addStretch()

        # 按钮
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self):
        """确认前验证"""
        ip = self.ip_edit.text().strip()
        port = self.port_spin.value()
        username = self.user_edit.text().strip()
        password = self.pass_edit.text()

        error = ManualDeviceInput.validate(ip, port, username, password)
        if error:
            QMessageBox.warning(self, tr("add_invalid"), error)
            return

        self._device_data = {
            "ip": ip,
            "port": port,
            "username": username,
            "password": password,
            "hostname": "",
            "model": "",
            "version": "",
            "cpu": "",
            "memory": "",
            "serial": "",
            "status": "未检测",
            "collect_status": "未采集",
            "diag_file": "",
        }
        self.accept()

    def get_device_data(self) -> dict:
        return self._device_data
