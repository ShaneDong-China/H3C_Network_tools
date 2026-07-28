"""
查看结果对话框
- 第一版：预留窗口框架
- 后续显示分析结果、诊断文件内容等
"""
import json
from pathlib import Path
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                                QTabWidget, QWidget, QTextEdit,
                                QDialogButtonBox, QLabel, QTreeWidget,
                                QTreeWidgetItem, QMessageBox, QPushButton)
from PySide6.QtCore import Qt
from utils.i18n import tr, translate_issue_detail, translate_suggestion
from PySide6.QtGui import QFont


class ResultDialog(QDialog):
    """诊断结果查看对话框"""

    def __init__(self, device_ip: str, result_dir: str, parent=None):
        super().__init__(parent)
        self.device_ip = device_ip
        self.result_dir = Path(result_dir) / device_ip

        self.setWindowTitle(f"{tr("result_title")} - {device_ip}")
        self.resize(700, 500)
        self.setModal(True)

        self._setup_ui()
        self._load_data()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # 标题
        title = QLabel(f"<h3>{tr("result_dialog_title")}: {self.device_ip}</h3>")
        layout.addWidget(title)

        # Tab 切换
        self.tabs = QTabWidget()

        # Tab 1: 分析摘要
        self.summary_tab = QWidget()
        self._setup_summary_tab()
        self.tabs.addTab(self.summary_tab, tr("result_tab_summary"))

        # Tab 2: 原始诊断信息
        self.diag_tab = QWidget()
        self._setup_diag_tab()
        self.tabs.addTab(self.diag_tab, tr("result_tab_diag"))

        # Tab 3: 分析结果 (JSON)
        self.analysis_tab = QWidget()
        self._setup_analysis_tab()
        self.tabs.addTab(self.analysis_tab, tr("result_tab_analysis"))

        layout.addWidget(self.tabs)

        # 关闭按钮
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    def _setup_summary_tab(self):
        layout = QVBoxLayout(self.summary_tab)

        # 问题列表树
        self.issue_tree = QTreeWidget()
        self.issue_tree.setHeaderLabels([tr("detail_issues_column_type"), tr("detail_issues_column_severity"), tr("detail_issues_column_detail")])
        self.issue_tree.setColumnWidth(0, 120)
        self.issue_tree.setColumnWidth(1, 100)
        layout.addWidget(QLabel(tr("result_issues_label")))
        layout.addWidget(self.issue_tree)

        # 建议
        layout.addWidget(QLabel(tr("result_suggestions_label")))
        self.suggestion_text = QTextEdit()
        self.suggestion_text.setReadOnly(True)
        self.suggestion_text.setMaximumHeight(100)
        layout.addWidget(self.suggestion_text)

    def _setup_diag_tab(self):
        layout = QVBoxLayout(self.diag_tab)
        self.diag_text = QTextEdit()
        self.diag_text.setReadOnly(True)
        self.diag_text.setFont(QFont("Consolas", 9))
        layout.addWidget(self.diag_text)

    def _setup_analysis_tab(self):
        layout = QVBoxLayout(self.analysis_tab)
        self.analysis_json = QTextEdit()
        self.analysis_json.setReadOnly(True)
        self.analysis_json.setFont(QFont("Consolas", 9))
        layout.addWidget(self.analysis_json)

    def _load_data(self):
        """加载设备结果目录中的数据"""
        analyze_file = self.result_dir / "analyze.json"
        diag_files = list(self.result_dir.glob("diag_*.txt"))

        # 加载分析结果
        if analyze_file.exists():
            try:
                data = json.loads(analyze_file.read_text(encoding="utf-8"))
                self._populate_analysis(data)
            except Exception as e:
                self.analysis_json.setPlainText(f"{tr("result_load_fail")}: {e}")
        else:
            self.analysis_json.setPlainText(tr("result_no_analysis"))
            self.suggestion_text.setPlainText(tr("result_no_analysis"))
            self.issue_tree.addTopLevelItem(
                QTreeWidgetItem([tr("result_hint"), "", tr("result_not_analyzed")]))

        # 加载诊断文本
        if diag_files:
            try:
                text = diag_files[0].read_text(encoding="utf-8", errors="replace")
                lines = text.count("\n")
                self.diag_text.setPlainText(
                    f"{tr("result_file_label")}: {diag_files[0].name}\n"
                    f"{tr("result_size_label")}: {len(text) / 1024:.1f} KB, "
                    f"{lines} {tr("result_lines_label")}\n"
                    + "=" * 50 + "\n\n" + text)
            except Exception as e:
                self.diag_text.setPlainText(f"{tr("result_load_fail")}: {e}")
        else:
            self.diag_text.setPlainText(tr("result_no_diag_file"))

    def _populate_analysis(self, data: dict):
        """填充分析结果"""
        # 状态
        status = data.get("overall_status", "unknown")
        if status == "normal":
            status_text = tr("analysis_status_normal")
        elif status == "warning":
            status_text = tr("analysis_status_warning")
        elif status == "critical":
            status_text = tr("analysis_status_critical")
        else:
            status_text = status

        self.setWindowTitle(f"{tr("result_title")} - {self.device_ip} [{status_text}]")

        # 摘要
        summary = data.get("summary", "")
        self.suggestion_text.setPlainText(summary + "\n\n")

        # 问题列表
        self.issue_tree.clear()
        for issue in data.get("issues", []):
            item = QTreeWidgetItem([
                issue.get("type", tr("detail_na")),
                issue.get("severity", "info"),
                translate_issue_detail(issue.get("detail", "")),
            ])
            # 颜色标记
            sev = issue.get("severity", "")
            if sev == "critical":
                item.setForeground(1, QColor("#CC0000"))
            elif sev == "warning":
                item.setForeground(1, QColor("#FF6600"))
            self.issue_tree.addTopLevelItem(item)

        # 建议
        for suggestion in data.get("suggestions", []):
            self.suggestion_text.append(f"• {translate_suggestion(suggestion)}")

        # JSON 详情
        self.analysis_json.setPlainText(
            json.dumps(data, ensure_ascii=False, indent=2))

    def _show_file_content(self, filepath: Path):
        """在诊断 Tab 中显示文件内容"""
        try:
            text = filepath.read_text(encoding="utf-8", errors="replace")
            self.diag_text.setPlainText(text)
        except Exception as e:
            self.diag_text.setPlainText(f"{tr("result_load_fail")}: {e}")

from PySide6.QtGui import QColor
