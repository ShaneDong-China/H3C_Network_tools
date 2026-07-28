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
from ui.command_page import CommandPage

from utils.i18n import (tr, get_language, init_language,
                         save_language_config)
from core.update_manager import UpdateManager


class MainWindow(QMainWindow):
    """主窗口"""

    def __init__(self):
        super().__init__()
        self._config_dir = Path("config")
        self._config_dir.mkdir(parents=True, exist_ok=True)

        # 初始化语言（从配置加载上次保存的语言）
        init_language(self._config_dir)

        self.setWindowTitle(tr("app_title"))
        # 按屏幕比例设置窗口大小，适配不同分辨率
        _screen = QApplication.primaryScreen().geometry()
        self.resize(int(_screen.width() * 0.75), int(_screen.height() * 0.82))
        self.setMinimumSize(int(_screen.width() * 0.5), int(_screen.height() * 0.55))

        self._setup_ui()
        self._load_window_state()

        # ── 更新管理器 ──
        self._update_mgr = UpdateManager(self)
        self._update_mgr.update_available.connect(self._on_update_available)
        self._update_mgr.up_to_date.connect(self._on_up_to_date)
        self._update_mgr.version_check_error.connect(self._on_version_check_error)
        self._update_mgr.download_progress.connect(self._on_download_progress)
        self._update_mgr.download_error.connect(self._on_download_error)
        self._update_mgr.update_ready.connect(self._on_update_ready)
        self._pending_update = None
        self._is_up_to_date = False     # 已是最新状态
        self._is_updating = False       # 正在下载/更新中，防止重复点击

        # 启动 2 秒后后台检查版本
        QTimer.singleShot(2000, self._check_update_startup)

        # 忙态轮询（每秒检查采集/分析任务状态，更新按钮启用状态）
        self._busy_timer = QTimer(self)
        self._busy_timer.timeout.connect(self._update_button_state)
        self._busy_timer.start(1000)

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

        # Tab 3: 命令生成工具
        self.command_page = CommandPage()
        self.tabs.addTab(self.command_page, tr("tab_command"))

        # Tab 切换时调整状态
        self.tabs.currentChanged.connect(self._on_tab_changed)

        main_layout.addWidget(self.tabs, 1)

        self.setCentralWidget(central)

        # ── 右上角按钮组（更新 + 语言设置 + 关于） ──
        corner = QWidget()
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(0, 0, 8, 0)
        corner_layout.setSpacing(6)

        # 更新按钮
        self.btn_update = QPushButton(tr("update_check"))
        self.btn_update.setFixedSize(130, 25)
        self.btn_update.setCursor(Qt.PointingHandCursor)
        self.btn_update.setEnabled(False)
        self.btn_update.setStyleSheet("""
            QPushButton {
                background-color: #e8e8e8;
                color: #999;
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
            QPushButton:disabled {
                color: #bbb;
            }
        """)
        self.btn_update.clicked.connect(self._on_update_clicked)
        corner_layout.addWidget(self.btn_update)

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
        if self.collect_page.is_busy() or self.analysis_page.is_busy() or self.command_page.is_busy():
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
        import os
        try:
            self.collect_page.save_config()
            self._save_window_state()
        except Exception:
            pass

        # 确定可执行文件路径（兼容编译模式和脚本模式）
        prog = sys.executable
        args = []

        if getattr(sys, '__compiled__', False):
            # Nuitka 编译模式：直接运行 exe
            prog = sys.executable
        elif (sys.executable
              and sys.executable.lower().endswith('.exe')
              and 'python' not in os.path.basename(sys.executable).lower()):
            # 可能是编译 exe（sys.executable 未正确标记 __compiled__）
            prog = sys.executable
        elif sys.argv and sys.argv[0].lower().endswith('.py'):
            # 脚本模式：python.exe + 脚本路径
            prog = sys.executable
            args = [os.path.abspath(sys.argv[0])]
        else:
            # 兜底：用 argv[0]（可能是 exe 路径）
            prog = os.path.abspath(sys.argv[0]) if sys.argv else sys.executable

        QProcess.startDetached(prog, args)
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
        title = QLabel(tr("app_title"))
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

        gh_owner = ver_info.get("github_owner", "")
        gh_repo = ver_info.get("github_repo", "")
        if gh_owner and gh_repo:
            gh_label = QLabel(f"GitHub: {gh_owner}/{gh_repo}")
            gh_label.setFont(QFont("Microsoft YaHei", 8))
            gh_label.setAlignment(Qt.AlignCenter)
            gh_label.setStyleSheet("color: #888;")
            layout.addWidget(gh_label)

        gi_owner = ver_info.get("gitee_owner", "")
        gi_repo = ver_info.get("gitee_repo", "")
        if gi_owner and gi_repo:
            gi_label = QLabel(f"Gitee: {gi_owner}/{gi_repo}")
            gi_label.setFont(QFont("Microsoft YaHei", 8))
            gi_label.setAlignment(Qt.AlignCenter)
            gi_label.setStyleSheet("color: #888;")
            layout.addWidget(gi_label)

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
            2: tr("tab_command"),
        }
        self.status_bar.showMessage(status_map.get(index, ""))
        QTimer.singleShot(3000, self._update_status_bar)

    # ── 更新流程 ──

    def _check_update_startup(self):
        """启动后延迟执行版本检查"""
        ver_file = self._config_dir / "version.json"
        try:
            if ver_file.exists():
                cfg = json.loads(ver_file.read_text(encoding="utf-8"))
                owner = cfg.get("github_owner", "")
                repo = cfg.get("github_repo", "")
                if owner and repo:
                    self._update_mgr.check_for_updates()
        except Exception:
            pass

    def _on_update_available(self, info: dict):
        """发现新版本 — 显示红点按钮"""
        self._pending_update = info
        version = info.get("version", "")
        self.btn_update.setText(f"● {tr('update_available')} v{version}")
        self.btn_update.setEnabled(True)
        # 红色高亮样式
        self.btn_update.setStyleSheet("""
            QPushButton {
                background-color: #fff0f0;
                color: #d32f2f;
                border: 1px solid #ffcdd2;
                border-radius: 4px;
                font-size: 11px;
                padding: 2px 8px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #ffebee;
                border: 1px solid #d32f2f;
            }
            QPushButton:pressed {
                background-color: #fdd;
            }
            QPushButton:disabled {
                color: #e0a0a0;
                border: 1px solid #f0e0e0;
                background-color: #faf0f0;
            }
        """)
        self.status_bar.showMessage(f"{tr('update_available')} v{version}", 10000)
        self.collect_page.log.info(f"发现新版本 v{version}")

    def _on_up_to_date(self):
        """已是最新版本 — 显示绿色按钮"""
        self._pending_update = None
        self._is_up_to_date = True
        self.btn_update.setText(f"✓ {tr('update_current')}")
        self.btn_update.setEnabled(True)
        self.collect_page.log.success("已是最新版本")
        self.btn_update.setStyleSheet("""
            QPushButton {
                background-color: #f0faf0;
                color: #2e7d32;
                border: 1px solid #c8e6c9;
                border-radius: 4px;
                font-size: 11px;
                padding: 2px 8px;
            }
            QPushButton:hover {
                background-color: #e8f5e9;
                border: 1px solid #2e7d32;
            }
            QPushButton:pressed {
                background-color: #d0ecd1;
            }
            QPushButton:disabled {
                color: #a0d0a0;
                border: 1px solid #e0f0e0;
                background-color: #f0faf0;
            }
        """)

    def _on_version_check_error(self, msg: str):
        """版本检查失败"""
        # 如果之前是最新状态，恢复绿色
        if self._is_up_to_date:
            self.btn_update.setText(f"✓ {tr('update_current')}")
            self.btn_update.setStyleSheet("""
                QPushButton {
                    background-color: #f0faf0;
                    color: #2e7d32;
                    border: 1px solid #c8e6c9;
                    border-radius: 4px;
                    font-size: 11px;
                    padding: 2px 8px;
                }
                QPushButton:hover {
                    background-color: #e8f5e9;
                    border: 1px solid #2e7d32;
                }
                QPushButton:pressed {
                    background-color: #d0ecd1;
                }
                QPushButton:disabled {
                    color: #a0d0a0;
                    border: 1px solid #e0f0e0;
                    background-color: #f0faf0;
                }
            """)
        else:
            self._reset_update_button()
        self.status_bar.showMessage(
            f"{tr('update_error_title')}: {msg}", 8000)
        self.collect_page.log.error(f"版本检查失败: {msg}")

    def _reset_update_button(self):
        """重置更新按钮到初始状态"""
        self._pending_update = None
        self._is_up_to_date = False
        self.btn_update.setText(tr("update_check"))
        self.btn_update.setEnabled(True)
        self.btn_update.setStyleSheet("")

    def _on_update_clicked(self):
        """点击更新按钮"""
        if self._is_updating:
            return

        # 已是最新 → 重新检查
        if self._is_up_to_date:
            self._is_up_to_date = False
            self.btn_update.setText(tr("update_check"))
            self.btn_update.setEnabled(False)
            self.btn_update.setStyleSheet("")
            self.status_bar.showMessage(tr("update_check"), 3000)
            self.collect_page.log.info("正在检查版本更新...")
            self._update_mgr.check_for_updates()
            return

        # 没有待更新 → 手动检查
        if not self._pending_update:
            self.btn_update.setText(tr("update_check"))
            self.btn_update.setEnabled(False)
            self.btn_update.setStyleSheet("")
            self.collect_page.log.info("正在检查版本更新...")
            self._update_mgr.check_for_updates()
            return

        # 检查忙态
        if self.collect_page.is_busy() or self.analysis_page.is_busy() or self.command_page.is_busy():
            QMessageBox.warning(
                self, tr("update_busy_title"), tr("update_busy_msg"))
            return

        info = self._pending_update
        version = info.get("version", "")

        # 一次确认
        reply = QMessageBox.question(
            self, tr("update_confirm_title"),
            tr("update_confirm_msg", version),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reply != QMessageBox.Yes:
            return

        # 开始下载
        self._is_updating = True
        self.btn_update.setEnabled(False)
        self.btn_update.setText(tr("update_downloading"))
        self.collect_page.log.info(f"开始下载更新 v{version}...")
        url = info.get("download_url", "")
        sha256 = info.get("sha256", "")
        self._update_mgr.start_download(url, sha256)

    def _on_download_progress(self, current: int, total: int):
        """下载进度更新"""
        if total > 0:
            pct = int(current * 100 / total)
            self.btn_update.setText(f"{tr('update_downloading')} {pct}%")
        else:
            self.btn_update.setText(tr("update_downloading"))

    def _on_download_error(self, msg: str):
        """下载失败"""
        self._is_updating = False
        self.btn_update.setText(tr("update_error_title"))
        self.btn_update.setEnabled(True)
        self.collect_page.log.error(f"更新下载失败: {msg}")
        QMessageBox.critical(self, tr("update_error_title"), msg)
        self._reset_update_button()

    def _on_update_ready(self):
        """bat 脚本已生成，主程序退出让 bat 接管"""
        # 保存配置
        try:
            self.collect_page.save_config()
            self._save_window_state()
        except Exception:
            pass

        self.collect_page.log.success("更新包已就绪，即将重启应用...")
        # 启动 bat（在后台静默运行）
        self._update_mgr.launch_update_bat()

        # 退出主程序，bat 负责替换文件并重启
        QApplication.quit()

    def _update_button_state(self):
        """每秒检查忙态，更新按钮启用/禁用"""
        busy = self.collect_page.is_busy() or self.analysis_page.is_busy()

        # 语言按钮：任务运行中或正在更新时禁用
        self.btn_lang.setEnabled(not (busy or self._is_updating))

        # 更新按钮逻辑
        if self._is_updating:
            return
        # 有更新待处理 或 已是最新 → 按忙态控制启用
        if self._pending_update or self._is_up_to_date:
            self.btn_update.setEnabled(not busy)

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
