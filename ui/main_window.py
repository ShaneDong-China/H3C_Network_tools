"""
主窗口
- QMainWindow + QTabWidget
- 诊断信息采集（主页面）
- 开局配置（预留空白页面）
- 诊断数据分析（预留空白页面）
"""
import json
from pathlib import Path
from datetime import datetime

from PySide6.QtWidgets import (QMainWindow, QTabWidget, QWidget,
                                QVBoxLayout, QStatusBar, QLabel,
                                QMessageBox)
from PySide6.QtCore import Qt, QTimer, QByteArray
from PySide6.QtGui import QFont

from ui.collect_page import CollectPage
from ui.startup_page import StartupPage
from ui.analysis_page import AnalysisPage


class MainWindow(QMainWindow):
    """主窗口"""

    def __init__(self):
        super().__init__()
        self._config_dir = Path("config")
        self._config_dir.mkdir(parents=True, exist_ok=True)

        self.setWindowTitle("H3C 网络设备批量诊断采集分析工具")
        self.resize(1200, 800)
        self.setMinimumSize(900, 600)

        self._setup_ui()
        self._load_window_state()

    def _setup_ui(self):
        """构建 UI"""
        # Tab 控件
        self.tabs = QTabWidget()
        self.tabs.setFont(QFont("Microsoft YaHei", 10))

        # Tab 1: 诊断信息采集
        self.collect_page = CollectPage()
        self.tabs.addTab(self.collect_page, "📋 诊断信息采集")

        # Tab 2: 诊断数据分析
        self.analysis_page = AnalysisPage()
        self.tabs.addTab(self.analysis_page, "📊 诊断数据分析")

        # Tab 3: 开局配置（预留）
        self.startup_page = StartupPage()
        self.tabs.addTab(self.startup_page, "⚙ 开局配置")

        # Tab 切换时调整状态
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.setCentralWidget(self.tabs)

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

    def _update_status_bar(self):
        """更新状态栏信息"""
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.status_bar.showMessage(f"就绪  |  {now}")

    def _on_tab_changed(self, index: int):
        """Tab 切换"""
        if index == 0:
            self.status_bar.showMessage("诊断信息采集")
        elif index == 1:
            self.status_bar.showMessage("诊断数据分析")
        elif index == 2:
            self.status_bar.showMessage("开局配置（开发中）")
        QTimer.singleShot(3000, self._update_status_bar)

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
