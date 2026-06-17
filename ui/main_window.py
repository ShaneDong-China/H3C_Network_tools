"""
主窗口
- QMainWindow + QTabWidget
- 诊断信息采集（主页面）
- 开局配置（预留空白页面）
- 诊断数据分析（预留空白页面）
- 右上角「关于」按钮 + 中/英语言切换
"""
import json
from pathlib import Path
from datetime import datetime

from PySide6.QtWidgets import (QMainWindow, QTabWidget, QWidget,
                                QVBoxLayout, QHBoxLayout, QStatusBar,
                                QLabel, QPushButton, QDialog, QFrame,
                                QMessageBox, QRadioButton, QButtonGroup,
                                QDialogButtonBox)
from PySide6.QtCore import Qt, QTimer, QByteArray, QProcess
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

from ui.collect_page import CollectPage
from ui.analysis_page import AnalysisPage

from utils.i18n import (tr, get_language, init_language,
                         save_language_config)


class MainWindow(QMainWindow):
    """主窗口"""

    def __init__(self):
        super().__init__()
        self._config_dir = Path("config")
        self._config_dir.mkdir(parents=True, exist_ok=True)

        # 初始化语言（从配置加载上次保存的语言）
        init_language(self._config_dir)

        self.setWindowTitle(tr("app_title"))
        self.resize(1200, 800)
        self.setMinimumSize(900, 600)

        self._setup_ui()
        self._load_window_state()

    def _setup_ui(self):
        """构建 UI"""
        # ── 中央容器 ──
        central = QWidget()
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Tab 控件 ──
        self.tabs = QTabWidget()
        self.tabs.setFont(QFont("Microsoft YaHei", 10))
        self.tabs.setStyleSheet("""
            QTabWidget::pane { border: 1px solid #ddd; }
            QTabBar::tab {
                min-height: 25px;
                max-height: 25px;
                padding: 4px 14px;
                font-size: 12px;
            }
        """)

        # Tab 1: 诊断信息采集
        self.collect_page = CollectPage()
        self.tabs.addTab(self.collect_page, tr("tab_collect"))

        # Tab 2: 诊断数据分析
        self.analysis_page = AnalysisPage()
        self.tabs.addTab(self.analysis_page, tr("tab_analysis"))

        # Tab 切换时调整状态
        self.tabs.currentChanged.connect(self._on_tab_changed)

        main_layout.addWidget(self.tabs, 1)

        self.setCentralWidget(central)

        # ── 右上角按钮组（语言设置 + 关于） ──
        corner = QWidget()
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(0, 0, 8, 0)
        corner_layout.setSpacing(6)

        # 语言设置按钮
        self.btn_lang = QPushButton("Language")
        self.btn_lang.setFixedSize(80, 25)
        self.btn_lang.setCursor(Qt.PointingHandCursor)
        self.btn_lang.setStyleSheet("""
            QPushButton {
                background-color: #e8e8e8;
                color: #555;
                border: 1px solid #ccc;
                border-radius: 4px;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background-color: #d8d8d8;
                color: #000;
                border: 1px solid #0078D4;
            }
            QPushButton:pressed {
                background-color: #c8c8c8;
            }
        """)
        self.btn_lang.clicked.connect(self._show_language_settings)
        corner_layout.addWidget(self.btn_lang)

        # 关于按钮
        self.btn_about = QPushButton(tr("about_btn"))
        self.btn_about.setFixedSize(80, 25)
        self.btn_about.setCursor(Qt.PointingHandCursor)
        self.btn_about.setStyleSheet("""
            QPushButton {
                background-color: #e8e8e8;
                color: #555;
                border: 1px solid #ccc;
                border-radius: 4px;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background-color: #d8d8d8;
                color: #000;
                border: 1px solid #0078D4;
            }
            QPushButton:pressed {
                background-color: #c8c8c8;
            }
        """)
        self.btn_about.clicked.connect(self._show_about)
        corner_layout.addWidget(self.btn_about)

        self.tabs.setCornerWidget(corner, Qt.TopRightCorner)

        # 状态栏
        self.status_bar = QStatusBar()
        self.status_bar.setStyleSheet("""
            QStatusBar {
                border-top: 1px solid #ddd;
                font-size: 11px;
                color: #666;
            }
        """)
        self.setStatusBar(self.status_bar)

        # 定时器：定期刷新状态栏时钟
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_status_bar)
        self._timer.start(1000)

        self._update_status_bar()

    # ── 语言设置 ──

    def _show_language_settings(self):
        """打开语言设置对话框"""
        dialog = QDialog(self)
        dialog.setWindowTitle(tr("lang_settings_title"))
        dialog.setFixedSize(320, 200)
        dialog.setStyleSheet("""
            QDialog { background-color: #fafafa; }
            QRadioButton { font-size: 12px; padding: 6px; }
        """)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        # 提示文字
        prompt = QLabel(tr("lang_settings_prompt"))
        prompt.setFont(QFont("Microsoft YaHei", 10))
        layout.addWidget(prompt)

        # 单选按钮
        group = QButtonGroup(dialog)
        rb_zh = QRadioButton(tr("lang_zh"))
        rb_en = QRadioButton(tr("lang_en"))
        current = get_language()
        rb_zh.setChecked(current == "zh")
        rb_en.setChecked(current == "en")
        group.addButton(rb_zh)
        group.addButton(rb_en)
        layout.addWidget(rb_zh)
        layout.addWidget(rb_en)

        # 重启提示
        hint = QLabel(tr("lang_restart_hint"))
        hint.setFont(QFont("Microsoft YaHei", 8))
        hint.setStyleSheet("color: #888;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addStretch()

        # 按钮
        btn_box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(
            lambda: self._on_language_confirmed(dialog, rb_zh.isChecked()))
        btn_box.rejected.connect(dialog.reject)
        layout.addWidget(btn_box)

        dialog.exec()

    def _on_language_confirmed(self, dialog, is_zh: bool):
        """语言确认后的处理"""
        new_lang = "zh" if is_zh else "en"
        if new_lang == get_language():
            dialog.accept()
            return

        # 检查是否有任务在运行
        if self.collect_page.is_busy() or self.analysis_page.is_busy():
            QMessageBox.warning(
                self, tr("lang_busy_title"), tr("lang_busy_msg"))
            return

        # 保存配置并重启
        save_language_config(new_lang, self._config_dir)
        dialog.accept()
        self._restart_app()

    def _restart_app(self):
        """重启当前程序"""
        import sys
        try:
            self.collect_page.save_config()
            self._save_window_state()
        except Exception:
            pass
        QProcess.startDetached(sys.executable, sys.argv)
        QApplication.quit()

    # ── 状态栏 ──

    def _update_status_bar(self):
        """更新状态栏信息"""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.status_bar.showMessage(f"{tr('status_ready')}  |  {now}")

    # ── 关于对话框 ──

    def _show_about(self):
        """显示关于对话框"""
        ver_file = self._config_dir / "version.json"
        ver_info = {}
        if ver_file.exists():
            try:
                ver_info = json.loads(ver_file.read_text(encoding="utf-8"))
            except Exception:
                pass

        dialog = QDialog(self)
        dialog.setWindowTitle(tr("about_title"))
        dialog.setFixedSize(380, 260)
        dialog.setStyleSheet("""
            QDialog {
                background-color: #fafafa;
            }
        """)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)

        # 标题
        title = QLabel("H3C 网络设备批量诊断采集分析工具")
        title.setFont(QFont("Microsoft YaHei", 12, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        layout.addWidget(title)

        # 分隔线
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: #ddd;")
        layout.addWidget(line)

        version = ver_info.get("version", tr("about_unknown"))
        release_date = ver_info.get("release_date", tr("about_unknown"))
        developer = ver_info.get("developer", tr("about_unknown"))

        info_text = (
            f"{tr('about_version')}: {version}\n"
            f"{tr('about_release_date')}: {release_date}\n"
            f"{tr('about_developer')}: {developer}"
        )
        info_label = QLabel(info_text)
        info_label.setFont(QFont("Microsoft YaHei", 9))
        info_label.setAlignment(Qt.AlignCenter)
        info_label.setStyleSheet("color: #555; line-height: 1.6;")
        layout.addWidget(info_label)

        owner = ver_info.get("github_owner", "")
        repo = ver_info.get("github_repo", "")
        if owner and repo:
            gh_label = QLabel(f"{tr('about_github')}: {owner}/{repo}")
            gh_label.setFont(QFont("Microsoft YaHei", 8))
            gh_label.setAlignment(Qt.AlignCenter)
            gh_label.setStyleSheet("color: #888;")
            layout.addWidget(gh_label)

        layout.addStretch()

        btn_close = QPushButton(tr("about_close"))
        btn_close.setFixedSize(80, 28)
        btn_close.setStyleSheet("""
            QPushButton {
                background-color: #0078D4;
                color: white;
                border: none;
                border-radius: 4px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #1A8CE8;
            }
            QPushButton:pressed {
                background-color: #005A9E;
            }
        """)
        btn_close.clicked.connect(dialog.accept)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.addWidget(btn_close)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        dialog.exec()

    # ── Tab 切换 ──

    def _on_tab_changed(self, index: int):
        """Tab 切换"""
        status_map = {
            0: tr("status_collect"),
            1: tr("status_analysis"),
        }
        self.status_bar.showMessage(status_map.get(index, ""))
        QTimer.singleShot(3000, self._update_status_bar)

    # ── 窗口关闭保存 ──

    def closeEvent(self, event):
        """关闭窗口——保存配置"""
        try:
            self.collect_page.save_config()
            self._save_window_state()
        except Exception as e:
            print(f"保存配置失败: {e}")
        event.accept()

    def _save_window_state(self):
        """保存窗口状态"""
        config = {
            "geometry": self.saveGeometry().toBase64().data().decode(),
            "state": self.saveState().toBase64().data().decode(),
            "save_time": datetime.now().isoformat(),
        }
        try:
            cfg_file = self._config_dir / "window_config.json"
            cfg_file.write_text(
                json.dumps(config, ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception:
            pass

    def _load_window_state(self):
        """加载窗口状态"""
        cfg_file = self._config_dir / "window_config.json"
        if not cfg_file.exists():
            return
        try:
            config = json.loads(cfg_file.read_text(encoding="utf-8"))
            geo = QByteArray.fromBase64(config.get("geometry", "").encode())
            if geo:
                self.restoreGeometry(geo)
            state = QByteArray.fromBase64(config.get("state", "").encode())
            if state:
                self.restoreState(state)
        except Exception:
            pass
