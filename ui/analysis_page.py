"""
诊断数据分析页面

布局：
  单区域 → 诊断文件列表（每行嵌入操作按钮：分析/重新分析 + 详情）
"""
import re
import json
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Set

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                                QPushButton, QTableView, QHeaderView,
                                QAbstractItemView, QMenu, QMessageBox,
                                QFileDialog, QLabel)
from PySide6.QtCore import (Qt, QThreadPool, Signal, QModelIndex, QAbstractTableModel)
from PySide6.QtGui import QColor

from core.analysis_db import (init_db, upsert_file_record, get_all_file_records,
                               save_analysis, delete_records)

from utils.i18n import tr

# 设备类型显示映射
DEVICE_TYPE_DISPLAY = {
    "security": "安全设备",
    "switch_router": "路由交换",
    "": "未知",
}

def _device_type_text(raw_type: str) -> str:
    """返回翻译后的设备类型文本"""
    mapping = {
        "security": "device_type_security",
        "switch_router": "device_type_switch_router",
        "": "device_type_unknown",
    }
    key = mapping.get(str(raw_type))
    return tr(key) if key else (str(raw_type) if raw_type else tr("device_type_unknown"))
from workers.analyze_worker import AnalyzeWorker
from ui.analysis_detail_dialog import AnalysisDetailDialog


# ═════════════════════════════════════════════════════
#  文件名解析
# ═════════════════════════════════════════════════════

RE_IP = re.compile(r'\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b')


def parse_diag_filename(filename: str) -> tuple:
    """从诊断文件名解析信息

    格式1: {timestamp}_{hostname}_{ip}_diag.txt
    格式2: diag_{hostname}_{timestamp}[.txt]  (设备自动导出)
    返回 (timestamp, hostname, ip)
    """
    stem = filename.replace("_diag.txt", "").replace("_diag", "")
    if stem.startswith("diag_"):
        stem = stem[5:]
        if stem.endswith(".txt"):
            stem = stem[:-4]
    ip_m = RE_IP.search(stem)
    ip = ip_m.group(0) if ip_m else ""
    if ip:
        rest = stem[:ip_m.start()].rstrip("_")
        parts = rest.split("_", 1)
        timestamp = parts[0] if parts else ""
        hostname = parts[1] if len(parts) > 1 else ip
    else:
        timestamp = ""
        hostname = stem
    return timestamp, hostname, ip


# ═════════════════════════════════════════════════════
#  诊断文件列表模型
# ═════════════════════════════════════════════════════

FILE_COLUMNS = [
    ("seq",         "#",          True,  40),
    ("filename",    "文件名",      True,  260),
    ("hostname",    "设备名称",    True,  130),
    ("device_type", "设备类型",    True,  80),
    ("source",      "来源",       True,  70),
    ("file_size",   "文件大小",   True,  90),
    ("status",      "分析状态",   True,  100),
    ("analyzed_at", "分析时间",   True,  145),
    ("operate",     "操作",       True,  85),
]


class FileTableModel(QAbstractTableModel):
    """诊断文件列表模型"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._files: List[dict] = []

    def set_files(self, files: List[dict]):
        self.beginResetModel()
        self._files = files
        self.endResetModel()

    def get_files(self) -> List[dict]:
        return self._files

    def get_file(self, row: int) -> Optional[dict]:
        if 0 <= row < len(self._files):
            return self._files[row]
        return None

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._files)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(FILE_COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            field = FILE_COLUMNS[section][0]
            return tr(f"file_col_{field}")
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        if row >= len(self._files):
            return None
        field = FILE_COLUMNS[col][0]
        device = self._files[row]

        # 序号列：行号
        if field == "seq":
            if role == Qt.DisplayRole:
                return row + 1
            if role == Qt.TextAlignmentRole:
                return Qt.AlignCenter
            return None

        # 操作列由 setIndexWidget 渲染，data 返回空
        if field == "operate":
            return None

        value = device.get(field, "")

        if role == Qt.DisplayRole:
            if field == "file_size":
                return self._format_size(value)
            if field == "status":
                return self._status_display(str(value), device.get("overall_status", ""))
            if field == "device_type":
                return _device_type_text(str(value))
            return str(value)

        if role == Qt.ToolTipRole and field in ("filename", "hostname"):
            return str(value) if value else None

        if role == Qt.ForegroundRole:
            if field == "status":
                return self._status_color(str(value), device.get("overall_status", ""))
            return None

        if role == Qt.TextAlignmentRole:
            if field in ("source", "file_size", "status", "analyzed_at"):
                return Qt.AlignCenter
            return Qt.AlignLeft | Qt.AlignVCenter

        if role == Qt.ToolTipRole:
            if field == "status":
                return self._tooltip_text(str(value), device.get("overall_status", ""))
            return f"{FILE_COLUMNS[col][1]}: {value}"

        return None

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable

    @staticmethod
    def _format_size(size):
        try:
            s = int(size)
            if s >= 1024 * 1024:
                return f"{s / 1024 / 1024:.1f} MB"
            return f"{s / 1024:.1f} KB"
        except (ValueError, TypeError):
            return ""

    @staticmethod
    def _status_display(status: str, overall: str = "") -> str:
        if status == "pending":
            return tr("analysis_pending")
        elif status == "failed":
            return tr("analysis_failed")
        elif status == "analyzed":
            icons = {"normal": "✅", "warning": "⚠️", "critical": "❌"}
            texts = {
                "normal": tr("analysis_status_normal"),
                "warning": tr("analysis_status_warning"),
                "critical": tr("analysis_status_critical"),
            }
            icon = icons.get(overall, "✅")
            text = texts.get(overall, tr("analysis_status_normal"))
            return f"{icon} {text}"
        return status

    @staticmethod
    def _status_color(status: str, overall: str = "") -> QColor:
        if status == "pending":
            return QColor("#999999")
        elif status == "failed":
            return QColor("#CC0000")
        elif status == "analyzed":
            return {
                "normal": QColor("#00AA00"),
                "warning": QColor("#FF6600"),
                "critical": QColor("#CC0000"),
            }.get(overall, QColor("#00AA00"))
        return QColor("#888888")

    @staticmethod
    def _tooltip_text(status: str, overall: str = "") -> str:
        if status == "pending":
            return tr("analysis_tooltip_pending")
        elif status == "failed":
            return tr("analysis_tooltip_failed")
        elif status == "analyzed":
            status_texts = {
                "normal": tr("analysis_status_normal"),
                "warning": tr("analysis_status_warning"),
                "critical": tr("analysis_status_critical"),
            }
            return f"{tr('analysis_tooltip_analyzed')} — {status_texts.get(overall, tr('analysis_status_normal'))}"
        return status


# ═════════════════════════════════════════════════════
#  操作列按钮组
# ═════════════════════════════════════════════════════

class AnalysisActionWidget(QWidget):
    """操作列按钮组（分析/重新分析 + 详情）

    按钮状态:
      - 未分析: ▶  分析此诊断文件
      - 已分析: 🔄 重新分析此文件
      - 分析中: ⏳ 正在分析中，请稍候 (disabled)
      - 详情:   📋 查看详情
    """

    analyze_clicked = Signal(int)  # row
    detail_clicked = Signal(int)   # row

    BTN_STYLE = """
        QPushButton {
            background-color: transparent;
            border: none; border-radius: 3px;
            font-size: 12px; padding: 0px;
        }
        QPushButton:hover { background-color: #e0e0e0; }
        QPushButton:disabled { color: #bbb; }
    """

    def __init__(self, row: int, analyzed: bool = False,
                 analyzing: bool = False, parent=None):
        super().__init__(parent)
        self.row = row
        self._analyzed = analyzed
        self._analyzing = analyzing
        self._setup_ui()

    def _set_btn_enabled(self, btn: QPushButton, enabled: bool,
                         tooltip: str):
        btn.setEnabled(enabled)
        btn.setToolTip(tooltip)

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(4)

        self.btn_analyze = QPushButton()
        self.btn_analyze.setFixedSize(24, 22)
        self.btn_analyze.setStyleSheet(self.BTN_STYLE)
        self._update_analyze_btn()

        self.btn_detail = QPushButton("ⓘ")
        self.btn_detail.setFixedSize(24, 22)
        self.btn_detail.setStyleSheet(self.BTN_STYLE)
        self._update_detail_btn()

        self.btn_analyze.clicked.connect(
            lambda: self.analyze_clicked.emit(self.row))
        self.btn_detail.clicked.connect(
            lambda: self.detail_clicked.emit(self.row))

        layout.addWidget(self.btn_analyze)
        layout.addWidget(self.btn_detail)

    def _update_analyze_btn(self):
        if self._analyzing:
            self.btn_analyze.setText(tr("action_analyzing"))
            self._set_btn_enabled(self.btn_analyze, False,
                                  tr("action_analyzing_tip"))
        elif self._analyzed:
            self.btn_analyze.setText(tr("action_reanalyze"))
            self._set_btn_enabled(self.btn_analyze, True,
                                  tr("action_reanalyze_tip"))
        else:
            self.btn_analyze.setText(tr("action_analyze"))
            self._set_btn_enabled(self.btn_analyze, True,
                                  tr("action_analyze_tip"))

    def _update_detail_btn(self):
        if self._analyzing:
            self._set_btn_enabled(self.btn_detail, False,
                                  tr("action_detail_tip_disabled_analyzing"))
        elif not self._analyzed:
            self._set_btn_enabled(self.btn_detail, False,
                                  tr("action_detail_tip_disabled"))
        else:
            self._set_btn_enabled(self.btn_detail, True,
                                  tr("action_detail_tip"))

    def set_analyzing(self, analyzing: bool):
        self._analyzing = analyzing
        self._update_analyze_btn()
        self._update_detail_btn()

    def set_analyzed(self, analyzed: bool):
        self._analyzed = analyzed
        self._update_analyze_btn()
        self._update_detail_btn()


# ═════════════════════════════════════════════════════
#  文件扫描
# ═════════════════════════════════════════════════════

def scan_diag_directories() -> list:
    """扫描 data/auto/ 和 data/upload/，返回所有诊断文件列表"""
    seen = set()
    files = []

    for source_dir in ("data/auto", "data/upload"):
        base = Path(source_dir)
        if not base.exists():
            continue
        for pattern in ("*_diag.txt", "diag_*"):
            for f in sorted(base.glob(pattern), reverse=True):
                if not f.is_file():
                    continue
                fpath = str(f.resolve())
                if fpath in seen:
                    continue
                seen.add(fpath)

                timestamp, hostname, ip = parse_diag_filename(f.name)
                files.append({
                    "file_path": fpath,
                    "filename": f.name,
                    "device_ip": ip,
                    "hostname": hostname,
                    "device_type": "",
                    "source": tr("source_auto") if "auto" in source_dir else tr("source_upload"),
                    "file_size": f.stat().st_size,
                    "file_mtime": (
                        datetime.fromtimestamp(f.stat().st_mtime)
                        .strftime("%Y-%m-%d %H:%M:%S")
                    ),
                })
    return files


# ═════════════════════════════════════════════════════
#  分析页面主控件
# ═════════════════════════════════════════════════════

class AnalysisPage(QWidget):
    """诊断数据分析页面"""

    def __init__(self, parent=None):
        super().__init__(parent)
        init_db()

        self.file_model = FileTableModel(self)
        # 正在分析中的文件路径集合（用于防呆 + 按钮状态）
        self._analyzing_paths: Set[str] = set()
        # 保持 Worker 引用，防止 GC 导致信号丢失或崩溃
        self._workers: set = set()

        self._setup_ui()
        self._connect_signals()
        self._refresh_all()

    # ── UI 搭建 ──

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        # ── 工具栏 ──
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self.btn_scan = QPushButton("🔍 扫描")
        self.btn_scan.setToolTip("重新扫描诊断文件目录")
        self.btn_scan.setStyleSheet(self._btn_style())
        toolbar.addWidget(self.btn_scan)

        self.btn_upload = QPushButton("📤 上传文件")
        self.btn_upload.setToolTip("手动上传诊断文件到 data/upload/")
        self.btn_upload.setStyleSheet(self._btn_style())
        toolbar.addWidget(self.btn_upload)

        self.btn_delete = QPushButton("🗑 删除")
        self.btn_delete.setToolTip("删除选中的文件及分析记录（选中行后点击）")
        self.btn_delete.setStyleSheet(self._btn_style())
        toolbar.addWidget(self.btn_delete)

        toolbar.addStretch()

        self.btn_export = QPushButton("📥 导出报告")
        self.btn_export.setToolTip("导出选中行的分析报告（仅已分析文件）")
        self.btn_export.setStyleSheet(self._btn_style())
        toolbar.addWidget(self.btn_export)

        layout.addLayout(toolbar)

        # ── 文件列表 ──
        self._file_list_title = QLabel(tr("file_list_title"))
        self._file_list_title.setStyleSheet("font-weight: bold; color: #555;")
        layout.addWidget(self._file_list_title)

        self.file_table = QTableView()
        self.file_table.setModel(self.file_model)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.verticalHeader().setDefaultSectionSize(28)
        self.file_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.file_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.file_table.setStyleSheet("""
            QTableView { border: 1px solid #ddd; gridline-color: #eee; font-size: 12px; }
            QTableView::item { padding: 2px 6px; }
            QTableView::item:selected { background-color: #0078D4; color: white; }
        """)
        self._init_file_table_columns()
        layout.addWidget(self.file_table, 1)

        # ── 状态提示条 ──
        self._status_label = QLabel("")
        self._status_label.setStyleSheet(
            "color: #666; font-size: 11px; padding: 2px 4px;")
        layout.addWidget(self._status_label)

        self._set_button_texts()

    def _set_button_texts(self):
        """设置/刷新按钮文字和工具提示"""
        self.btn_scan.setText(tr("btn_scan"))
        self.btn_scan.setToolTip(tr("btn_scan_tip"))
        self.btn_upload.setText(tr("btn_upload"))
        self.btn_upload.setToolTip(tr("btn_upload_tip"))
        self.btn_delete.setText(tr("btn_delete_file"))
        self.btn_delete.setToolTip(tr("btn_delete_file_tip"))
        self.btn_export.setText(tr("btn_export_report"))
        self.btn_export.setToolTip(tr("btn_export_report_tip"))
        self._file_list_title.setText(tr("file_list_title"))

        # 统一工具栏按钮大小
        for _btn in [self.btn_scan, self.btn_upload, self.btn_delete,
                      self.btn_export]:
            _btn.setFixedSize(100, 25)

    def _btn_style(self):
        return """
            QPushButton {
                background-color: #f0f0f0; color: #333;
                border: 1px solid #d0d0d0; padding: 4px 14px;
                border-radius: 4px; font-size: 12px;
            }
            QPushButton:hover { background-color: #e0e0e0; }
            QPushButton:disabled { background-color: #f5f5f5; color: #bbb; }
        """

    def _init_file_table_columns(self):
        header = self.file_table.horizontalHeader()
        for col in range(len(FILE_COLUMNS)):
            field, name, visible, width = FILE_COLUMNS[col]
            if field == "filename":
                # 文件名列自动拉伸填满剩余空间（独占 stretch，不让 hostname 分走一半）
                header.setSectionResizeMode(col, QHeaderView.Stretch)
            elif field in ("seq", "hostname", "analyzed_at", "operate"):
                header.setSectionResizeMode(col, QHeaderView.Fixed)
            else:
                header.setSectionResizeMode(col, QHeaderView.Interactive)
            header.resizeSection(col, width)

    def _connect_signals(self):
        self.btn_scan.clicked.connect(self._on_scan)
        self.btn_upload.clicked.connect(self._on_upload)
        self.btn_delete.clicked.connect(self._on_delete)
        self.btn_export.clicked.connect(self._on_export_report)
        self.file_table.customContextMenuRequested.connect(
            self._on_file_context_menu)
        self.file_model.modelReset.connect(self._refresh_action_widgets)
        self.file_model.rowsInserted.connect(
            lambda *a: self._refresh_action_widgets())

        self.thread_pool = QThreadPool.globalInstance()

    # ── 操作列按钮管理 ──

    def _refresh_action_widgets(self):
        """在操作列嵌入 AnalysisActionWidget"""
        op_col = len(FILE_COLUMNS) - 1  # 最后一列

        # 先清理旧 widget
        for row in range(self.file_model.rowCount()):
            idx = self.file_model.index(row, op_col)
            self.file_table.setIndexWidget(idx, None)

        # 再创建新 widget
        for row in range(self.file_model.rowCount()):
            f = self.file_model.get_file(row)
            if not f:
                continue
            is_analyzed = f.get("status") == "analyzed"
            is_analyzing = f["file_path"] in self._analyzing_paths
            w = AnalysisActionWidget(
                row, analyzed=is_analyzed, analyzing=is_analyzing)
            w.analyze_clicked.connect(self._on_analyze_row)
            w.detail_clicked.connect(self._on_detail_row)
            idx = self.file_model.index(row, op_col)
            self.file_table.setIndexWidget(idx, w)

    # ═════════════════════════════════════════════════
    #  文件列表操作
    # ═════════════════════════════════════════════════

    def _on_scan(self):
        """扫描目录，刷新文件列表，并弹窗提示结果"""
        before = self.file_model.rowCount()
        self._refresh_all()
        after = self.file_model.rowCount()
        new_count = after - before
        parts = [tr("scan_result", after)]
        if new_count > 0:
            parts.append(tr("scan_new", new_count))
        elif new_count < 0:
            parts.append(tr("scan_reduced", -new_count))
        QMessageBox.information(self, tr("scan_result_title"), " ".join(parts))

    def _on_upload(self):
        """上传诊断文件，重复时提示是否覆盖"""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择诊断文件", "",
            "诊断文件 (*_diag.txt *.txt);;所有文件 (*)")
        if not paths:
            return

        upload_dir = Path("data/upload")
        upload_dir.mkdir(parents=True, exist_ok=True)

        overwrite_all = False
        skip_all = False
        count = 0

        for src in paths:
            src_path = Path(src)
            dst = upload_dir / src_path.name

            if dst.exists() and not overwrite_all and not skip_all:
                ret = QMessageBox.question(
                    self, tr("msg_upload_exists"),
                    f"文件已存在:\n{dst.name}\n\n是否覆盖？",
                    QMessageBox.Yes | QMessageBox.YesToAll
                    | QMessageBox.No | QMessageBox.NoToAll)
                if ret == QMessageBox.NoToAll:
                    skip_all = True
                    continue
                elif ret == QMessageBox.YesToAll:
                    overwrite_all = True
                elif ret == QMessageBox.No:
                    continue

            try:
                dst.write_bytes(src_path.read_bytes())
                count += 1
            except Exception as e:
                QMessageBox.warning(self, tr("msg_upload_fail"), f"{src_path.name}: {e}")

        if count > 0:
            self._refresh_all()

    def _on_delete(self):
        """删除选中的文件（基于行选中，非多选复选框）"""
        selection = self.file_table.selectionModel().selectedRows()
        if not selection:
            QMessageBox.information(
                self, tr("result_hint"), tr("msg_delete_no_selection_file"))
            return

        files = []
        for idx in selection:
            f = self.file_model.get_file(idx.row())
            if f:
                files.append(f)

        if not files:
            return

        # 检查是否有正在分析的文件
        running = [f for f in files if f["file_path"] in self._analyzing_paths]
        if running:
            QMessageBox.warning(
                self, tr("msg_delete_cannot"),
                tr("msg_delete_analyzing", len(running)))
            return

        confirm = QMessageBox.question(
            self, "确认删除",
            f"确定删除 {len(files)} 个文件及其分析记录？\n（物理文件将被删除）",
            QMessageBox.Yes | QMessageBox.No)
        if confirm != QMessageBox.Yes:
            return

        file_paths = []
        for f in files:
            file_paths.append(f["file_path"])
            try:
                Path(f["file_path"]).unlink(missing_ok=True)
            except Exception:
                pass

        delete_records(file_paths)
        self._refresh_all()

    def _delete_single(self, row: int):
        """右键菜单删除单个文件"""
        f = self.file_model.get_file(row)
        if not f:
            return
        if f["file_path"] in self._analyzing_paths:
            QMessageBox.warning(self, tr("msg_delete_cannot"), tr("msg_delete_single_analyzing"))
            return
        confirm = QMessageBox.question(
            self, "确认删除",
            f"确定删除该文件及其分析记录？\n{f['filename']}",
            QMessageBox.Yes | QMessageBox.No)
        if confirm != QMessageBox.Yes:
            return
        try:
            Path(f["file_path"]).unlink(missing_ok=True)
        except Exception:
            pass
        delete_records([f["file_path"]])
        self._refresh_all()

    def _on_file_context_menu(self, pos):
        """文件列表右键菜单"""
        index = self.file_table.indexAt(pos)
        if not index or not index.isValid():
            return
        row = index.row()
        f = self.file_model.get_file(row)
        if not f:
            return

        is_analyzing = f["file_path"] in self._analyzing_paths
        is_analyzed = f.get("status") == "analyzed"

        menu = QMenu()
        action_analyze = menu.addAction(
            "📊 分析此文件", lambda: self._on_analyze_row(row))
        if is_analyzing:
            action_analyze.setEnabled(False)
        if is_analyzed:
            menu.addAction(tr("menu_view_detail"), lambda: self._on_detail_row(row))
        menu.addSeparator()
        menu.addAction(tr("menu_delete"), lambda: self._delete_single(row))
        menu.exec(self.file_table.viewport().mapToGlobal(pos))

    # ═════════════════════════════════════════════════
    #  分析操作
    # ═════════════════════════════════════════════════

    def _on_analyze_row(self, row: int):
        """按行分析单个文件"""
        f = self.file_model.get_file(row)
        if not f:
            return

        file_path = f["file_path"]
        if file_path in self._analyzing_paths:
            return  # 防呆

        self._analyzing_paths.add(file_path)
        self._update_row_widget(row)

        worker = AnalyzeWorker(
            device_ip=f.get("device_ip", ""),
            diag_file_path=file_path,
        )
        # device_result 信号: (ip, result) → 我们只关心 result
        worker.signals.device_result.connect(
            lambda ip, r, fp=file_path: self._on_analyze_result(fp, r))
        # finished 信号: Signal(object) 带参数，用 *args 吸收掉，
        # 避免信号参数覆盖 fp 的默认值
        worker.signals.finished.connect(
            lambda *args, fp=file_path: self._on_analyze_one_finished(fp))
        worker.signals.error.connect(
            lambda msg: print(f"分析出错: {msg}"))

        # 保持 Worker 引用防止 GC（collect_page 同款模式）
        self._workers.add(worker)
        worker.signals.finished.connect(
            lambda *args, w=worker: self._workers.discard(w))

        self.thread_pool.start(worker)

    def _on_analyze_result(self, file_path: str, result: dict):
        """单台分析结果返回"""
        result["file_path"] = file_path

        # ── 自动导出配置文件到 data/config_backup/ ──
        config_text = result.get("raw_sections", {}).get("config", "")
        if config_text:
            backup_dir = Path("data/config_backup")
            backup_dir.mkdir(parents=True, exist_ok=True)
            # 与诊断文件同名，仅将 _diag 替换为 _config
            diag_path = Path(file_path)
            config_filename = diag_path.name.replace("_diag.txt", "_config.txt")
            if config_filename == diag_path.name:
                config_filename = diag_path.stem + "_config.txt"
            out_path = backup_dir / config_filename
            # 去除空白行后写入
            cleaned = "\n".join(
                l.rstrip("\r") for l in config_text.split("\n")
                if l.strip()
            )
            out_path.write_text(cleaned, encoding="utf-8")
            result["config_backup_path"] = str(out_path)

        save_analysis(file_path, result)

    def _on_analyze_one_finished(self, file_path: str):
        """单台分析完成"""
        self._analyzing_paths.discard(file_path)
        self._refresh_all()

    def _update_row_widget(self, row: int):
        """更新指定行操作列按钮状态"""
        op_col = len(FILE_COLUMNS) - 1
        idx = self.file_model.index(row, op_col)
        w = self.file_table.indexWidget(idx)
        if w and isinstance(w, AnalysisActionWidget):
            f = self.file_model.get_file(row)
            if f:
                w.set_analyzing(f["file_path"] in self._analyzing_paths)
                w.set_analyzed(f.get("status") == "analyzed")

    def _on_detail_row(self, row: int):
        """按行打开分析详情对话框"""
        f = self.file_model.get_file(row)
        if not f:
            return

        from core.analysis_db import get_file_record
        db_rec = get_file_record(f["file_path"])
        result_json = db_rec.get("result_json", "{}") if db_rec else "{}"
        try:
            result_data = json.loads(result_json)
        except (json.JSONDecodeError, TypeError):
            result_data = {}

        record = {
            "file_path": f["file_path"],
            "filename": f["filename"],
            "device_ip": f["device_ip"],
            "hostname": f["hostname"],
            "analyzed_at": f.get("analyzed_at", ""),
        }
        dialog = AnalysisDetailDialog(record, result_data, self)
        dialog.exec()

    # ═════════════════════════════════════════════════
    #  导出报告
    # ═════════════════════════════════════════════════

    def _on_export_report(self):
        """导出分析报告（Markdown 格式），基于文件行选中"""
        selection = self.file_table.selectionModel().selectedRows()
        if not selection:
            QMessageBox.information(
                self, tr("result_hint"), tr("msg_export_no_selection_file"))
            return

        files = []
        for idx in selection:
            f = self.file_model.get_file(idx.row())
            if f and f.get("status") == "analyzed":
                files.append(f)

        if not files:
            QMessageBox.information(
                self, tr("result_hint"), tr("msg_export_no_analyzed"))
            return

        save_dir = QFileDialog.getExistingDirectory(self, tr("msg_export_select_dir"))
        if not save_dir:
            return

        count = 0
        for f in files:
            from core.analysis_db import get_file_record
            db_rec = get_file_record(f["file_path"])
            if not db_rec:
                continue
            try:
                result_data = json.loads(db_rec.get("result_json", "{}"))
            except (json.JSONDecodeError, TypeError):
                continue

            record = {
                "file_path": f["file_path"],
                "filename": f["filename"],
                "device_ip": f["device_ip"],
                "hostname": f["hostname"],
                "analyzed_at": f.get("analyzed_at", ""),
            }
            md = self._render_markdown(record, result_data)
            ip = f.get("device_ip", "unknown")
            ts = f.get("analyzed_at", "").replace(":", "-").replace(" ", "_")
            out_path = Path(save_dir) / f"analysis_report_{ip}_{ts}.md"
            out_path.write_text(md, encoding="utf-8")
            count += 1

        if count > 0:
            QMessageBox.information(
                self, tr("msg_export_done"), tr("msg_export_report_done", count, save_dir))

    def _render_markdown(self, record: dict, data: dict) -> str:
        """渲染分析报告为 Markdown"""
        lines = []
        lines.append(f"# 诊断分析报告\n")
        lines.append(f"- **设备IP**: {record.get('device_ip', '')}")
        lines.append(f"- **设备名**: {record.get('hostname', '')}")
        lines.append(f"- **分析时间**: {record.get('analyzed_at', '')}")
        lines.append(f"- **诊断文件**: {record.get('filename', '')}")
        lines.append("")

        bi = data.get("basic_info", {})
        lines.append("## 基本信息\n")
        lines.append(f"- **设备名称**: {bi.get('hostname', '')}")
        dtype_raw = bi.get("device_type", "")
        lines.append(f"- **设备类型**: {DEVICE_TYPE_DISPLAY.get(dtype_raw, dtype_raw)}")
        lines.append(f"- **设备型号**: {bi.get('model', '')}")
        lines.append(f"- **系统版本**: {bi.get('version', '')}")
        serials = bi.get("serials", [])
        if len(serials) > 1:
            serial_text = "; ".join(
                f"Chassis {s['chassis']}: {s['serial']}" for s in serials)
            lines.append(f"- **序列号**: {serial_text}")
        else:
            lines.append(f"- **序列号**: {bi.get('serial', '')}")
        lines.append(f"- **系统时间**: {bi.get('clock_time', '')}")
        lines.append(f"- **时区**: {bi.get('timezone', '')}")
        lines.append(f"- **运行时长**: {bi.get('uptime', '')}")
        lines.append("")

        hw = data.get("hardware", {})
        lines.append("## 硬件状态\n")
        for k, v in hw.items():
            if v:
                lines.append(f"- **{k}**: {v}")
        lines.append("")

        st = data.get("stack", {})
        if st.get("stacked"):
            lines.append("## 堆叠信息\n")
            lines.append(f"- **角色**: {st.get('role', '')}")
            lines.append(f"- **成员数**: {st.get('member_count', 0)}")
            lines.append(f"- **成员**: {', '.join(st.get('members', []))}")
            lines.append(f"- **MAD状态**: {st.get('mad_status', '')}")

            port_cfg = st.get("port_config", [])
            if port_cfg:
                lines.append("\n### IRF 端口配置\n")
                lines.append("```")
                lines.append("MemberID NewID    IRF-Port1                     IRF-Port2")
                for p in port_cfg:
                    p1_str = ", ".join(p["ports"].get("IRF-Port1", []))
                    p2_str = ", ".join(p["ports"].get("IRF-Port2", []))
                    lines.append(f" {p['member']:<7} {p['newid']:<8} {p1_str:<29} {p2_str}")
                lines.append("```")

            lines.append("")

        aggs = data.get("aggregation", [])
        if aggs:
            l2_aggs = [a for a in aggs if "bridge" in a["interface"].lower()]
            l3_aggs = [a for a in aggs if "route" in a["interface"].lower()]

            lines.append("## 聚合端口\n")

            if l2_aggs:
                lines.append("### 二层接口聚合\n")
                lines.append("| 聚合组ID | 描述 | 聚合模式 | 成员端口 |")
                lines.append("|----------|------|----------|----------|")
                for a in l2_aggs:
                    members = ", ".join(a.get("members", []))
                    lines.append(f"| {a['interface']} | {a.get('description', '')} | {a.get('type', '')} | {members} |")
                lines.append("")

            if l3_aggs:
                lines.append("### 三层接口聚合\n")
                lines.append("| 聚合组ID | 描述 | 聚合模式 | 成员端口 |")
                lines.append("|----------|------|----------|----------|")
                for a in l3_aggs:
                    members = ", ".join(a.get("members", []))
                    lines.append(f"| {a['interface']} | {a.get('description', '')} | {a.get('type', '')} | {members} |")
                lines.append("")

        issues = data.get("issues", [])
        if issues:
            lines.append("## 发现的问题\n")
            for iss in issues:
                lines.append(
                    f"- [{iss.get('severity', 'info').upper()}] "
                    f"{iss.get('detail', '')}")
            lines.append("")

        suggestions = data.get("suggestions", [])
        if suggestions:
            lines.append("## 整改建议\n")
            for s in suggestions:
                lines.append(f"- {s}")
            lines.append("")

        logs = data.get("logs", {})
        if logs.get("total_entries", 0) > 0:
            lines.append(f"## 日志摘要（共 {logs['total_entries']} 条）\n")
            lines.append(f"- 严重告警: {logs.get('critical_count', 0)}")
            lines.append(f"- 错误: {logs.get('error_count', 0)}")
            lines.append(f"- 警告: {logs.get('warning_count', 0)}")
            recent = logs.get("recent_logs", [])
            if recent:
                lines.append("\n### 最近日志\n")
                for log_entry in recent[-10:]:
                    icon_map = {
                        "critical": "❌", "error": "⚠️",
                        "warning": "⚡", "info": "ℹ️",
                    }
                    lines.append(
                        f"- {icon_map.get(log_entry.get('level', 'info'), 'ℹ️')} "
                        f"{log_entry.get('text', '')}")
            lines.append("")

        return "\n".join(lines)

    # ═════════════════════════════════════════════════
    #  刷新
    # ═════════════════════════════════════════════════

    def _refresh_all(self):
        """全量刷新"""
        self._refresh_files()

    def _refresh_files(self):
        """扫描目录 + 合并 DB 状态 → 刷新文件列表"""
        scanned = scan_diag_directories()
        db_records = {r["file_path"]: r for r in get_all_file_records()}

        merged = []
        for f in scanned:
            fp = f["file_path"]
            db_r = db_records.get(fp)
            if db_r:
                f["status"] = db_r.get("status", "pending")
                f["analyzed_at"] = db_r.get("analyzed_at", "")
                # 从 result_json 提取真实设备名 + 总体状态
                result_json = db_r.get("result_json", "")
                if result_json:
                    try:
                        result_data = json.loads(result_json)
                        f["overall_status"] = result_data.get(
                            "overall_status", "")
                        # 覆盖为诊断文件中真实的 sysname
                        real_hostname = result_data.get(
                            "basic_info", {}).get("hostname", "")
                        if real_hostname:
                            f["hostname"] = real_hostname
                        # 提取设备类型
                        f["device_type"] = result_data.get("device_type", "")
                    except (json.JSONDecodeError, TypeError):
                        f["overall_status"] = ""
                else:
                    f["overall_status"] = ""
            else:
                f["status"] = "pending"
                f["analyzed_at"] = ""
                f["overall_status"] = ""
                upsert_file_record(
                    file_path=fp,
                    device_ip=f["device_ip"],
                    hostname=f["hostname"],
                    source=f["source"],
                    file_size=f["file_size"],
                    file_mtime=f.get("file_mtime", ""),
                )
            merged.append(f)

        self.file_model.set_files(merged)
        self._init_file_table_columns()

    def save_config(self):
        """保存配置（供主窗口关闭时调用）"""
        pass

    def is_busy(self) -> bool:
        """是否有分析任务正在运行"""
        return bool(self._analyzing_paths) or bool(self._workers)
