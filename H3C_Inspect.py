"""
H3C 网络设备自动化工具
- 开局配置（Console）
- 设备信息采集和分析（Console/SSH）
"""
import sys, re, time, threading, json, os, io
from datetime import datetime
from collections import OrderedDict

# ── 依赖检查 ──
_missing = []
try:
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout,
        QHBoxLayout, QFormLayout, QGroupBox, QComboBox, QLineEdit,
        QPushButton, QLabel, QCheckBox, QRadioButton, QButtonGroup,
        QSpinBox, QPlainTextEdit, QMessageBox, QTextEdit,
        QTabWidget as QTabWidget2, QTableWidget, QTableWidgetItem,
        QHeaderView, QFileDialog, QSplitter, QFrame, QGridLayout,
        QListWidget, QListWidgetItem, QAbstractItemView, QDialog,
        QDialogButtonBox
    )
    from PySide6.QtCore import Qt, QThread, Signal, QTimer, QObject
    from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat, QColor
except ImportError:
    _missing.append("PySide6")
try:
    import serial
    import serial.tools.list_ports
except ImportError:
    _missing.append("pyserial")
try:
    import paramiko
except ImportError:
    _missing.append("paramiko")

if _missing:
    print(f"缺少依赖: {', '.join(_missing)}")
    print(f"请运行: pip install {' '.join(_missing)}")
    sys.exit(1)


# ════════════════════════════════════════════════════════════════
#  常量
# ════════════════════════════════════════════════════════════════

BAUDRATES = [9600, 19200, 38400, 57600, 115200]
SSH_KEY_SIZES = [1024, 2048, 3072, 4096]
MAD_MODES = ["BFD", "LACP"]

# H3C 常用采集命令
COLLECT_COMMANDS = OrderedDict([
    ("设备版本",      "display version"),
    ("硬件信息",      "display device"),
    ("接口概览",      "display interface brief"),
    ("VLAN 信息",     "display vlan brief"),
    ("IRF 堆叠信息",  "display irf"),
    ("STP 信息",      "display stp brief"),
    ("MAC 地址表",    "display mac-address"),
    ("路由表",        "display ip routing-table"),
    ("当前配置",      "display current-configuration"),
])


# ════════════════════════════════════════════════════════════════
#  工具函数
# ════════════════════════════════════════════════════════════════

def detect_serial_ports():
    """枚举所有可用 COM 口"""
    return [p.device for p in serial.tools.list_ports.comports()]


def auto_detect_h3c_port():
    """自动检测哪个 COM 口连的是 H3C 设备"""
    for p in serial.tools.list_ports.comports():
        try:
            ser = serial.Serial(p.device, 9600, timeout=2)
            time.sleep(1)
            ser.write(b'\r\n')
            resp = ser.read(200)
            ser.close()
            text = resp.decode('utf-8', errors='ignore')
            if '<' in text or '[' in text:
                return p.device
        except Exception:
            continue
    return None


def extract_prompt(text):
    """从输出中提取最后的提示符"""
    lines = text.strip().split('\n')
    for line in reversed(lines):
        line = line.strip()
        if line.startswith('<') or line.startswith('['):
            return line
    return None


# ════════════════════════════════════════════════════════════════
#  H3C 配置生成器
# ════════════════════════════════════════════════════════════════

class ConfigGenerator:
    """生成 H3C Comware CLI 配置命令"""

    @staticmethod
    def stack_switch(phase, member_id, priority, irf_ports, port_index, need_renumber):
        cmds = []
        cmds.append("system-view")
        if member_id == 1:
            if phase == 0:
                if priority != 1:
                    cmds.append(f"irf member {member_id} priority {priority}")
                for port in irf_ports:
                    cmds.append(f"interface {port}")
                    cmds.append("description IRF-PORT")
                    cmds.append("shutdown")
                    cmds.append("quit")
                cmds.append(f"irf-port {member_id}/{port_index}")
                for port in irf_ports:
                    cmds.append(f"port group interface {port}")
                cmds.append("quit")
                for port in irf_ports:
                    cmds.append(f"interface {port}")
                    cmds.append("undo shutdown")
                    cmds.append("quit")
                cmds.append("save force")
                cmds.append("irf-port-configuration active")
        else:
            if phase == 0 and need_renumber:
                cmds.append(f"irf member 1 renumber {member_id}")
                cmds.append("save force")
                cmds.append("reboot")
            elif phase == 1 or (phase == 0 and not need_renumber):
                for port in irf_ports:
                    cmds.append(f"interface {port}")
                    cmds.append("description IRF-PORT")
                    cmds.append("shutdown")
                    cmds.append("quit")
                cmds.append(f"irf-port {member_id}/{port_index}")
                for port in irf_ports:
                    cmds.append(f"port group interface {port}")
                cmds.append("quit")
                for port in irf_ports:
                    cmds.append(f"interface {port}")
                    cmds.append("undo shutdown")
                    cmds.append("quit")
                cmds.append("save force")
                cmds.append("irf-port-configuration active")
        return [_f for _f in cmds if _f]

    @staticmethod
    def stack_msr(phase, member_id, priority, irf_ports, port_index, need_renumber):
        return ConfigGenerator.stack_switch(phase, member_id, priority, irf_ports, port_index, need_renumber)

    @staticmethod
    def hostname(name):
        return ["system-view", f"sysname {name}"]

    @staticmethod
    def ssh(key_size=2048, username="admin", password="admin123"):
        cmds = []
        cmds.append("system-view")
        cmds.append(f"public-key local create rsa")
        cmds.append(f"y")   # confirm key creation
        cmds.append("ssh server enable")
        cmds.append(f"local-user {username} class manage")
        cmds.append(f"password simple {password}")
        cmds.append("service-type ssh")
        cmds.append("authorization-attribute user-role network-admin")
        cmds.append("quit")
        cmds.append("line vty 0 63")
        cmds.append("authentication-mode scheme")
        cmds.append("user-role network-admin")
        cmds.append("protocol inbound ssh")
        cmds.append("quit")
        return cmds

    @staticmethod
    def mad_bfd(vlan=10, ip="192.168.0.1", member_id=1, mask=24):
        cmds = []
        cmds.append("system-view")
        cmds.append("irf mad bfd enable")
        cmds.append(f"mad ip address {ip} {mask} member {member_id}")
        cmds.append(f"interface Vlan-interface{vlan}")
        cmds.append("mad bfd enable")
        cmds.append("quit")
        return cmds

    @staticmethod
    def mad_lacp(vlan=10, ip="192.168.0.1", member_id=1, mask=24):
        cmds = []
        cmds.append("system-view")
        cmds.append("irf mad enable")
        cmds.append(f"interface Vlan-interface{vlan}")
        cmds.append(f"ip address {ip} {mask}")
        cmds.append("mad ip address member-id")
        cmds.append("quit")
        return cmds






# ════════════════════════════════════════════════════════════════
#  控制台会话 (pyserial)
# ════════════════════════════════════════════════════════════════

class ConsoleSession(QObject):
    output_received = Signal(str)
    status_changed = Signal(str, bool)  # message, is_error
    connected = Signal()
    disconnected = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ser = None
        self.port = None
        self.baudrate = 9600
        self._read_thread = None
        self._running = False

    def open(self, port, baudrate=9600):
        self.port = port
        self.baudrate = baudrate
        try:
            self.ser = serial.Serial(
                port=port, baudrate=baudrate, bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
                timeout=0.5, xonxoff=False, rtscts=False
            )
            time.sleep(0.5)
            self.ser.reset_input_buffer()
            self.ser.reset_output_buffer()
            self._running = True
            self._read_thread = threading.Thread(target=self._read_loop, daemon=True)
            self._read_thread.start()
            self.connected.emit()
            self.status_changed.emit(f"已连接 {port} @ {baudrate}", False)
        except Exception as e:
            self.status_changed.emit(f"连接失败: {e}", True)
            raise

    def close(self):
        self._running = False
        if self._read_thread and self._read_thread.is_alive():
            self._read_thread.join(timeout=2)
        if self.ser and self.ser.is_open:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.disconnected.emit()
        self.status_changed.emit("已断开", False)

    @property
    def is_open(self):
        return self.ser is not None and self.ser.is_open

    def _read_loop(self):
        while self._running and self.ser and self.ser.is_open:
            try:
                if self.ser.in_waiting > 0:
                    data = self.ser.read(self.ser.in_waiting)
                    text = data.decode('utf-8', errors='replace')
                    if text.strip():
                        self.output_received.emit(text)
                else:
                    time.sleep(0.05)
            except Exception:
                if self._running:
                    self.status_changed.emit("读取错误，连接可能已断开", True)
                break

    def send_raw(self, text):
        if self.ser and self.ser.is_open:
            self.ser.write(text.encode('utf-8'))

    def send_command(self, cmd):
        self.send_raw(cmd + '\r')

    def read_all(self, timeout=3):
        """同步读取所有可用数据"""
        data = b''
        start = time.time()
        while time.time() - start < timeout:
            if self.ser and self.ser.in_waiting:
                chunk = self.ser.read(self.ser.in_waiting)
                data += chunk
                start = time.time()
            else:
                time.sleep(0.05)
        return data.decode('utf-8', errors='replace')

    def execute_batch(self, commands, delay=0.5):
        """批量发送命令，返回输出"""
        outputs = []
        for cmd in commands:
            if not self.ser or not self.ser.is_open:
                raise ConnectionError("串口未连接")
            self.send_command(cmd)
            time.sleep(delay)
            resp = self.read_all(timeout=1)
            outputs.append((cmd, resp))
            self.output_received.emit(f">>> {cmd}\n{resp}\n")
        return outputs


# ════════════════════════════════════════════════════════════════
#  SSH 会话 (paramiko)
# ════════════════════════════════════════════════════════════════

class SshSession(QObject):
    output_received = Signal(str)
    status_changed = Signal(str, bool)
    connected = Signal()
    disconnected = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.client = None
        self.shell = None
        self.host = None
        self._running = False

    def open(self, host, port=22, username="admin", password="admin", timeout=10):
        self.host = host
        try:
            self.client = paramiko.SSHClient()
            self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            self.client.connect(host, port=port, username=username,
                                password=password, timeout=timeout,
                                look_for_keys=False, allow_agent=False)
            self.shell = self.client.invoke_shell(term='vt100', width=120, height=40)
            self.shell.settimeout(0.5)
            self._running = True
            threading.Thread(target=self._read_loop, daemon=True).start()
            self.connected.emit()
            self.status_changed.emit(f"SSH 已连接 {host}:{port}", False)
        except Exception as e:
            self.status_changed.emit(f"SSH 连接失败: {e}", True)
            raise

    def close(self):
        self._running = False
        try:
            if self.shell:
                self.shell.close()
            if self.client:
                self.client.close()
        except Exception:
            pass
        self.shell = None
        self.client = None
        self.disconnected.emit()
        self.status_changed.emit("SSH 已断开", False)

    @property
    def is_open(self):
        return self.shell is not None and self.shell.active

    def _read_loop(self):
        while self._running and self.shell and self.shell.active:
            try:
                if self.shell.recv_ready():
                    data = self.shell.recv(4096)
                    text = data.decode('utf-8', errors='replace')
                    if text.strip():
                        self.output_received.emit(text)
                else:
                    time.sleep(0.05)
            except Exception:
                if self._running:
                    self.status_changed.emit("SSH 读取错误，连接可能已断开", True)
                break

    def send_raw(self, text):
        if self.shell and self.shell.active:
            self.shell.send(text)

    def send_command(self, cmd):
        self.send_raw(cmd + '\n')

    def read_all(self, timeout=3):
        data = b''
        start = time.time()
        while time.time() - start < timeout:
            if self.shell and self.shell.recv_ready():
                chunk = self.shell.recv(4096)
                data += chunk
                start = time.time()
            else:
                time.sleep(0.05)
        return data.decode('utf-8', errors='replace')


# ════════════════════════════════════════════════════════════════
#  H3C 命令输出解析器
# ════════════════════════════════════════════════════════════════

class H3CParser:
    """解析 H3C display 命令输出为结构化数据"""

    @staticmethod
    def parse_version(text):
        m = re.search(r'H3C\s+(\S+)', text)
        model = m.group(1) if m else "N/A"
        m = re.search(r'Comware\s+Software.*Version\s+([\d.]+)', text, re.I)
        version = m.group(1) if m else "N/A"
        m = re.search(r'Bootrom\s+Version[:\s]+(\S+)', text, re.I)
        bootrom = m.group(1) if m else "N/A"
        m = re.search(r'Uptime is\s+(.+)', text, re.I)
        uptime = m.group(1) if m else "N/A"
        return {"型号": model, "系统版本": version, "BootROM": bootrom, "运行时间": uptime}

    @staticmethod
    def parse_device(text):
        devices = []
        for line in text.split('\n'):
            parts = line.strip().split()
            if len(parts) >= 4 and re.match(r'^\d+$', parts[0]):
                devices.append({
                    "槽位": parts[0], "型号": parts[1], "状态": parts[2],
                    "子型号": parts[3] if len(parts) > 3 else ""
                })
        return devices

    @staticmethod
    def parse_interface_brief(text):
        ifaces = []
        header_idx = -1
        lines = text.split('\n')
        for i, line in enumerate(lines):
            if re.search(r'Interface\s+', line) and re.search(r'Link\s+', line):
                header_idx = i
                break
        if header_idx >= 0:
            for line in lines[header_idx+1:]:
                line = line.strip()
                if not line or line.startswith('---'):
                    continue
                parts = line.split()
                if len(parts) >= 5:
                    ifaces.append({
                        "接口": parts[0], "链路状态": parts[1],
                        "协议状态": parts[2], "速率": parts[3], "类型": parts[4]
                    })
        return ifaces

    @staticmethod
    def parse_irf(text):
        members = []
        for line in text.split('\n'):
            m = re.search(r'MemberID:\s*(\d+)', line)
            if m:
                members.append({"MemberID": m.group(1)})
                continue
            m = re.search(r'Shelf:\s*(\d+)', line)
            if m:
                members.append({"MemberID": m.group(1)})
        if not members:
            m = re.search(r'Member\s*(\d+)', text)
            if m:
                members.append({"MemberID": m.group(1)})
        return members if members else [{"MemberID": "N/A"}]


# ════════════════════════════════════════════════════════════════
#  QPlainTextEdit 日志控件 (语法高亮)
# ════════════════════════════════════════════════════════════════

class LogHighlighter(QSyntaxHighlighter):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rules = []
        fmt_cmd = QTextCharFormat()
        fmt_cmd.setForeground(QColor("#00AA00"))
        self._rules.append((re.compile(r'^>>>.*'), fmt_cmd))
        fmt_err = QTextCharFormat()
        fmt_err.setForeground(QColor("#DD0000"))
        self._rules.append((re.compile(r'Error|error|失败|失败|错误', re.I), fmt_err))
        fmt_info = QTextCharFormat()
        fmt_info.setForeground(QColor("#888888"))
        self._rules.append((re.compile(r'^\[.*?\]'), fmt_info))

    def highlightBlock(self, text):
        for pattern, fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)


# ════════════════════════════════════════════════════════════════
#  终端日志控件
# ════════════════════════════════════════════════════════════════

class TerminalLog(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(QFont("Consolas", 10))
        self.setMaximumBlockCount(10000)
        self._hl = LogHighlighter(self.document())

    def append_text(self, text):
        self.moveCursor(self.textCursor().End)
        self.insertPlainText(text)
        sb = self.verticalScrollBar()
        sb.setValue(sb.maximum())

    def clear(self):
        super().clear()


# ════════════════════════════════════════════════════════════════
#  工作线程 (避免阻塞 GUI)
# ════════════════════════════════════════════════════════════════

class WorkThread(QObject):
    finished = Signal()
    progress = Signal(str)
    error = Signal(str)
    result = Signal(object)

    def __init__(self, session, commands, phase="config"):
        super().__init__()
        self.session = session
        self.commands = commands
        self.phase = phase

    def run(self):
        try:
            if self.phase == "config":
                for cmd in self.commands:
                    if not cmd.strip():
                        continue
                    self.session.send_command(cmd)
                    self.progress.emit(f">>> {cmd}\n")
                    time.sleep(0.3)
                    resp = self.session.read_all(timeout=1)
                    if resp.strip():
                        self.progress.emit(resp + "\n")
                    time.sleep(0.15)
                    self.progress.emit(f"[{datetime.now().strftime('%H:%M:%S')}] 命令完成: {cmd.split()[0]}...\n")
                self.progress.emit("\n✅ 全部命令执行完成!\n")
            elif self.phase == "collect":
                results = {}
                for name, cmd in self.commands:
                    self.progress.emit(f">>> {cmd}\n")
                    self.session.send_command(cmd)
                    time.sleep(1)
                    resp = self.session.read_all(timeout=5)
                    results[name] = resp
                    self.progress.emit(f"[完成] {name}  (共 {len(resp)} 字符)\n")
                    time.sleep(0.3)
                self.result.emit(results)
            self.finished.emit()
        except Exception as e:
            self.error.emit(str(e))
            self.finished.emit()


# ════════════════════════════════════════════════════════════════
#  状态指示灯
# ════════════════════════════════════════════════════════════════

class StatusLED(QLabel):
    def __init__(self, text="● 已断开", color="#888", parent=None):
        super().__init__(text, parent)
        self.setStyleSheet(f"color: {color}; font-weight: bold;")
        self._color = color

    def set_status(self, text, color):
        self.setText(text)
        if self._color != color:
            self._color = color
            self.setStyleSheet(f"color: {color}; font-weight: bold;")


# ════════════════════════════════════════════════════════════════
#  Tab 1: 开局配置
# ════════════════════════════════════════════════════════════════

class SetupTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.session = ConsoleSession()
        self.session.status_changed.connect(self._on_session_status)
        self.session.output_received.connect(self._on_session_output)
        self._stack_phase = 0
        self._stack_log_buffer = ""
        self._mad_log_buffer = ""
        self._hostname_log_buffer = ""
        self._ssh_log_buffer = ""
        self._device_type = "switch"
        self._device_info = {k: "N/A" for k in
            ["设备名称", "设备状态", "设备型号", "设备版本", "设备SN", "风扇状态"]}
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # ── Row 1: 连接设置 ──
        conn_group = QGroupBox("连接设置")
        conn_row = QHBoxLayout(conn_group)
        conn_row.addWidget(QLabel("COM 口:"))
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(110)
        conn_row.addWidget(self.port_combo)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self._refresh_ports)
        conn_row.addWidget(self.btn_refresh)
        self.btn_autodetect = QPushButton("自动检测")
        self.btn_autodetect.clicked.connect(self._auto_detect)
        conn_row.addWidget(self.btn_autodetect)
        conn_row.addWidget(QLabel("波特率:"))
        self.baud_combo = QComboBox()
        self.baud_combo.addItems([str(b) for b in BAUDRATES])
        self.baud_combo.setCurrentText("9600")
        conn_row.addWidget(self.baud_combo)
        self.btn_connect = QPushButton("连接")
        self.btn_connect.clicked.connect(self._do_connect)
        self.btn_connect.setStyleSheet("background-color: #0078D4; color: white;")
        conn_row.addWidget(self.btn_connect)
        self.btn_disconnect = QPushButton("断开")
        self.btn_disconnect.clicked.connect(self._do_disconnect)
        self.btn_disconnect.setEnabled(False)
        conn_row.addWidget(self.btn_disconnect)
        self.status_led = StatusLED()
        conn_row.addWidget(self.status_led)
        conn_row.addStretch()
        self.btn_refresh_info = QPushButton("刷新设备信息")
        self.btn_refresh_info.clicked.connect(self._refresh_device_info)
        conn_row.addWidget(self.btn_refresh_info)
        conn_group.setMaximumHeight(70)  # [高度] 连接设置
        layout.addWidget(conn_group)

        # ── Row 2: 设备信息 ──
        info_group = QGroupBox("设备信息")
        info_grid = QGridLayout(info_group)
        self._info_labels = {}
        info_cells = [
            ("设备名称", 0, 0), ("设备状态", 0, 2),
            ("设备型号", 1, 0), ("设备版本", 1, 2),
            ("风扇状态", 2, 0), ("设备SN",   2, 2),
        ]
        for label, r, c in info_cells:
            info_grid.addWidget(QLabel(label + ":"), r, c)
            val = QLabel("N/A")
            val.setStyleSheet("font-weight: bold; color: #0078D4;")
            self._info_labels[label] = val
            info_grid.addWidget(val, r, c + 1)
        info_group.setMaximumHeight(120)  # [高度] 设备信息
        layout.addWidget(info_group)

        # ── Row 3: 堆叠 + MAD 同行左右 ──
        self.stack_group = QGroupBox("堆叠配置")
        sv = QVBoxLayout(self.stack_group)
        # 状态行: 状态标签靠左，刷新+图标靠右
        top_line = QHBoxLayout()
        top_line.addWidget(QLabel("状态:"))
        self.stack_status_label = QLabel("N/A")
        self.stack_status_label.setStyleSheet("color: #888; font-weight: bold;")
        top_line.addWidget(self.stack_status_label)
        top_line.addStretch()
        self.btn_stack_status = QPushButton("刷新")
        self.btn_stack_status.clicked.connect(self._refresh_stack_status)
        top_line.addWidget(self.btn_stack_status)
        self.btn_stack_log = QPushButton("📋")
        self.btn_stack_log.setFlat(True)
        self.btn_stack_log.setFixedWidth(24)
        self.btn_stack_log.setToolTip("查看堆叠日志")
        self.btn_stack_log.clicked.connect(self._show_stack_log)
        top_line.addWidget(self.btn_stack_log)
        sv.addLayout(top_line)
        # 堆叠配置复选框
        self.chk_stack = QCheckBox("堆叠配置")
        self.chk_stack.toggled.connect(lambda: self._update_ui_state())
        sv.addWidget(self.chk_stack)
        sf = QFormLayout()
        self.spin_member_id = QSpinBox(); self.spin_member_id.setRange(1, 9); self.spin_member_id.setValue(1)
        self.spin_member_id.valueChanged.connect(self._on_member_id_changed)
        sf.addRow("成员ID:", self.spin_member_id)
        self.chk_renumber = QCheckBox("重置成员ID（从设备）")
        sf.addRow("", self.chk_renumber)
        self.spin_priority = QSpinBox(); self.spin_priority.setRange(1, 32); self.spin_priority.setValue(1)
        sf.addRow("成员优先级:", self.spin_priority)
        pi_row = QHBoxLayout()
        self.edit_port_index = QLineEdit("2")
        self.edit_port_index.setFixedWidth(30)
        pi_row.addWidget(QLabel("irf-port"))
        self.lbl_pi_member = QLabel("1")
        self.lbl_pi_member.setStyleSheet("font-weight: bold;")
        pi_row.addWidget(self.lbl_pi_member)
        pi_row.addWidget(QLabel("/"))
        pi_row.addWidget(self.edit_port_index)
        pi_row.addStretch()
        sf.addRow("IRF端口索引:", pi_row)
        irf_row = QHBoxLayout()
        self.edit_irf_ports = QLineEdit("")
        self.edit_irf_ports.setPlaceholderText("端口名，逗号分隔")
        irf_row.addWidget(self.edit_irf_ports, 1)
        self.btn_read_ports = QPushButton("读取端口列表")
        self.btn_read_ports.clicked.connect(self._read_irf_ports)
        irf_row.addWidget(self.btn_read_ports)
        sf.addRow("IRF端口:", irf_row)
        sv.addLayout(sf)
        self._stack_widgets = [self.chk_stack, self.spin_member_id, self.chk_renumber,
                                self.spin_priority, self.edit_port_index, self.edit_irf_ports]
        self._update_port_index_display()

        self.mad_group = QGroupBox("MAD 配置")
        mv = QVBoxLayout(self.mad_group)
        mad_top = QHBoxLayout()
        mad_top.addWidget(QLabel("状态:"))
        self.mad_status_label = QLabel("N/A")
        self.mad_status_label.setStyleSheet("color: #888; font-weight: bold;")
        mad_top.addWidget(self.mad_status_label)
        mad_top.addStretch()
        self.btn_mad_status = QPushButton("刷新")
        self.btn_mad_status.clicked.connect(self._refresh_mad_status)
        mad_top.addWidget(self.btn_mad_status)
        self.btn_mad_log = QPushButton("📋")
        self.btn_mad_log.setFlat(True); self.btn_mad_log.setFixedWidth(24)
        self.btn_mad_log.setToolTip("查看 MAD 日志")
        self.btn_mad_log.clicked.connect(self._show_mad_log)
        mad_top.addWidget(self.btn_mad_log)
        mv.addLayout(mad_top)
        self.chk_mad = QCheckBox("启用 MAD")
        self.mad_mode = QComboBox(); self.mad_mode.addItems(MAD_MODES)
        self.mad_vlan = QSpinBox(); self.mad_vlan.setRange(1, 4094); self.mad_vlan.setValue(10)
        self.mad_ip = QLineEdit("192.168.0.1")
        self.chk_mad.toggled.connect(lambda c: (
            self.mad_mode.setEnabled(c), self.mad_vlan.setEnabled(c),
            self.mad_ip.setEnabled(c)))
        self.mad_mode.setEnabled(False)
        self.mad_vlan.setEnabled(False)
        self.mad_ip.setEnabled(False)
        mv.addWidget(self.chk_mad)
        madf = QFormLayout()
        madf.addRow("方式:", self.mad_mode)
        madf.addRow("VLAN:", self.mad_vlan)
        madf.addRow("IP 地址:", self.mad_ip)
        mv.addLayout(madf)

        top_row = QHBoxLayout()
        top_row.addWidget(self.stack_group, 1)
        top_row.addWidget(self.mad_group, 1)
        layout.addLayout(top_row)

        # ── 基础网络配置 + SSH 配置 同行左右 ──
        bottom_row = QHBoxLayout()
        self.base_group = QGroupBox("基础网络配置")
        bv = QVBoxLayout(self.base_group)
        hn_top = QHBoxLayout()
        hn_top.addWidget(QLabel("状态:"))
        self.hostname_status_label = QLabel("N/A")
        self.hostname_status_label.setStyleSheet("color: #888; font-weight: bold;")
        hn_top.addWidget(self.hostname_status_label)
        hn_top.addStretch()
        self.btn_hostname_status = QPushButton("刷新")
        self.btn_hostname_status.clicked.connect(self._refresh_hostname_status)
        hn_top.addWidget(self.btn_hostname_status)
        self.btn_hostname_log = QPushButton("📋")
        self.btn_hostname_log.setFlat(True); self.btn_hostname_log.setFixedWidth(24)
        self.btn_hostname_log.setToolTip("查看设备名称日志")
        self.btn_hostname_log.clicked.connect(self._show_hostname_log)
        hn_top.addWidget(self.btn_hostname_log)
        bv.addLayout(hn_top)
        self.chk_hostname = QCheckBox("配置设备名称")
        self.edit_hostname = QLineEdit("SW-01")
        self.chk_hostname.toggled.connect(lambda c: self.edit_hostname.setEnabled(c))
        self.edit_hostname.setEnabled(False)
        bv.addWidget(self.chk_hostname)
        hnf = QFormLayout()
        hnf.addRow("设备名称:", self.edit_hostname)
        bv.addLayout(hnf)
        bottom_row.addWidget(self.base_group)
        self.ssh_group = QGroupBox("SSH 配置")
        ssg = QVBoxLayout(self.ssh_group)
        ssh_top = QHBoxLayout()
        ssh_top.addWidget(QLabel("状态:"))
        self.ssh_status_label = QLabel("N/A")
        self.ssh_status_label.setStyleSheet("color: #888; font-weight: bold;")
        ssh_top.addWidget(self.ssh_status_label)
        ssh_top.addStretch()
        self.btn_ssh_status = QPushButton("刷新")
        self.btn_ssh_status.clicked.connect(self._refresh_ssh_status)
        ssh_top.addWidget(self.btn_ssh_status)
        self.btn_ssh_log = QPushButton("📋")
        self.btn_ssh_log.setFlat(True); self.btn_ssh_log.setFixedWidth(24)
        self.btn_ssh_log.setToolTip("查看 SSH 日志")
        self.btn_ssh_log.clicked.connect(self._show_ssh_log)
        ssh_top.addWidget(self.btn_ssh_log)
        ssg.addLayout(ssh_top)
        self.chk_ssh = QCheckBox("启用 SSH")
        self.ssh_key_size = QComboBox()
        self.ssh_key_size.addItems([str(s) for s in SSH_KEY_SIZES])
        self.ssh_key_size.setCurrentText("2048")
        self.ssh_user = QLineEdit("admin")
        self.ssh_pass = QLineEdit("admin123"); self.ssh_pass.setEchoMode(QLineEdit.Password)
        self.chk_ssh.toggled.connect(lambda c: (
            self.ssh_key_size.setEnabled(c),
            self.ssh_user.setEnabled(c),
            self.ssh_pass.setEnabled(c)))
        self.ssh_key_size.setEnabled(False)
        self.ssh_user.setEnabled(False)
        self.ssh_pass.setEnabled(False)
        ssg.addWidget(self.chk_ssh)
        sshf = QFormLayout()
        sshf.addRow("密钥位数:", self.ssh_key_size)
        sshf.addRow("用户名:", self.ssh_user)
        sshf.addRow("密码:", self.ssh_pass)
        ssg.addLayout(sshf)
        bottom_row.addWidget(self.ssh_group)
        layout.addLayout(bottom_row)

        # ── 操作按钮 ──
        btn_layout = QHBoxLayout()
        self.btn_gen = QPushButton("生成配置脚本")
        self.btn_gen.clicked.connect(self._generate_config)
        btn_layout.addWidget(self.btn_gen)
        self.btn_push = QPushButton("推送到设备")
        self.btn_push.clicked.connect(self._push_config)
        self.btn_push.setStyleSheet("background-color: #0078D4; color: white; padding: 6px 20px;")
        btn_layout.addWidget(self.btn_push)
        self.btn_next_phase = QPushButton("下一阶段")
        self.btn_next_phase.clicked.connect(self._on_next_phase)
        self.btn_next_phase.setVisible(False)
        self.btn_next_phase.setStyleSheet("background-color: #FF8C00; color: white; padding: 6px 20px;")
        btn_layout.addWidget(self.btn_next_phase)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        # ── 日志 (小区域) ──
        self.log = TerminalLog()
        self.log.setPlaceholderText("操作日志将显示在这里...")
        self.log.setMaximumHeight(150)  # [高度] 操作日志
        layout.addWidget(self.log)

        self._refresh_ports()
        self._update_ui_state()

    # ── 连接管理 ──
    def _refresh_ports(self):
        self.port_combo.clear()
        for p in detect_serial_ports():
            self.port_combo.addItem(p)

    def _auto_detect(self):
        self.log.append_text("[信息] 正在自动检测 H3C 设备端口...\n")
        port = auto_detect_h3c_port()
        if port:
            idx = self.port_combo.findText(port)
            if idx >= 0:
                self.port_combo.setCurrentIndex(idx)
            self.log.append_text(f"[完成] 检测到 H3C 设备: {port}\n")
        else:
            self.log.append_text("[提示] 未自动检测到 H3C 设备，请手动选择 COM 口\n")

    def _do_connect(self):
        if self.session.is_open:
            return
        port = self.port_combo.currentText()
        if not port:
            QMessageBox.warning(self, "提示", "请选择 COM 口")
            return
        try:
            self.session.open(port, int(self.baud_combo.currentText()))
        except Exception as e:
            QMessageBox.critical(self, "错误", f"连接失败:\n{e}")

    def _do_disconnect(self):
        self.session.close()

    def _on_session_status(self, msg, is_error):
        is_conn = "已连接" in msg
        self.status_led.set_status(
            f"● 已连接" if is_conn else "● 已断开",
            "#00AA00" if is_conn else "#888888"
        )
        self.btn_connect.setEnabled(not is_conn)
        self.btn_disconnect.setEnabled(is_conn)
        if is_conn:
            self.log.append_text(f"[连接] {msg}\n")
            QTimer.singleShot(1500, self._refresh_device_info)
        else:
            self.log.append_text(f"[断开] {msg}\n")

    def _on_session_output(self, text):
        self.log.append_text(text)

    # ── 设备信息采集 ──
    def _refresh_device_info(self):
        if not self.session.is_open:
            self.btn_refresh_info.setText("未连接")
            self.btn_refresh_info.setEnabled(False)
            def _reset():
                self.btn_refresh_info.setText("刷新设备信息")
                self.btn_refresh_info.setEnabled(True)
            QTimer.singleShot(2000, _reset)
            return
        self.btn_refresh_info.setEnabled(False)
        self.btn_refresh_info.setText("采集中...")
        self.log.append_text("[信息] 正在采集设备信息...\n")
        cmds = [
            ("版本", "display version"),
            ("硬件", "display device"),
            ("SN",   "display device manuinfo"),
        ]
        self._info_worker = WorkThread(self.session, cmds, "collect")
        self._info_thread = QThread()
        self._info_worker.moveToThread(self._info_thread)
        self._info_thread.started.connect(self._info_worker.run)
        self._info_worker.finished.connect(self._info_thread.quit)
        self._info_worker.result.connect(self._on_info_result)
        self._info_worker.finished.connect(lambda: (
            self.btn_refresh_info.setText("刷新设备信息"),
            self.btn_refresh_info.setEnabled(True)))
        self._info_worker.progress.connect(self.log.append_text)
        self._info_thread.start()

    def _on_info_result(self, results):
        all_text = "\n".join(r for r in results.values() if r)
        self._parse_and_update_info(all_text)
        self.log.append_text("[完成] 设备信息已更新\n")

    def _parse_and_update_info(self, all_text):
        if "Uptime" in all_text:
            self._device_info["设备状态"] = "正常运行"
        elif "restart" in all_text.lower():
            self._device_info["设备状态"] = "重启中"
        else:
            self._device_info["设备状态"] = "正常运行"
        m = re.search(r'H3C\s+(\S[\w-]+)', all_text)
        if m: self._device_info["设备型号"] = m.group(1)
        m = re.search(r'Comware\s+Software.*?Version\s+([\d.]+)', all_text, re.I)
        if m: self._device_info["设备版本"] = m.group(1)
        m = re.search(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', all_text, re.I)
        if m: self._device_info["设备SN"] = m.group(1)
        m = re.search(r'(?:sysname|Sysname)[:\s]*(\S+)', all_text)
        if m: self._device_info["设备名称"] = m.group(1)
        m = re.search(r'FAN\s+(.*?)(?:\s|$)', all_text, re.I)
        if m: self._device_info["风扇状态"] = m.group(1).strip()
        for k, v in self._device_info.items():
            if k in self._info_labels:
                self._info_labels[k].setText(v)

    def _is_stack_configured(self):
        return self.chk_stack.isChecked()

    # ── 堆叠状态查询 ──
    def _refresh_stack_status(self):
        if not self.session.is_open:
            self.stack_status_label.setText("未连接")
            self.stack_status_label.setStyleSheet("color: #888;")
            return
        self.stack_status_label.setText("查询中...")
        self.stack_status_label.setStyleSheet("color: orange;")
        cmds = [("irf", "display irf")]
        self._st_worker = WorkThread(self.session, cmds, "collect")
        self._st_thread = QThread()
        self._st_worker.moveToThread(self._st_thread)
        self._st_thread.started.connect(self._st_worker.run)
        self._st_worker.finished.connect(self._st_thread.quit)
        self._st_worker.result.connect(self._on_stack_status_result)
        self._st_worker.progress.connect(self._on_stack_progress)
        self._st_thread.start()

    def _on_stack_progress(self, text):
        self._stack_log_buffer += text
        self.log.append_text(text)

    def _on_stack_status_result(self, results):
        text = results.get("irf", "")
        members = H3CParser.parse_irf(text)
        if members and members[0]["MemberID"] != "N/A":
            cnt = len(members)
            color = "#00AA00"
            self.stack_status_label.setText(f"堆叠{cnt}台 ●")
            self.stack_status_label.setStyleSheet(f"color: {color}; font-weight: bold;")
        else:
            self.stack_status_label.setText("未堆叠")
            self.stack_status_label.setStyleSheet("color: #888;")

    def _show_stack_log(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("堆叠日志")
        dlg.resize(500, 300)
        vbox = QVBoxLayout(dlg)
        te = QTextEdit()
        te.setReadOnly(True)
        te.setPlainText(self._stack_log_buffer if self._stack_log_buffer else "暂无堆叠日志")
        vbox.addWidget(te)
        btn = QDialogButtonBox(QDialogButtonBox.Close)
        btn.rejected.connect(dlg.close)
        vbox.addWidget(btn)
        dlg.exec()

    # ── 通用日志弹窗 ──
    def _show_module_log(self, title, buffer):
        dlg = QDialog(self)
        dlg.setWindowTitle(f"{title}日志")
        dlg.resize(500, 300)
        vbox = QVBoxLayout(dlg)
        te = QTextEdit()
        te.setReadOnly(True)
        te.setPlainText(buffer if buffer else f"暂无{title}日志")
        vbox.addWidget(te)
        btn = QDialogButtonBox(QDialogButtonBox.Close)
        btn.rejected.connect(dlg.close)
        vbox.addWidget(btn)
        dlg.exec()

    def _show_mad_log(self):
        self._show_module_log("MAD", self._mad_log_buffer)

    def _show_hostname_log(self):
        self._show_module_log("设备名称", self._hostname_log_buffer)

    def _show_ssh_log(self):
        self._show_module_log("SSH", self._ssh_log_buffer)

    # ── MAD 状态查询 ──
    def _refresh_mad_status(self):
        if not self.session.is_open:
            self.mad_status_label.setText("未连接")
            self.mad_status_label.setStyleSheet("color: #888;")
            return
        self.mad_status_label.setText("查询中...")
        self.mad_status_label.setStyleSheet("color: orange;")
        cmds = [("mad", "display current-configuration | include mad")]
        self._mad_worker = WorkThread(self.session, cmds, "collect")
        self._mad_thread = QThread()
        self._mad_worker.moveToThread(self._mad_thread)
        self._mad_thread.started.connect(self._mad_worker.run)
        self._mad_worker.finished.connect(self._mad_thread.quit)
        self._mad_worker.result.connect(self._on_mad_status_result)
        self._mad_worker.progress.connect(self._on_mad_progress)
        self._mad_thread.start()

    def _on_mad_progress(self, text):
        self._mad_log_buffer += text
        self.log.append_text(text)

    def _on_mad_status_result(self, results):
        text = results.get("mad", "")
        if "mad" in text.lower():
            self.mad_status_label.setText("已配置")
            self.mad_status_label.setStyleSheet("color: #00AA00; font-weight: bold;")
        else:
            self.mad_status_label.setText("未配置")
            self.mad_status_label.setStyleSheet("color: #888;")

    # ── 堆叠 UI 辅助 ──
    def _on_member_id_changed(self, mid):
        self._update_port_index_display()
        self._update_ui_state()

    def _update_port_index_display(self):
        mid = self.spin_member_id.value()
        self.lbl_pi_member.setText(str(mid))
        if mid == 1:
            self.edit_port_index.setText("2")
        else:
            self.edit_port_index.setText("1")
        self.chk_renumber.setVisible(self._is_stack_configured() and mid > 1)

    def _read_irf_ports(self):
        if not self.session.is_open:
            QMessageBox.warning(self, "提示", "请先连接设备")
            return
        self._read_ports_worker = WorkThread(self.session,
            [("iface", "display interface brief")], "collect")
        self._read_ports_thread = QThread()
        self._read_ports_worker.moveToThread(self._read_ports_thread)
        self._read_ports_thread.started.connect(self._read_ports_worker.run)
        self._read_ports_worker.finished.connect(self._read_ports_thread.quit)
        self._read_ports_worker.result.connect(self._on_read_ports_result)
        self._read_ports_worker.progress.connect(self.log.append_text)
        self._read_ports_thread.start()

    def _on_read_ports_result(self, results):
        text = results.get("iface", "")
        ifaces = H3CParser.parse_interface_brief(text)
        if not ifaces:
            QMessageBox.information(self, "提示", "未获取到接口列表")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("选择 IRF 端口")
        dlg.resize(400, 500)
        vbox = QVBoxLayout(dlg)
        checkboxes = {}
        for iface in ifaces:
            name = iface["接口"]
            cb = QCheckBox(f"{name}  ({iface['链路状态']}/{iface['协议状态']})")
            checkboxes[name] = cb
            vbox.addWidget(cb)
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(dlg.accept)
        btn_box.rejected.connect(dlg.reject)
        vbox.addWidget(btn_box)
        if dlg.exec() == QDialog.Accepted:
            selected = [name for name, cb in checkboxes.items() if cb.isChecked()]
            if selected:
                self.edit_irf_ports.setText(", ".join(selected))

    # ── 设备名称状态查询 ──
    def _refresh_hostname_status(self):
        if not self.session.is_open:
            self.hostname_status_label.setText("未连接")
            self.hostname_status_label.setStyleSheet("color: #888;")
            return
        self.hostname_status_label.setText("查询中...")
        self.hostname_status_label.setStyleSheet("color: orange;")
        cmds = [("sysname", "display current-configuration | include sysname")]
        self._hn_worker = WorkThread(self.session, cmds, "collect")
        self._hn_thread = QThread()
        self._hn_worker.moveToThread(self._hn_thread)
        self._hn_thread.started.connect(self._hn_worker.run)
        self._hn_worker.finished.connect(self._hn_thread.quit)
        self._hn_worker.result.connect(self._on_hostname_status_result)
        self._hn_worker.progress.connect(self._on_hostname_progress)
        self._hn_thread.start()

    def _on_hostname_progress(self, text):
        self._hostname_log_buffer += text
        self.log.append_text(text)

    def _on_hostname_status_result(self, results):
        text = results.get("sysname", "").strip()
        m = re.search(r'sysname\s+(\S+)', text, re.I)
        if m:
            self.hostname_status_label.setText(m.group(1))
            self.hostname_status_label.setStyleSheet("color: #00AA00; font-weight: bold;")
        else:
            self.hostname_status_label.setText("未设置")
            self.hostname_status_label.setStyleSheet("color: #888;")

    # ── SSH 状态查询 ──
    def _refresh_ssh_status(self):
        if not self.session.is_open:
            self.ssh_status_label.setText("未连接")
            self.ssh_status_label.setStyleSheet("color: #888;")
            return
        self.ssh_status_label.setText("查询中...")
        self.ssh_status_label.setStyleSheet("color: orange;")
        cmds = [("ssh", "display ssh server status")]
        self._ssh_worker = WorkThread(self.session, cmds, "collect")
        self._ssh_thread = QThread()
        self._ssh_worker.moveToThread(self._ssh_thread)
        self._ssh_thread.started.connect(self._ssh_worker.run)
        self._ssh_worker.finished.connect(self._ssh_thread.quit)
        self._ssh_worker.result.connect(self._on_ssh_status_result)
        self._ssh_worker.progress.connect(self._on_ssh_progress)
        self._ssh_thread.start()

    def _on_ssh_progress(self, text):
        self._ssh_log_buffer += text
        self.log.append_text(text)

    def _on_ssh_status_result(self, results):
        text = results.get("ssh", "")
        if "enable" in text.lower():
            self.ssh_status_label.setText("已启用")
            self.ssh_status_label.setStyleSheet("color: #00AA00; font-weight: bold;")
        else:
            self.ssh_status_label.setText("未启用")
            self.ssh_status_label.setStyleSheet("color: #888;")

    # ── 堆叠状态管理 ──
    def _get_phase_info(self):
        mid = self.spin_member_id.value()
        needs_renum = self.chk_renumber.isChecked() and mid > 1
        if mid == 1:
            return 2, ["堆叠配置", "后续配置"]
        elif needs_renum:
            return 3, ["重编号+重启", "堆叠端口", "后续配置"]
        else:
            return 2, ["堆叠端口", "后续配置"]

    def _update_ui_state(self):
        stacking = self._is_stack_configured()
        total, phase_labels = self._get_phase_info()
        sp = self._stack_phase
        member1 = self.spin_member_id.value() == 1

        self.chk_stack.setEnabled(sp == 0)
        for w in self._stack_widgets[1:]:
            w.setEnabled(stacking and sp == 0)
        self.chk_renumber.setVisible(stacking and not member1)

        phase2_enabled = not stacking or sp >= 1
        self.mad_group.setEnabled(phase2_enabled)
        self.base_group.setEnabled(phase2_enabled)
        self.ssh_group.setEnabled(phase2_enabled)

        if stacking and sp < total:
            self.btn_push.setText(f"推送: {phase_labels[sp]}")
            self.btn_next_phase.setText(f"下一阶段 ({phase_labels[sp]})")
            self.btn_next_phase.setVisible(True)
            self.btn_next_phase.setEnabled(sp > 0)
        else:
            self.btn_push.setText("推送到设备")
            self.btn_next_phase.setVisible(False)

    # ── 配置生成 ──
    def _generate_config(self):
        lines = []
        lines.append("# ============================================")
        lines.append(f"# H3C 开局配置脚本 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        lines.append("# ============================================")
        lines.append("")

        stacking = self._is_stack_configured()
        mid = self.spin_member_id.value()
        gen = ConfigGenerator.stack_msr if self._device_type == "msr" else ConfigGenerator.stack_switch
        irf_ports = [p.strip() for p in self.edit_irf_ports.text().split(',') if p.strip()]
        port_index = self.edit_port_index.text().strip()
        need_renum = self.chk_renumber.isChecked() and mid > 1

        if stacking:
            if mid == 1:
                lines.append("# ---- 堆叠配置 - 主设备 ----")
                lines.extend(gen(0, mid, self.spin_priority.value(), irf_ports, port_index, False))
                lines.append("")
            elif need_renum:
                lines.append("# ---- 堆叠配置 - 从设备 (重编号) ----")
                lines.extend(gen(0, mid, 1, irf_ports, port_index, True))
                lines.append("")
                lines.append("# ---- 堆叠配置 - 从设备 (IRF端口) ----")
                lines.extend(gen(1, mid, 1, irf_ports, port_index, True))
                lines.append("")
            else:
                lines.append("# ---- 堆叠配置 - 从设备 (IRF端口) ----")
                lines.extend(gen(0, mid, 1, irf_ports, port_index, False))
                lines.append("")

        lines.append("# ---- 基础配置 ----")
        if self.chk_hostname.isChecked():
            lines.extend(ConfigGenerator.hostname(self.edit_hostname.text()))
            lines.append("")

        if self.chk_ssh.isChecked():
            lines.append("# ---- SSH 配置 ----")
            lines.extend(ConfigGenerator.ssh(
                int(self.ssh_key_size.currentText()),
                self.ssh_user.text(), self.ssh_pass.text()
            ))
            lines.append("")

        if stacking and self.chk_mad.isChecked():
            lines.append("# ---- MAD 配置 ----")
            mode = self.mad_mode.currentText()
            if mode == "BFD":
                lines.extend(ConfigGenerator.mad_bfd(
                    self.mad_vlan.value(), self.mad_ip.text(),
                    self.spin_member_id.value()
                ))
            else:
                lines.extend(ConfigGenerator.mad_lacp(
                    self.mad_vlan.value(), self.mad_ip.text(),
                    self.spin_member_id.value()
                ))
            lines.append("")

        lines.append("return")
        self.log.clear()
        self.log.append_text('\n'.join(lines))

    def _build_rest_commands(self):
        cmds = []
        if self.chk_hostname.isChecked():
            cmds.extend(ConfigGenerator.hostname(self.edit_hostname.text()))
        if self.chk_ssh.isChecked():
            cmds.extend(ConfigGenerator.ssh(
                int(self.ssh_key_size.currentText()),
                self.ssh_user.text(), self.ssh_pass.text()))
        stacking = self._is_stack_configured()
        if stacking and self.chk_mad.isChecked():
            mode = self.mad_mode.currentText()
            if mode == "BFD":
                cmds.extend(ConfigGenerator.mad_bfd(
                    self.mad_vlan.value(), self.mad_ip.text(),
                    self.spin_member_id.value()))
            else:
                cmds.extend(ConfigGenerator.mad_lacp(
                    self.mad_vlan.value(), self.mad_ip.text(),
                    self.spin_member_id.value()))
        cmds.append("return")
        return cmds

    def _push_config(self):
        if not self.session.is_open:
            QMessageBox.warning(self, "提示", "请先连接设备")
            return

        commands = []
        stacking = self._is_stack_configured()
        mid = self.spin_member_id.value()

        if not stacking:
            commands = self._build_rest_commands()
        else:
            total, phase_labels = self._get_phase_info()
            sp = self._stack_phase
            irf_ports = [p.strip() for p in self.edit_irf_ports.text().split(',') if p.strip()]
            port_index = self.edit_port_index.text().strip()
            need_renum = self.chk_renumber.isChecked() and mid > 1
            gen = ConfigGenerator.stack_msr if self._device_type == "msr" else ConfigGenerator.stack_switch

            if sp == 0 and mid == 1:
                commands = gen(0, mid, self.spin_priority.value(), irf_ports, port_index, False)
            elif sp == 0 and mid > 1 and need_renum:
                commands = gen(0, mid, 1, irf_ports, port_index, True)
            elif sp == 0 and mid > 1 and not need_renum:
                commands = gen(0, mid, 1, irf_ports, port_index, False)
            elif sp == 1 and mid > 1 and need_renum:
                commands = gen(1, mid, 1, irf_ports, port_index, True)
            else:
                commands = self._build_rest_commands()

        if not commands:
            QMessageBox.warning(self, "提示", "没有需要推送的配置")
            return

        label = "全部配置" if not stacking else phase_labels[self._stack_phase]
        if QMessageBox.question(self, "确认",
                f"即将推送 {label}\n共 {len(commands)} 条命令\n确定执行?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return

        self._disable_buttons(True)
        self.log.append_text(f"\n[开始] 推送 {label}... ({len(commands)} 条命令)\n")
        self._worker = WorkThread(self.session, commands, "config")
        self._thread = QThread()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._on_push_done)
        self._worker.progress.connect(self.log.append_text)
        self._worker.error.connect(self._on_push_error)
        self._thread.start()

    def _on_push_done(self):
        self._disable_buttons(False)
        stacking = self._is_stack_configured()
        if stacking:
            total, phase_labels = self._get_phase_info()
            self._stack_phase += 1
            self.log.append_text(f"\n✅ 阶段「{phase_labels[self._stack_phase - 1]}」完成!\n")
            if self._stack_phase < total:
                self.log.append_text(f"点击「下一阶段」继续 → {phase_labels[self._stack_phase]}\n")
            else:
                self.log.append_text("\n✅ 所有配置推送完成!\n")
                QMessageBox.information(self, "完成", "配置推送完成")
                self._refresh_device_info()
        else:
            self.log.append_text("\n✅ 所有配置推送完成!\n")
            QMessageBox.information(self, "完成", "配置推送完成")
            self._refresh_device_info()
        self._update_ui_state()

    def _on_push_error(self, err_msg):
        self._disable_buttons(False)
        self.log.append_text(f"\n❌ 错误: {err_msg}\n")
        QMessageBox.critical(self, "错误", f"配置推送失败:\n{err_msg}")

    def _disable_buttons(self, disabled):
        self.btn_push.setEnabled(not disabled)
        self.btn_gen.setEnabled(not disabled)
        self.btn_next_phase.setEnabled(not disabled and self._stack_phase > 0)

    def _on_next_phase(self):
        self.log.append_text("\n[信息] 手动推进到下一阶段...\n")
        self._update_ui_state()
        self.log.append_text(f"当前阶段: {self._get_phase_info()[1][self._stack_phase]}\n")


# ════════════════════════════════════════════════════════════════
#  Tab 2: 设备信息采集和分析
# ════════════════════════════════════════════════════════════════

class InspectTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.console_session = ConsoleSession()
        self.ssh_session = SshSession()
        self.current_session = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # ── 连接方式选择 ──
        conn_type_layout = QHBoxLayout()
        conn_type_layout.addWidget(QLabel("连接方式:"))
        self.radio_console = QRadioButton("Console")
        self.radio_ssh = QRadioButton("SSH")
        self.radio_console.setChecked(True)
        self.conn_group = QButtonGroup(self)
        self.conn_group.addButton(self.radio_console, 0)
        self.conn_group.addButton(self.radio_ssh, 1)
        self.conn_group.idToggled.connect(self._on_conn_type_change)
        conn_type_layout.addWidget(self.radio_console)
        conn_type_layout.addWidget(self.radio_ssh)
        conn_type_layout.addStretch()
        layout.addLayout(conn_type_layout)

        # ── Console 连接设置 ──
        self.console_group = QGroupBox("Console 设置")
        cg = QHBoxLayout(self.console_group)
        cg.addWidget(QLabel("COM口:"))
        self.c_port = QComboBox()
        cg.addWidget(self.c_port)
        self.c_refresh = QPushButton("刷新")
        self.c_refresh.clicked.connect(self._refresh_ports)
        cg.addWidget(self.c_refresh)
        cg.addWidget(QLabel("波特率:"))
        self.c_baud = QComboBox()
        self.c_baud.addItems([str(b) for b in BAUDRATES])
        self.c_baud.setCurrentText("9600")
        cg.addWidget(self.c_baud)
        self.c_connect = QPushButton("连接")
        self.c_connect.clicked.connect(self._toggle_console)
        cg.addWidget(self.c_connect)
        self.c_status = StatusLED()
        cg.addWidget(self.c_status)
        cg.addStretch()
        layout.addWidget(self.console_group)

        # ── SSH 连接设置 ──
        self.ssh_group = QGroupBox("SSH 设置")
        sg = QHBoxLayout(self.ssh_group)
        sg.addWidget(QLabel("IP:"))
        self.s_ip = QLineEdit("192.168.1.1")
        self.s_ip.setMaximumWidth(150)
        sg.addWidget(self.s_ip)
        sg.addWidget(QLabel("端口:"))
        self.s_port = QSpinBox(); self.s_port.setRange(1, 65535); self.s_port.setValue(22)
        sg.addWidget(self.s_port)
        sg.addWidget(QLabel("用户:"))
        self.s_user = QLineEdit("admin")
        self.s_user.setMaximumWidth(100)
        sg.addWidget(self.s_user)
        sg.addWidget(QLabel("密码:"))
        self.s_pass = QLineEdit(); self.s_pass.setEchoMode(QLineEdit.Password)
        self.s_pass.setMaximumWidth(100)
        sg.addWidget(self.s_pass)
        self.s_connect = QPushButton("连接")
        self.s_connect.clicked.connect(self._toggle_ssh)
        sg.addWidget(self.s_connect)
        self.s_status = StatusLED()
        sg.addWidget(self.s_status)
        sg.addStretch()
        layout.addWidget(self.ssh_group)
        self.ssh_group.setVisible(False)

        # ── 采集命令选择 ──
        cmd_group = QGroupBox("采集命令")
        cmd_layout = QGridLayout(cmd_group)
        self.cmd_checks = {}
        for i, (name, cmd) in enumerate(COLLECT_COMMANDS.items()):
            cb = QCheckBox(name)
            cb.setChecked(True)
            cb.setToolTip(cmd)
            self.cmd_checks[name] = cb
            cmd_layout.addWidget(cb, i // 3, i % 3)
        cmd_layout.addWidget(QLabel(""), i // 3, (i % 3) + 1)  # spacer
        btn_row = cmd_layout.rowCount()
        self.btn_select_all = QPushButton("全选")
        self.btn_select_all.clicked.connect(self._select_all_cmds)
        cmd_layout.addWidget(self.btn_select_all, btn_row, 0)
        self.btn_collect = QPushButton("开始采集")
        self.btn_collect.clicked.connect(self._start_collect)
        self.btn_collect.setStyleSheet("background-color: #0078D4; color: white; padding: 6px 20px;")
        cmd_layout.addWidget(self.btn_collect, btn_row, 1)
        layout.addWidget(cmd_group)

        # ── 结果展示 ──
        self.result_tabs = QTabWidget2()
        self.overview_tab = QWidget()
        ov_layout = QVBoxLayout(self.overview_tab)
        self.overview_text = QTextEdit()
        self.overview_text.setReadOnly(True)
        ov_layout.addWidget(self.overview_text)
        self.result_tabs.addTab(self.overview_tab, "概览")

        self.raw_tab = QWidget()
        raw_layout = QVBoxLayout(self.raw_tab)
        self.raw_text = QTextEdit()
        self.raw_text.setReadOnly(True)
        raw_layout.addWidget(self.raw_text)
        self.result_tabs.addTab(self.raw_tab, "原始输出")

        self.log_tab = QWidget()
        log_layout = QVBoxLayout(self.log_tab)
        self.collect_log = TerminalLog()
        log_layout.addWidget(self.collect_log)
        self.result_tabs.addTab(self.log_tab, "采集日志")
        layout.addWidget(self.result_tabs)

        # ── 导出按钮 ──
        export_layout = QHBoxLayout()
        self.btn_export_report = QPushButton("导出报告")
        self.btn_export_report.clicked.connect(self._export_report)
        export_layout.addWidget(self.btn_export_report)
        export_layout.addStretch()
        layout.addLayout(export_layout)

        self._refresh_ports()
        self._on_conn_type_change(0, True)

    def _on_conn_type_change(self, btn_id, checked):
        if not checked:
            return
        is_console = btn_id == 0
        self.console_group.setVisible(is_console)
        self.ssh_group.setVisible(not is_console)

    def _refresh_ports(self):
        self.c_port.clear()
        for p in detect_serial_ports():
            self.c_port.addItem(p)

    def _toggle_console(self):
        if self.console_session.is_open:
            self.console_session.close()
            self.c_connect.setText("连接")
            self.current_session = None
        else:
            port = self.c_port.currentText()
            if not port:
                QMessageBox.warning(self, "提示", "请选择 COM 口")
                return
            try:
                self.console_session.open(port, int(self.c_baud.currentText()))
                self.c_connect.setText("断开")
                self.c_status.set_status("● 已连接", "#00AA00")
                self.current_session = self.console_session
            except Exception as e:
                QMessageBox.critical(self, "错误", str(e))

    def _toggle_ssh(self):
        if self.ssh_session.is_open:
            self.ssh_session.close()
            self.s_connect.setText("连接")
            self.current_session = None
        else:
            try:
                self.ssh_session.open(
                    self.s_ip.text(), self.s_port.value(),
                    self.s_user.text(), self.s_pass.text()
                )
                self.s_connect.setText("断开")
                self.s_status.set_status("● 已连接", "#00AA00")
                self.current_session = self.ssh_session
            except Exception as e:
                QMessageBox.critical(self, "错误", str(e))

    def _select_all_cmds(self):
        all_checked = all(cb.isChecked() for cb in self.cmd_checks.values())
        for cb in self.cmd_checks.values():
            cb.setChecked(not all_checked)

    def _start_collect(self):
        session = self.current_session
        if not session or not session.is_open:
            QMessageBox.warning(self, "提示", "请先连接设备")
            return

        cmds = [(name, COLLECT_COMMANDS[name]) for name, cb in self.cmd_checks.items() if cb.isChecked()]
        if not cmds:
            QMessageBox.warning(self, "提示", "请选择至少一个采集命令")
            return

        self.btn_collect.setEnabled(False)
        self._worker = WorkThread(session, cmds, "collect")
        self._thread = QThread()
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._thread.quit)
        self._worker.finished.connect(self._on_collect_done)
        self._worker.progress.connect(self.collect_log.append_text)
        self._worker.result.connect(self._on_collect_result)
        self._worker.error.connect(lambda e: self.collect_log.append_text(f"\n❌ 错误: {e}\n"))
        self._thread.start()

    def _on_collect_done(self):
        self.btn_collect.setEnabled(True)

    def _on_collect_result(self, results):
        self.raw_text.clear()
        overview = []
        for name, output in results.items():
            self.raw_text.appendPlainText(f"══════ {name} ══════\n")
            self.raw_text.appendPlainText(output)
            self.raw_text.appendPlainText("\n\n")

            # 解析
            if name == "设备版本":
                info = H3CParser.parse_version(output)
                overview.append("【设备概览】")
                for k, v in info.items():
                    overview.append(f"  {k}: {v}")
                overview.append("")
            elif name == "硬件信息":
                devices = H3CParser.parse_device(output)
                overview.append("【硬件信息】")
                for d in devices:
                    overview.append(f"  槽位 {d['槽位']}: {d['型号']} 状态: {d['状态']}")
                overview.append("")
            elif name == "接口概览":
                ifaces = H3CParser.parse_interface_brief(output)
                up = sum(1 for i in ifaces if i['链路状态'] == 'UP')
                down = sum(1 for i in ifaces if i['链路状态'] != 'UP')
                overview.append(f"【接口概览】共 {len(ifaces)} 个接口, UP: {up}, DOWN: {down}")
                overview.append("")
            elif name == "IRF 堆叠信息":
                members = H3CParser.parse_irf(output)
                overview.append(f"【IRF 堆叠】Member 数量: {len(members)}")
                for m in members:
                    overview.append(f"  Member ID: {m['MemberID']}")
                overview.append("")

        self.overview_text.setText('\n'.join(overview) if overview else "采集完成，无解析数据")
        self.collect_log.append_text("\n✅ 采集完成!\n")

    def _export_report(self):
        content = self.overview_text.toPlainText() + "\n\n" + self.raw_text.toPlainText()
        if not content.strip():
            QMessageBox.warning(self, "提示", "没有可导出的数据")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出报告", f"H3C_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
            "文本文件 (*.txt);;所有文件 (*)"
        )
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(content)
            QMessageBox.information(self, "完成", f"报告已导出到:\n{path}")


# ════════════════════════════════════════════════════════════════
#  主窗口
# ════════════════════════════════════════════════════════════════

# ════════════════════════════════════════════════════════════════
#  Tab 3: 远程批量配置
# ════════════════════════════════════════════════════════════════

class BatchConfigTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # ── 设备列表 ──
        self.device_table = QTableWidget(0, 6)
        self.device_table.setHorizontalHeaderLabels(["IP", "端口", "用户名", "密码", "连接状态", "操作结果"])
        self.device_table.horizontalHeader().setStretchLastSection(True)
        self.device_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.device_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        layout.addWidget(QLabel("目标设备列表:"))

        btn_row = QHBoxLayout()
        self.btn_add = QPushButton("添加设备")
        self.btn_add.clicked.connect(self._add_device)
        btn_row.addWidget(self.btn_add)
        self.btn_remove = QPushButton("删除选中")
        self.btn_remove.clicked.connect(self._remove_device)
        btn_row.addWidget(self.btn_remove)
        self.btn_batch_connect = QPushButton("批量连接测试")
        self.btn_batch_connect.setStyleSheet("background-color: #0078D4; color: white;")
        btn_row.addWidget(self.btn_batch_connect)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        layout.addWidget(self.device_table)

        # ── 配置命令 ──
        layout.addWidget(QLabel("下发配置命令 (每行一条):"))
        self.cmd_edit = QPlainTextEdit()
        self.cmd_edit.setPlaceholderText("system-view\ninterface GigabitEthernet1/0/1\ndescription To-Core\nquit\nsave force\ny")
        self.cmd_edit.setMaximumHeight(120)
        self.cmd_edit.setFont(QFont("Consolas", 10))
        layout.addWidget(self.cmd_edit)

        self.btn_push = QPushButton("批量下发配置")
        self.btn_push.setStyleSheet("background-color: #FF8C00; color: white; padding: 6px 20px;")
        layout.addWidget(self.btn_push)

        # ── 日志 ──
        self.log = TerminalLog()
        self.log.setPlaceholderText("批量操作日志将显示在这里...")
        layout.addWidget(self.log)

        # 默认添加一个示例
        self._add_default_device()

    def _add_device(self, ip="", port=22, user="admin", pw=""):
        row = self.device_table.rowCount()
        self.device_table.insertRow(row)
        self.device_table.setItem(row, 0, QTableWidgetItem(ip))
        p = QTableWidgetItem(str(port))
        self.device_table.setItem(row, 1, p)
        self.device_table.setItem(row, 2, QTableWidgetItem(user))
        pw_item = QTableWidgetItem(pw)
        pw_item.setFlags(pw_item.flags() | Qt.ItemIsEditable)
        self.device_table.setItem(row, 3, pw_item)
        self.device_table.setItem(row, 4, QTableWidgetItem("未连接"))
        self.device_table.setItem(row, 5, QTableWidgetItem(""))

    def _add_default_device(self):
        self._add_device("192.168.1.1", 22, "admin", "admin123")

    def _remove_device(self):
        rows = set(i.row() for i in self.device_table.selectedIndexes())
        for r in sorted(rows, reverse=True):
            self.device_table.removeRow(r)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("H3C 网络设备自动化工具")
        self.resize(1200, 850)
        self.tabs = QTabWidget()
        self.tab_setup = SetupTab()
        self.tab_inspect = InspectTab()
        self.tab_batch = BatchConfigTab()
        self.tabs.addTab(self.tab_setup, "开局配置")
        self.tabs.addTab(self.tab_inspect, "设备信息采集和分析")
        self.tabs.addTab(self.tab_batch, "远程批量配置")
        self.setCentralWidget(self.tabs)


# ════════════════════════════════════════════════════════════════
#  入口
# ════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    # 高 DPI 支持
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
