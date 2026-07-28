"""
诊断信息采集页面
- 工具栏（导入/新增/检测/采集/删除/导出/列设置）
- 设备表格（多选、复选框、右键菜单）
- 日志输出窗口
"""
import json
import time
from pathlib import Path
from datetime import datetime
from typing import Optional

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                                QPushButton, QTableView, QHeaderView,
                                QAbstractItemView, QMenu, QMessageBox,
                                QFileDialog, QFrame, QLabel, QCheckBox,
                                )
from PySide6.QtCore import (Qt, QThreadPool, QTimer, Signal, QEvent)
from PySide6.QtGui import QFont
from ui.device_table_model import DeviceTableModel
from ui.add_device_dialog import AddDeviceDialog
from ui.column_settings_dialog import ColumnSettingsDialog
from ui.device_detail_dialog import DeviceDetailDialog
from core.excel_loader import ExcelLoader, ExcelLoadError
from workers.detect_worker import DetectWorker
from workers.collect_worker import CollectWorker, BatchCollectWorker
from utils.i18n import tr


class LogOutput(QWidget):
    """日志输出控件"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # 标题栏
        header = QHBoxLayout()
        self._lbl_title = QLabel(tr("log_title"))
        self._lbl_title.setStyleSheet("font-weight: bold; color: #555;")
        header.addWidget(self._lbl_title)
        header.addStretch()
        self.btn_clear = QPushButton(tr("log_clear"))
        self.btn_clear.setFixedWidth(50)
        self.btn_clear.setFlat(True)
        self.btn_clear.setStyleSheet("color: #888;")
        header.addWidget(self.btn_clear)
        layout.addLayout(header)

        from PySide6.QtWidgets import QPlainTextEdit
        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setFont(QFont("Consolas", 9))
        self.text_edit.setMaximumBlockCount(5000)
        self.text_edit.setPlaceholderText(tr("log_placeholder"))
        self.text_edit.setStyleSheet("""
            QPlainTextEdit {
                background-color: #ffffff;
                color: #222222;
                border: 1px solid #ccc;
            }
        """)
        layout.addWidget(self.text_edit)

        self.btn_clear.clicked.connect(self.text_edit.clear)

    def append(self, message: str):
        """追加日志"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.text_edit.appendPlainText(f"[{timestamp}] {message}")
        # 自动滚动到底部
        sb = self.text_edit.verticalScrollBar()
        sb.setValue(sb.maximum())

    def info(self, message: str):
        self.append(f"ℹ️ {message}")

    def success(self, message: str):
        self.append(f"✅ {message}")

    def warning(self, message: str):
        self.append(f"⚠️ {message}")

    def error(self, message: str):
        self.append(f"❌ {message}")

    def device_log(self, ip: str, message: str):
        """带设备 IP 的日志"""
        self.append(f"[{ip}] {message}")


class ActionColumnDelegate:
    """操作列委托（独立菜单生成逻辑）"""

    @staticmethod
    def show_menu(table_view: QTableView, row: int, global_pos,
                  detail_callback, delete_callback):
        """显示操作下拉菜单"""
        menu = QMenu()
        menu.addAction(tr("action_detail_view"), lambda: detail_callback(row))
        menu.addSeparator()
        menu.addAction(tr("action_delete_device"), lambda: delete_callback(row))
        menu.exec(global_pos)


class RowCheckbox(QWidget):
    """每行嵌入的原生 QCheckBox"""

    toggled = Signal(int, bool)  # row, checked

    def __init__(self, row: int, checked: bool = False, parent=None):
        super().__init__(parent)
        self.row = row
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setAlignment(Qt.AlignCenter)
        self.cb = QCheckBox()
        self.cb.setChecked(checked)
        self.cb.stateChanged.connect(
            lambda checked: self.toggled.emit(self.row, checked))
        layout.addWidget(self.cb)

    def set_checked(self, checked: bool):
        self.cb.setChecked(checked)

    def is_checked(self) -> bool:
        return self.cb.isChecked()


class ActionWidget(QWidget):
    """操作列按钮组（👁 详情）"""

    detail_clicked = Signal(str)  # 参数: 设备 IP

    BTN_STYLE = """
        QPushButton {
            background-color: transparent;
            border: 1px solid #d0d0d0;
            border-radius: 3px;
            font-size: 11px;
            padding: 0px;
        }
        QPushButton:hover {
            background-color: #e0e0e0;
            border: 1px solid #0078D4;
        }
        QPushButton:pressed {
            background-color: #ccc;
        }
    """

    def __init__(self, device_ip: str, parent=None):
        super().__init__(parent)
        self.device_ip = device_ip
        self._setup_ui()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(1, 4, 1, 4)
        layout.setAlignment(Qt.AlignCenter)

        self.btn_detail = QPushButton("👁")
        self.btn_detail.setToolTip(tr("action_detail_tooltip"))
        self.btn_detail.setFixedSize(24, 22)
        self.btn_detail.setStyleSheet(self.BTN_STYLE)

        self.btn_detail.clicked.connect(
            lambda: self.detail_clicked.emit(self.device_ip))

        layout.addWidget(self.btn_detail)


class CollectPage(QWidget):
    """诊断信息采集页面"""

    # 自定义信号
    detect_finished = Signal()
    collect_finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._config_dir = Path("config")
        self._result_dir = Path("data/result")
        self._result_dir.mkdir(parents=True, exist_ok=True)

        # 设备数据
        self.model = DeviceTableModel(self)

        # 并行检测计数
        self._detect_pending = 0

        # 保持工作线程引用，防止信号因 GC 丢失
        self._workers: set = set()

        # 采集计时追踪
        self._collecting_timers: dict = {}   # {ip: start_time}
        self._collection_progress_timer = QTimer(self)
        self._collection_progress_timer.setInterval(1000)

        self._setup_ui()
        self._connect_signals()
        self._load_column_config()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        # ── 工具栏：第一行 — 设备管理（灰色次要按钮） ──
        toolbar1 = QHBoxLayout()
        toolbar1.setSpacing(6)

        self.btn_import = QPushButton("📥 导入表格")
        self.btn_import.setToolTip("从 Excel 文件导入设备列表")
        self.btn_import.setStyleSheet(self._btn_style_secondary())
        toolbar1.addWidget(self.btn_import)

        self.btn_add = QPushButton("➕ 新增条目")
        self.btn_add.setToolTip("手动添加一台设备")
        self.btn_add.setStyleSheet(self._btn_style_secondary())
        toolbar1.addWidget(self.btn_add)

        self.btn_delete = QPushButton("🗑 删除条目")
        self.btn_delete.setToolTip("删除选中的设备")
        self.btn_delete.setStyleSheet(self._btn_style_secondary())
        toolbar1.addWidget(self.btn_delete)

        self.btn_export = QPushButton("📤 选中导出")
        self.btn_export.setToolTip("导出采集结果")
        self.btn_export.setStyleSheet(self._btn_style_secondary())
        toolbar1.addWidget(self.btn_export)

        toolbar1.addStretch()

        self.btn_columns = QPushButton("⚙ 列设置")
        self.btn_columns.setToolTip("设置表格显示的列")
        self.btn_columns.setStyleSheet(self._btn_style_secondary())
        toolbar1.addWidget(self.btn_columns)

        layout.addLayout(toolbar1)

        # ── 分割线 ──
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setStyleSheet("QFrame { color: #ddd; max-height: 1px; margin: 2px 0; }")
        layout.addWidget(sep)

        # ── 工具栏：第二行 — 核心功能（蓝色主要按钮） ──
        toolbar2 = QHBoxLayout()
        toolbar2.setSpacing(6)

        # 全选/取消按钮（放在检测前面，方便全选后直接操作）
        self.btn_select_all = QPushButton("全选")
        self.btn_select_all.setToolTip("全选/取消全选")
        self.btn_select_all.setStyleSheet(self._btn_style_primary())
        self.btn_select_all.setCheckable(True)
        toolbar2.addWidget(self.btn_select_all)

        self.btn_detect = QPushButton("🔍 状态检测")
        self.btn_detect.setToolTip("SSH 登录设备并采集基本信息")
        self.btn_detect.setStyleSheet(self._btn_style_primary())
        toolbar2.addWidget(self.btn_detect)

        self.btn_collect = QPushButton("📡 诊断采集")
        self.btn_collect.setToolTip("对选中的设备执行诊断采集")
        self.btn_collect.setStyleSheet(self._btn_style_primary())
        toolbar2.addWidget(self.btn_collect)

        toolbar2.addStretch()

        layout.addLayout(toolbar2)


        # ── 设备表格 ──
        self.table_view = QTableView()
        self.table_view.setModel(self.model)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setSortingEnabled(True)
        self.table_view.setShowGrid(True)
        self.table_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # 单击即编辑（让复选框可点击）
        self.table_view.setEditTriggers(
            QAbstractItemView.SelectedClicked
            | QAbstractItemView.DoubleClicked)
        # 自定义表头
        self._header = QHeaderView(Qt.Horizontal)
        self.table_view.setHorizontalHeader(self._header)
        self.table_view.verticalHeader().setVisible(False)
        self.table_view.verticalHeader().setSectionResizeMode(
            QHeaderView.Fixed)
        self.table_view.verticalHeader().setDefaultSectionSize(28)
        # 禁用水平滚动条（列宽自动缩放到恰好填满视口）
        self.table_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table_view.setStyleSheet("""
            QTableView {
                border: 1px solid #ddd;
                gridline-color: #eee;
                font-size: 12px;
            }
            QTableView::item {
                padding: 4px 8px;
            }
            QTableView::item:selected {
                background-color: #0078D4;
                color: white;
            }
        """)
        layout.addWidget(self.table_view, 1)

        # ── 日志输出 ──
        self.log = LogOutput()
        self.log.setMaximumHeight(180)
        layout.addWidget(self.log)

        # ── 初始化表格列宽 ──
        self._init_column_widths()

        # 设置按钮初始文字
        self._set_button_texts()

        # 统一工具栏按钮大小
        for _btn in [self.btn_import, self.btn_add, self.btn_delete,
                      self.btn_export, self.btn_select_all,
                      self.btn_detect, self.btn_collect]:
            _btn.setFixedSize(100, 25)
        self.btn_columns.setFixedSize(100, 25)

    def _set_button_texts(self):
        """设置/刷新所有按钮文字和工具提示"""
        # 第一行工具栏
        self.btn_import.setText(tr("btn_import"))
        self.btn_import.setToolTip(tr("btn_import_tip"))
        self.btn_add.setText(tr("btn_add"))
        self.btn_add.setToolTip(tr("btn_add_tip"))
        self.btn_delete.setText(tr("btn_delete"))
        self.btn_delete.setToolTip(tr("btn_delete_tip"))
        self.btn_export.setText(tr("btn_export"))
        self.btn_export.setToolTip(tr("btn_export_tip"))
        self.btn_columns.setText(tr("btn_columns"))
        self.btn_columns.setToolTip(tr("btn_columns_tip"))

        # 第二行工具栏
        self.btn_select_all.setText(tr("btn_select_all"))
        self.btn_select_all.setToolTip(tr("btn_select_all_tip"))
        self.btn_detect.setText(tr("btn_detect"))
        self.btn_detect.setToolTip(tr("btn_detect_tip"))
        self.btn_collect.setText(tr("btn_collect"))
        self.btn_collect.setToolTip(tr("btn_collect_tip"))

    def _btn_style_primary(self) -> str:
        """蓝色主要按钮样式（核心操作：检测/采集）"""
        return """
            QPushButton {
                background-color: #0078D4;
                color: white;
                border: none;
                padding: 4px 16px;
                border-radius: 4px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #1A8CE8;
                color: white;
            }
            QPushButton:pressed {
                background-color: #005A9E;
                color: white;
            }
            QPushButton:disabled {
                background-color: #ccc;
                color: #888;
            }
        """

    def _btn_style_secondary(self) -> str:
        """灰色次要按钮样式（管理操作：导入/新增/删除/导出/列设置）"""
        return """
            QPushButton {
                background-color: #f0f0f0;
                color: #333;
                border: 1px solid #d0d0d0;
                padding: 4px 14px;
                border-radius: 4px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #e0e0e0;
                color: #000;
                border: 1px solid #bbb;
            }
            QPushButton:pressed {
                background-color: #d0d0d0;
                color: #000;
            }
            QPushButton:disabled {
                background-color: #f5f5f5;
                color: #bbb;
                border: 1px solid #e8e8e8;
            }
        """

    def _separator(self) -> QFrame:
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet("color: #ddd;")
        sep.setFixedWidth(2)
        return sep

    def _init_column_widths(self):
        """初始化列宽 & 伸缩策略"""
        from ui.device_table_model import FIELD_WIDTH, FIELD_KEYS
        header = self.table_view.horizontalHeader()

        # 先统一设为 Interactive
        header.setSectionResizeMode(QHeaderView.Interactive)

        # 设置每列宽度（仅 Interactive 列有效）
        for col in range(self.model.columnCount()):
            field = self.model._visible_column_to_field(col)
            if field and field in FIELD_WIDTH:
                header.resizeSection(col, FIELD_WIDTH[field])

        # 复选框列 —— 固定宽度，不可拖动
        checked_col = self.model._field_to_visible_column("checked")
        if checked_col is not None:
            header.setSectionResizeMode(checked_col, QHeaderView.Fixed)

        # 操作列 —— 固定宽度，不可拖动，不可隐藏
        action_col = self.model._field_to_visible_column("action")
        if action_col is not None:
            header.setSectionResizeMode(action_col, QHeaderView.Fixed)
            self.table_view.setColumnHidden(action_col, False)

        # 设备名称列 —— 交互模式，用户可拖动调整宽度
        hostname_col = self.model._field_to_visible_column("hostname")
        if hostname_col is not None:
            header.setSectionResizeMode(hostname_col, QHeaderView.Interactive)

        # 刷新操作列按钮
        QTimer.singleShot(0, self._refresh_action_columns)
        # 铺满剩余宽度
        QTimer.singleShot(50, self._fill_table_width)

    # ═════════════════════════════════════════════════════
    #  自动铺满
    # ═════════════════════════════════════════════════════

    def _fill_table_width(self):
        """将所有 Interactive 列按比例缩放，恰好填满视口宽度，不溢出也不留空"""
        header = self.table_view.horizontalHeader()
        available = self.table_view.viewport().width()

        # 固定列（复选框 + 操作列）宽度固定，不参与缩放
        fixed_width = 0
        for col in range(self.model.columnCount()):
            if header.sectionResizeMode(col) != QHeaderView.Interactive:
                fixed_width += header.sectionSize(col)

        available -= fixed_width
        if available <= 0:
            return

        # Interactive 列列表
        interactive_cols = []
        for col in range(self.model.columnCount()):
            if header.sectionResizeMode(col) == QHeaderView.Interactive:
                interactive_cols.append(col)
        if not interactive_cols:
            return

        total = sum(header.sectionSize(c) for c in interactive_cols)
        if total == 0:
            return

        # 按比例缩放
        for col in interactive_cols:
            cur = header.sectionSize(col)
            ratio = cur / total
            new_size = max(40, int(available * ratio))
            header.resizeSection(col, new_size)

        # 取整误差补给最大的列
        remaining = available - sum(header.sectionSize(c)
                                    for c in interactive_cols)
        if remaining > 0:
            biggest = max(interactive_cols,
                          key=lambda c: header.sectionSize(c))
            header.resizeSection(biggest,
                                 header.sectionSize(biggest) + remaining)

    def _table_resized(self):
        """窗口缩放时重新铺满"""
        QTimer.singleShot(50, self._fill_table_width)

    def eventFilter(self, obj, event):
        """捕获表格视口缩放事件"""
        if obj == self.table_view.viewport() and event.type() == QEvent.Resize:
            self._table_resized()
        return super().eventFilter(obj, event)

    # ═════════════════════════════════════════════════════
    #  操作列按钮渲染
    # ═════════════════════════════════════════════════════

    def _refresh_action_columns(self):
        """刷新复选框列 + 操作列按钮"""
        checked_col = self.model._field_to_visible_column("checked")
        action_col = self.model._field_to_visible_column("action")

        # 清除旧 widgets
        for col in (checked_col, action_col):
            if col is None:
                continue
            for row in range(self.model.rowCount()):
                idx = self.model.index(row, col)
                self.table_view.setIndexWidget(idx, None)

        if checked_col is None and action_col is None:
            return

        # 逐行创建控件
        for row in range(self.model.rowCount()):
            device = self.model.get_device(row)
            if not device:
                continue

            # 复选框列
            if checked_col is not None:
                idx = self.model.index(row, checked_col)
                rcb = RowCheckbox(row, row in self.model._checked_rows)
                rcb.toggled.connect(self._on_checkbox_toggled)
                self.table_view.setIndexWidget(idx, rcb)

            # 操作列详情按钮
            if action_col is not None:
                idx = self.model.index(row, action_col)
                aw = ActionWidget(device["ip"])
                aw.detail_clicked.connect(self._detail_single_by_ip)
                self.table_view.setIndexWidget(idx, aw)

    def _detail_single_by_ip(self, ip: str):
        """按 IP 打开设备详情"""
        for row, d in enumerate(self.model.get_devices()):
            if d["ip"] == ip:
                self._show_detail(row)
                return

    def _connect_signals(self):
        """连接信号"""
        # 工具栏按钮
        self.btn_import.clicked.connect(self._on_import_excel)
        self.btn_add.clicked.connect(self._on_add_device)
        self.btn_detect.clicked.connect(self._on_detect)
        self.btn_collect.clicked.connect(self._on_collect_selected)
        self.btn_delete.clicked.connect(self._on_delete_selected)
        self.btn_export.clicked.connect(self._on_export)
        self.btn_columns.clicked.connect(self._on_column_settings)
        self.btn_select_all.clicked.connect(self._on_select_all)

        # 表格
        self.table_view.customContextMenuRequested.connect(
            self._on_table_context_menu)
        self.table_view.doubleClicked.connect(self._on_table_double_click)
        # 窗口缩放时重新铺满
        self.table_view.viewport().installEventFilter(self)

        # 模型数据变化
        self.model.modelReset.connect(self._on_model_reset)
        self.model.rowsInserted.connect(self._on_model_rows_changed)
        self.model.rowsRemoved.connect(self._on_model_rows_changed)

        # 采集进度计时
        self._collection_progress_timer.timeout.connect(
            self._on_collection_timer_tick)

        # 线程池
        self.thread_pool = QThreadPool.globalInstance()
        self.log.info(
            tr("log_threadpool", self.thread_pool.maxThreadCount()))

    # ═════════════════════════════════════════════════════
    #  设备管理
    # ═════════════════════════════════════════════════════

    def _on_import_excel(self):
        """导入 Excel 文件"""
        path, _ = QFileDialog.getOpenFileName(
            self, tr("msg_import_title"), "",
            tr("msg_import_filter"))
        if not path:
            return

        self.log.info(tr("log_import_reading", path))
        loader = ExcelLoader()
        try:
            devices = loader.load(path)
        except ExcelLoadError as e:
            self.log.error(tr("log_import_fail", e))
            QMessageBox.warning(self, tr("msg_import_fail"), str(e))
            return

        # 标准化字段名（Excel 读取的字段名可能不同）
        normalized = []
        for d in devices:
            normalized.append({
                "ip": d.get("host", ""),
                "port": d.get("port", 22),
                "username": d.get("username", "admin"),
                "password": d.get("password", ""),
                "hostname": "",
                "type": "",
                "model": "",
                "version": "",
                "cpu": "",
                "memory": "",
                "serial": "",
                "status": "未检测",
                "collect_status": "未采集",
                "diag_file": "",
            })

        current = self.model.get_devices()
        existing_ips = {d["ip"] for d in current if d.get("ip")}

        # 过滤表格中已有的 IP 以及 Excel 自身的重复 IP
        seen_in_batch = set()
        new_devices = []
        for d in normalized:
            if d["ip"] in existing_ips or d["ip"] in seen_in_batch:
                self.log.warning(f"⏭ 跳过重复 IP: {d['ip']}")
            else:
                seen_in_batch.add(d["ip"])
                new_devices.append(d)

        if not new_devices:
            self.log.warning("没有新设备需要添加（所有 IP 均已存在）")
            return

        current.extend(new_devices)
        self.model.set_devices(current)
        self.log.success(tr("log_import_done", len(new_devices)))

    def _on_add_device(self):
        """手动添加设备"""
        dialog = AddDeviceDialog(self)
        if dialog.exec():
            data = dialog.get_device_data()
            if data:
                # 检查 IP 是否已存在
                for d in self.model.get_devices():
                    if d.get("ip") == data["ip"]:
                        self.log.warning(f"⏭ IP {data['ip']} 已存在，添加已忽略")
                        return
                self.model.add_device(data)
                self.log.success(tr("log_device_added", data["ip"]))

    def _on_delete_selected(self):
        """删除选中的设备"""
        checked = self.model.get_checked_rows()
        if not checked:
            self.log.warning(tr("log_delete_no_sel"))
            return

        count = len(checked)
        confirm = QMessageBox.question(
            self, tr("msg_delete_confirm_title"),
            tr("msg_delete_confirm", count),
            QMessageBox.Yes | QMessageBox.No)
        if confirm == QMessageBox.Yes:
            self.model.remove_selected(checked)
            self.log.success(tr("log_deleted", count))

    def _delete_device(self, row: int):
        """删除单台设备（菜单调用）"""
        device = self.model.get_device(row)
        if device:
            confirm = QMessageBox.question(
                self, "确认删除",
                f"确定删除设备 {device.get('ip', '')}？",
                QMessageBox.Yes | QMessageBox.No)
            if confirm == QMessageBox.Yes:
                self.model.remove_device(row)
                self.log.info(tr("log_device_deleted", device.get("ip", "")))

    # ═════════════════════════════════════════════════════
    #  状态检测
    # ═════════════════════════════════════════════════════

    def _on_detect(self):
        """状态检测：只检测勾选的设备"""
        devices = self.model.get_checked_devices()
        if not devices:
            self.log.warning(tr("log_detect_no_sel"))
            return

        # 标记为"检测中"
        checked_ips = {d["ip"] for d in devices}
        for row, d in enumerate(self.model.get_devices()):
            if d["ip"] in checked_ips:
                self.model.update_device_field(row, "status", "检测中")

        self._detect_pending = len(devices)
        self._set_buttons_enabled(False)
        self.log.info(tr("log_detect_start", self._detect_pending))

        # 每台设备提交一个 DetectWorker 到线程池，自动并发执行
        for d in devices:
            worker = DetectWorker(
                ip=d["ip"],
                port=d.get("port", 22),
                username=d.get("username", "admin"),
                password=d.get("password", ""),
            )
            worker.signals.device_progress.connect(
                self._on_detect_device_progress)
            worker.signals.device_result.connect(
                self._on_detect_device_result)
            worker.signals.finished.connect(
                self._on_detect_one_finished)
            self.thread_pool.start(worker)

    def _on_detect_device_progress(self, ip: str, message: str):
        """检测进度（设备级）"""
        self.log.device_log(ip, message)

    def _on_detect_device_result(self, ip: str, result: dict):
        """检测结果（设备级）"""
        info = result.get("info", {})
        devices = self.model.get_devices()
        for row, d in enumerate(devices):
            if d["ip"] == ip:
                self.model.update_device_info(row, {
                    "hostname": info.get("hostname", "N/A"),
                    "model": info.get("model", "N/A"),
                    "type": info.get("type", ""),
                    "version": info.get("version", "N/A"),
                    "cpu": info.get("cpu", "N/A"),
                    "memory": info.get("memory", "N/A"),
                    "serial": info.get("serial", "N/A"),
                    "status": info.get("status", "离线"),
                })
                break

    def _on_detect_one_finished(self, result):
        """单台检测完成——自减计数，全部完成后恢复 UI"""
        self._detect_pending -= 1
        if self._detect_pending <= 0:
            self._detect_pending = 0
            self._set_buttons_enabled(True)
            self.log.success("设备状态检测完成")
            self.detect_finished.emit()

    # ═════════════════════════════════════════════════════
    #  诊断采集
    # ═════════════════════════════════════════════════════

    def _on_collection_timer_tick(self):
        """每秒刷新采集中的设备计时"""
        now = time.time()
        for ip, start_time in list(self._collecting_timers.items()):
            elapsed = int(now - start_time)
            for row, d in enumerate(self.model.get_devices()):
                if d["ip"] == ip:
                    self.model.update_device_field(
                        row, "collect_status", f"采集中 ({elapsed}s)")
                    break

    def _on_collect_selected(self):
        """采集选中设备的诊断信息"""
        checked = self.model.get_checked_devices()
        if not checked:
            self.log.warning("请先勾选要采集的设备")
            return

        self.log.info(f"开始采集勾选的 {len(checked)} 台设备诊断信息...")

        device_list = [
            (d["ip"], d.get("port", 22),
             d.get("username", "admin"), d.get("password", ""),
             d.get("hostname", ""))
            for d in checked
        ]

        for d in checked:
            # 找到行号并标记为排队
            for row, dev in enumerate(self.model.get_devices()):
                if dev["ip"] == d["ip"]:
                    self.model.update_device_field(row, "collect_status", "排队中")
                    break

        # ── 启动采集计时（每台设备单独在 _on_collect_device_progress 中开始） ──
        self._collection_progress_timer.start(1000)

        self._set_buttons_enabled(False)

        worker = BatchCollectWorker(device_list)
        worker.signals.device_progress.connect(
            self._on_collect_device_progress)
        worker.signals.device_result.connect(
            self._on_collect_device_result)
        worker.signals.finished.connect(self._on_collect_finished)
        worker.signals.error.connect(self.log.error)
        worker.signals.progress.connect(self.log.append)

        # 保持引用防止 GC 导致信号丢失
        self._workers.add(worker)
        worker.signals.finished.connect(
            lambda: self._workers.discard(worker))

        self.thread_pool.start(worker)

    def _on_collect_device_progress(self, ip: str, message: str):
        # 首次收到进度 → 开始该设备独立计时，状态从"排队中"切换为"采集中"
        if ip not in self._collecting_timers:
            self._collecting_timers[ip] = time.time()
            for row, d in enumerate(self.model.get_devices()):
                if d["ip"] == ip:
                    self.model.update_device_field(
                        row, "collect_status", "采集中")
                    break
        self.log.device_log(ip, message)

    def _on_collect_device_result(self, ip: str, result: dict):
        # 从计时追踪中移除
        self._collecting_timers.pop(ip, None)

        success = result.get("success", False)
        col_status = "已完成" if success else "失败"
        found = False
        for row, d in enumerate(self.model.get_devices()):
            if d["ip"] == ip:
                diag_file = result.get("diag_file", "")
                self.model.update_device_info(row, {
                    "collect_status": col_status,
                    "diag_file": diag_file,
                })
                found = True
                break

        if found:
            self.log.info(f"[{ip}] 状态更新为「{col_status}」")
        else:
            self.log.warning(f"[{ip}] 在设备列表中未找到，状态无法更新")

    def _on_collect_finished(self):
        # 停止采集计时
        self._collection_progress_timer.stop()
        self._collecting_timers.clear()

        self._set_buttons_enabled(True)

        # 兜底检查：将仍处于"排队中"或"采集中"的设备标记为"失败"
        stuck_count = 0
        for row, d in enumerate(self.model.get_devices()):
            cs = str(d.get("collect_status", ""))
            if cs.startswith("排队中") or cs.startswith("采集中"):
                self.model.update_device_field(row, "collect_status", "失败")
                stuck_count += 1

        if stuck_count > 0:
            self.log.warning(
                f"有 {stuck_count} 台设备未正常返回结果，已标记为「失败」")
        else:
            self.log.success("诊断采集完成")

        self.collect_finished.emit()

    def _collect_single(self, row: int):
        """采集单台设备（菜单调用）"""
        device = self.model.get_device(row)
        if not device:
            return

        self.model.update_device_field(row, "collect_status", "采集中")
        self.log.info(f"开始采集: {device['ip']}")

        worker = CollectWorker(
            device["ip"], device.get("port", 22),
            device.get("username", "admin"), device.get("password", ""),
            device_name=device.get("hostname", ""))
        worker.signals.device_progress.connect(
            self._on_collect_device_progress)
        worker.signals.device_result.connect(
            lambda ip, r: self._on_collect_device_result(ip, r))
        worker.signals.finished.connect(
            lambda: self._set_buttons_enabled(True))
        worker.signals.error.connect(self.log.error)

        # 保持引用防止 GC 导致信号丢失
        self._workers.add(worker)
        worker.signals.finished.connect(
            lambda: self._workers.discard(worker))

        self.thread_pool.start(worker)

    # ═════════════════════════════════════════════════════
    #  查看结果 & 导出
    # ═════════════════════════════════════════════════════

    def _show_detail(self, row: int):
        """打开设备详情"""
        device = self.model.get_device(row)
        if not device:
            return
        dialog = DeviceDetailDialog(device, self)
        dialog.exec()

    def _on_export(self):
        """导出结果（只导出勾选的设备）"""
        devices = self.model.get_checked_devices()
        if not devices:
            self.log.warning(tr("log_export_no_sel"))
            return

        dir_path = QFileDialog.getExistingDirectory(
            self, "选择导出目录", str(self._result_dir))
        if not dir_path:
            return

        export_path = Path(dir_path)
        try:
            export_data = []
            for d in devices:
                export_data.append({
                    "ip": d.get("ip", ""),
                    "hostname": d.get("hostname", ""),
                    "model": d.get("model", ""),
                    "version": d.get("version", ""),
                    "cpu": d.get("cpu", ""),
                    "memory": d.get("memory", ""),
                    "serial": d.get("serial", ""),
                    "status": d.get("status", ""),
                    "diag_file": d.get("diag_file", ""),
                })

            out_file = export_path / f"export_{datetime.now():%Y%m%d_%H%M%S}.json"
            out_file.write_text(
                json.dumps(export_data, ensure_ascii=False, indent=2),
                encoding="utf-8")
            self.log.success(f"导出完成: {out_file}")
        except Exception as e:
            self.log.error(f"导出失败: {e}")
            QMessageBox.warning(self, tr("msg_export_fail"), str(e))

    # ═════════════════════════════════════════════════════
    #  列设置 & 配置持久化
    # ═════════════════════════════════════════════════════

    def _on_column_settings(self):
        """列设置"""
        visible = self.model.get_visible_fields()
        dialog = ColumnSettingsDialog(visible, self)
        if dialog.exec():
            new_visible = dialog.get_visible_fields()
            self.model.set_visible_fields(new_visible)
            self._init_column_widths()
            self._save_column_config()

    def _save_column_config(self):
        """保存列配置到 JSON"""
        self._config_dir.mkdir(parents=True, exist_ok=True)
        config_file = self._config_dir / "ui_config.json"
        try:
            config = {
                "visible_columns": self.model.get_visible_fields(),
                "save_time": datetime.now().isoformat(),
            }
            config_file.write_text(
                json.dumps(config, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception as e:
            self.log.warning(f"保存配置失败: {e}")

    def _load_column_config(self):
        """从 JSON 加载列配置"""
        config_file = self._config_dir / "ui_config.json"
        if not config_file.exists():
            return
        try:
            config = json.loads(config_file.read_text(encoding="utf-8"))
            visible = config.get("visible_columns", [])
            if visible:
                self.model.set_visible_fields(visible)
                self._init_column_widths()
        except Exception as e:
            self.log.warning(f"加载配置失败: {e}")

    # ═════════════════════════════════════════════════════
    #  右键菜单
    # ═════════════════════════════════════════════════════

    def _on_table_context_menu(self, pos):
        """表格右键菜单"""
        index = self.table_view.indexAt(pos)
        if not index or not index.isValid():
            # 空白区域右键 → 清空列表
            menu = QMenu()
            menu.addAction(tr("action_clear_all"), self._clear_all_devices)
            menu.exec(self.table_view.viewport().mapToGlobal(pos))
            return

        row = index.row()
        global_pos = self.table_view.viewport().mapToGlobal(pos)

        ActionColumnDelegate.show_menu(
            self.table_view, row, global_pos,
            detail_callback=self._show_detail,
            delete_callback=self._delete_device,
        )

    def _clear_all_devices(self):
        """清空所有设备"""
        confirm = QMessageBox.question(
            self, "确认清空",
            tr("msg_clear_all_confirm"),
            QMessageBox.Yes | QMessageBox.No)
        if confirm == QMessageBox.Yes:
            self.model.remove_all()
            self.log.info(tr("log_cleared"))

    def _on_table_double_click(self, index):
        """双击设备行 → 打开设备详情（复选框列不触发）"""
        if index.isValid():
            field = self.model._visible_column_to_field(index.column())
            if field == "checked":
                return
            self._show_detail(index.row())

    # ═════════════════════════════════════════════════════
    #  复选框操作
    # ═════════════════════════════════════════════════════

    def _on_checkbox_toggled(self, row: int, checked: bool):
        """行复选框切换"""
        if checked:
            self.model._checked_rows.add(row)
        else:
            self.model._checked_rows.discard(row)
        self._update_select_all_button()

    def _on_select_all(self):
        """全选/全不选按钮"""
        total = self.model.rowCount()
        if total == 0:
            return

        checked_count = len(self.model.get_checked_rows())
        if checked_count == total:
            # 全部已选 → 全不选
            self.model.set_all_checked(False)
            self._sync_all_checkboxes()
            self.log.info("已取消全选")
        else:
            # 部分或未选 → 全选
            self.model.set_all_checked(True)
            self._sync_all_checkboxes()
            self.log.info(f"已全选 {total} 台设备")
        self._update_select_all_button()

    def _sync_all_checkboxes(self):
        """同步所有行复选框的状态到模型"""
        checked_col = self.model._field_to_visible_column("checked")
        if checked_col is None:
            return
        for row in range(self.model.rowCount()):
            idx = self.model.index(row, checked_col)
            w = self.table_view.indexWidget(idx)
            if w and hasattr(w, 'cb'):
                w.cb.blockSignals(True)
                w.set_checked(row in self.model._checked_rows)
                w.cb.blockSignals(False)

    def _update_select_all_button(self):
        """更新全选按钮文字和状态"""
        total = self.model.rowCount()
        if total == 0:
            self.btn_select_all.setText(tr("btn_select_all"))
            self.btn_select_all.setChecked(False)
            return
        checked_count = len(self.model.get_checked_rows())
        if checked_count == 0:
            self.btn_select_all.setText(tr("btn_select_all"))
            self.btn_select_all.setChecked(False)
        elif checked_count == total:
            self.btn_select_all.setText(tr("btn_deselect_all"))
            self.btn_select_all.setChecked(True)
        else:
            self.btn_select_all.setText(f"☑ {checked_count}/{total}")
            self.btn_select_all.setChecked(False)


    # ═════════════════════════════════════════════════════
    #  辅助方法
    # ═════════════════════════════════════════════════════

    def _set_buttons_enabled(self, enabled: bool):
        """启用/禁用操作按钮"""
        for btn in [self.btn_import, self.btn_add, self.btn_detect,
                     self.btn_collect,
                     self.btn_delete, self.btn_export,
                     self.btn_select_all]:
            btn.setEnabled(enabled)

    def _on_model_reset(self):
        """模型重置后更新列宽、刷新操作按钮、重置按钮状态"""
        self._update_select_all_button()
        QTimer.singleShot(0, self._init_column_widths)

    def _on_model_rows_changed(self, parent, first, last):
        """行插入/删除后刷新操作按钮并更新全选按钮"""
        QTimer.singleShot(0, self._refresh_action_columns)
        QTimer.singleShot(0, self._update_select_all_button)

    def save_config(self):
        """保存配置（供主窗口关闭时调用）"""
        self._save_column_config()

    def is_busy(self) -> bool:
        """是否有任务正在运行（检测/采集）"""
        return self._detect_pending > 0 or bool(self._workers)

    def get_log_text(self) -> str:
        """获取日志文本"""
        return self.log.text_edit.toPlainText()
