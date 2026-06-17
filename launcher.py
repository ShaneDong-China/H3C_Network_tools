#!/usr/bin/env python3
"""
Launcher - H3C 网络工具启动器

职责：
  1. 单实例检查（互斥锁）
  2. 崩溃检测与回滚
  3. GitHub Release 版本检查
  4. 下载更新（进度条）
  5. SHA256 校验
  6. 启动更新器或主程序

架构：Launcher → (Updater) → H3C_Network_Tools.exe
"""
import json
import os
import sys
import ctypes
import hashlib
import tempfile
import subprocess
import urllib.request
import urllib.error
import ssl
import time
import re

from PySide6.QtWidgets import (
    QApplication, QMessageBox, QProgressDialog,
    QDialog, QVBoxLayout, QLabel, QPushButton, QTextEdit
)
from PySide6.QtCore import (
    Qt, QThread, Signal, QTimer, QSize
)
from PySide6.QtGui import QFont, QIcon

# ─── 路径与常量 ────────────────────────────────────────────────
APP_DIR      = os.path.dirname(os.path.abspath(sys.argv[0]))
MAIN_EXE     = os.path.join(APP_DIR, "H3C_Network_Tools.exe")
VERSION_FILE = os.path.join(APP_DIR, "config", "version.json")
BACKUP_DIR   = os.path.join(APP_DIR, "_backup")

CRASH_MARKER       = os.path.join(APP_DIR, ".crash_check")
UPDATE_PENDING     = os.path.join(APP_DIR, ".update_pending.json")
DOWNLOAD_DIR       = os.path.join(tempfile.gettempdir(), "H3C_Network_Tools_Updater")

MUTEX_NAME = "Global\\H3C_Network_Tools_Launcher"

# 更新时保护的目录/文件（不覆盖）
PROTECTED_PATHS = [
    "data",
    "input",
    "_backup",
    ".crash_check",
    ".update_pending.json",
]

# 受保护的用户配置文件（不覆盖）
PROTECTED_CONFIG_FILES = [
    "ui_config.json",
    "window_config.json",
    "version.json",
]

# GitHub 配置（从 version.json 读取）
GITHUB_API = "https://api.github.com/repos/{owner}/{repo}/releases/latest"
USER_AGENT = "H3C-Network-Tools/1.0"


# ─── 后台线程：GitHub 版本检查 ─────────────────────────────────
class VersionCheckThread(QThread):
    finished = Signal(dict)   # {tag_name, body, download_url, size, sha256}
    error    = Signal(str)

    def __init__(self, api_url, parent=None):
        super().__init__(parent)
        self.api_url = api_url

    def run(self):
        try:
            req = urllib.request.Request(
                self.api_url,
                headers={"User-Agent": USER_AGENT},
            )
            # 忽略 SSL 证书错误（部分企业网络环境）
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE

            with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            tag_name = data.get("tag_name", "").lstrip("v")
            body     = data.get("body", "")

            # 从 assets 中找 zip 文件
            download_url = ""
            file_size    = 0
            for asset in data.get("assets", []):
                name = asset.get("name", "")
                if name.endswith(".zip"):
                    download_url = asset.get("browser_download_url", "")
                    file_size    = asset.get("size", 0)
                    break

            if not download_url:
                self.error.emit("未在 Release 中找到 zip 文件")
                return

            # 从 Release body 中解析 SHA256
            sha256 = ""
            for line in body.splitlines():
                m = re.match(r"SHA256\s*[:：]\s*([a-fA-F0-9]{64})", line.strip())
                if m:
                    sha256 = m.group(1).lower()
                    break

            self.finished.emit({
                "version":      tag_name,
                "body":         body,
                "download_url": download_url,
                "size":         file_size,
                "sha256":       sha256,
            })

        except urllib.error.HTTPError as e:
            if e.code == 403:
                self.error.emit("GitHub API 访问受限（频率限制），稍后再试")
            elif e.code == 404:
                self.error.emit("未找到 Release，请确认仓库和版本号")
            else:
                self.error.emit(f"GitHub API 错误 (HTTP {e.code})")
        except urllib.error.URLError as e:
            self.error.emit(f"网络连接失败: {e.reason}")
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            self.error.emit(f"解析 GitHub 响应失败: {e}")
        except Exception as e:
            self.error.emit(f"检查更新失败: {e}")


# ─── 后台线程：下载 ─────────────────────────────────────────────
class DownloadThread(QThread):
    progress = Signal(int, int)   # current_bytes, total_bytes
    finished = Signal(str)        # 文件路径
    error    = Signal(str)

    def __init__(self, url, save_path, parent=None):
        super().__init__(parent)
        self.url       = url
        self.save_path = save_path
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            req = urllib.request.Request(
                self.url,
                headers={"User-Agent": USER_AGENT},
            )
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE

            with urllib.request.urlopen(req, timeout=300, context=ctx) as resp:
                total = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 8192

                os.makedirs(os.path.dirname(self.save_path), exist_ok=True)
                with open(self.save_path, "wb") as f:
                    while True:
                        if self._cancelled:
                            self.error.emit("下载已取消")
                            return
                        chunk = resp.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            self.progress.emit(downloaded, total)

            self.progress.emit(downloaded, downloaded)
            self.finished.emit(self.save_path)

        except Exception as e:
            # 清理不完整的文件
            if os.path.exists(self.save_path):
                try:
                    os.remove(self.save_path)
                except OSError:
                    pass
            self.error.emit(f"下载失败: {e}")


# ─── 启动器主类 ────────────────────────────────────────────────
class Launcher:
    """启动器逻辑（无窗口，仅弹窗）"""

    def __init__(self):
        self.app = QApplication.instance() or QApplication(sys.argv)
        self.app.setApplicationName("H3C 网络工具")
        self.app.setApplicationVersion("1.0.0")
        self.app.setFont(QFont("Microsoft YaHei", 9))

        # GitHub 配置
        self._github_owner = ""
        self._github_repo  = ""
        self._load_github_config()

        # 缓存最新版本信息
        self._latest_release = None

        # 下载临时文件路径
        self._download_path = ""

        # 互斥锁句柄
        self._mutex = None

    # ── 配置文件读取 ────────────────────────────────────────────

    def _load_github_config(self):
        """从 version.json 加载 GitHub 仓库信息"""
        try:
            if os.path.exists(VERSION_FILE):
                with open(VERSION_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                self._github_owner = cfg.get("github_owner", "").strip()
                self._github_repo  = cfg.get("github_repo", "").strip()
        except (json.JSONDecodeError, OSError):
            pass

    # ── 单实例检查 ──────────────────────────────────────────────

    def _check_single_instance(self) -> bool:
        """检查是否已有实例运行，返回 True 表示当前实例可以继续"""
        try:
            self._mutex = ctypes.windll.kernel32.CreateMutexW(
                None, False, MUTEX_NAME
            )
            err = ctypes.windll.kernel32.GetLastError()
            if err == 183:  # ERROR_ALREADY_EXISTS
                QMessageBox.warning(
                    None, "提示",
                    "程序已在运行中，请勿重复启动。\n"
                    "如果确认没有运行，请重启电脑后重试。"
                )
                return False
        except Exception:
            # 不支持互斥锁时，直接放行
            pass
        return True

    def _release_mutex(self):
        """释放互斥锁"""
        if self._mutex:
            try:
                ctypes.windll.kernel32.CloseHandle(self._mutex)
            except Exception:
                pass

    # ── 读取本地版本 ────────────────────────────────────────────

    def _read_local_version(self) -> str:
        """返回本地版本号，读取失败返回 '0.0.0'"""
        try:
            if os.path.exists(VERSION_FILE):
                with open(VERSION_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return str(data.get("version", "0.0.0"))
        except (json.JSONDecodeError, OSError):
            pass
        return "0.0.0"

    # ── 崩溃检测 ────────────────────────────────────────────────

    def _check_crash_and_rollback(self) -> bool:
        """
        检查上次是否崩溃，处理回滚。
        返回 True 表示可以继续正常流程，False 表示需要退出。
        """
        if not os.path.exists(CRASH_MARKER):
            return True  # 没有崩溃标记，正常

        # 还有更新挂起标记？可能是更新过程中断
        if os.path.exists(UPDATE_PENDING):
            self._show_error(
                "上次更新未完成",
                "检测到上次更新过程被中断。\n"
                "系统将尝试恢复到更新前的版本。"
            )
            self._restore_from_backup()
            self._cleanup_update_pending()
            return True

        # 有标记但没有备份 → 说明不是更新后崩溃，只是上次标记没被正常清理
        if not os.path.exists(BACKUP_DIR):
            self._cleanup_crash_marker()
            return True

        # 有备份 → 弹窗询问是否回滚
        reply = QMessageBox.question(
            None, "检测到异常退出",
            "程序上次未正常关闭，可能是由于程序崩溃或系统重启导致。\n\n"
            "是否回滚到上一个版本？\n"
            "（选择「否」将以当前版本重新启动）",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )

        if reply == QMessageBox.Yes:
            ok = self._restore_from_backup()
            if ok:
                QMessageBox.information(
                    None, "回滚完成",
                    "已成功回滚到上一个版本。\n程序即将启动。"
                )
            else:
                QMessageBox.warning(
                    None, "回滚失败",
                    "未找到备份文件，将使用当前版本启动。"
                )
        # 无论如何都清除标记
        self._cleanup_crash_marker()
        return True

    # ── 备份与回滚 ──────────────────────────────────────────────

    def _create_backup(self):
        """更新前备份当前程序（排除受保护目录）"""
        if os.path.exists(BACKUP_DIR):
            try:
                import shutil
                shutil.rmtree(BACKUP_DIR)
            except OSError:
                pass

        os.makedirs(BACKUP_DIR, exist_ok=True)

        protect_set = set()
        for p in PROTECTED_PATHS:
            protect_set.add(os.path.normpath(p).replace("\\", "/").rstrip("/"))

        success = True
        for item in os.listdir(APP_DIR):
            src = os.path.join(APP_DIR, item)
            rel = os.path.normpath(item).replace("\\", "/").rstrip("/")

            # 跳过受保护目录
            if rel in protect_set:
                continue
            # 跳过自身（备份目录）、标记文件
            if rel.startswith("_backup") or rel.startswith("."):
                continue

            try:
                dst = os.path.join(BACKUP_DIR, item)
                if os.path.isdir(src):
                    import shutil
                    shutil.copytree(src, dst, ignore_dangling_symlinks=True)
                else:
                    import shutil
                    shutil.copy2(src, dst)
            except Exception as e:
                print(f"[备份] 跳过 {item}: {e}")
                success = False

        return success

    def _restore_from_backup(self) -> bool:
        """从备份恢复"""
        if not os.path.exists(BACKUP_DIR):
            return False

        import shutil
        protect_set = set()
        for p in PROTECTED_PATHS:
            protect_set.add(os.path.normpath(p).replace("\\", "/").rstrip("/"))

        success = True
        for item in os.listdir(BACKUP_DIR):
            src = os.path.join(BACKUP_DIR, item)
            dst = os.path.join(APP_DIR, item)
            rel = os.path.normpath(item).replace("\\", "/").rstrip("/")

            if rel in protect_set:
                continue
            if rel.startswith("_backup") or rel.startswith("."):
                continue

            try:
                if os.path.isdir(src):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst, ignore_dangling_symlinks=True)
                else:
                    shutil.copy2(src, dst)
            except Exception as e:
                print(f"[回滚] 恢复 {item} 失败: {e}")
                success = False

        # 如果主程序 exe 不存在，即使标记失败也要报出来
        if not os.path.exists(MAIN_EXE):
            success = False

        return success

    # ── 标记文件管理 ────────────────────────────────────────────

    def _create_crash_marker(self):
        """创建崩溃检测标记"""
        try:
            with open(CRASH_MARKER, "w") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
        except OSError:
            pass

    def _cleanup_crash_marker(self):
        """清除崩溃检测标记"""
        try:
            if os.path.exists(CRASH_MARKER):
                os.remove(CRASH_MARKER)
        except OSError:
            pass

    def _cleanup_update_pending(self):
        """清除更新挂起标记"""
        try:
            if os.path.exists(UPDATE_PENDING):
                os.remove(UPDATE_PENDING)
        except OSError:
            pass

    # ── GitHub 版本检查 ─────────────────────────────────────────

    def _check_github_version(self, callback):
        """异步检查 GitHub 最新版本"""
        if not self._github_owner or not self._github_repo:
            QMessageBox.warning(
                None, "配置错误",
                "version.json 中未配置 GitHub 仓库信息，无法检查更新。"
            )
            callback(None)
            return

        api_url = GITHUB_API.format(
            owner=self._github_owner,
            repo=self._github_repo,
        )
        self._version_thread = VersionCheckThread(api_url)

        def on_finished(release_info):
            self._latest_release = release_info
            callback(release_info)

        def on_error(msg):
            callback(None)

        self._version_thread.finished.connect(on_finished)
        self._version_thread.error.connect(on_error)
        self._version_thread.start()

    # ── 版本比较 ────────────────────────────────────────────────

    @staticmethod
    def _compare_versions(v1: str, v2: str) -> int:
        """
        比较版本号。返回：
          -1  v1 < v2
           0  v1 == v2
           1  v1 > v2
        """
        try:
            parts1 = [int(x) for x in v1.split(".")]
            parts2 = [int(x) for x in v2.split(".")]
            max_len = max(len(parts1), len(parts2))
            parts1 += [0] * (max_len - len(parts1))
            parts2 += [0] * (max_len - len(parts2))
            for a, b in zip(parts1, parts2):
                if a < b:
                    return -1
                if a > b:
                    return 1
            return 0
        except (ValueError, AttributeError):
            return 0

    # ── SHA256 校验 ─────────────────────────────────────────────

    def _verify_sha256(self, file_path: str, expected: str) -> bool:
        """校验文件 SHA256，expected 为空时跳过校验"""
        if not expected:
            return True  # Release 中没提供 hash，跳过校验
        try:
            h = hashlib.sha256()
            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    h.update(chunk)
            actual = h.hexdigest()
            return actual.lower() == expected.lower()
        except OSError:
            return False

    # ── 下载更新 ────────────────────────────────────────────────

    def _download_update(self, release_info) -> bool:
        """
        下载更新，显示进度条。返回 True 表示下载成功。
        """
        url      = release_info["download_url"]
        file_ext = ".zip"
        save_name = f"H3C_Network_Tools{file_ext}"

        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        self._download_path = os.path.join(DOWNLOAD_DIR, save_name)

        # 进度对话框
        total_mb = release_info["size"] / 1024 / 1024 if release_info["size"] else 0
        progress = QProgressDialog(
            f"正在下载更新 ({total_mb:.0f} MB)...",
            "取消", 0, 100, None
        )
        progress.setWindowTitle("更新")
        progress.setWindowModality(Qt.WindowModal)
        progress.setAutoClose(True)
        progress.setAutoReset(True)
        progress.setMinimumDuration(0)
        progress.setFixedSize(400, 140)

        # 下载线程
        self._download_thread = DownloadThread(url, self._download_path)

        # 信号连接
        download_ok = [False]  # 用闭包传值
        error_msg  = [""]

        def on_progress(current, total):
            if total > 0:
                pct = int(current * 100 / total)
                current_mb = current / 1024 / 1024
                total_mb_val = total / 1024 / 1024
                progress.setLabelText(
                    f"正在下载更新 ({current_mb:.1f} / {total_mb_val:.0f} MB)..."
                )
                progress.setValue(pct)
            else:
                progress.setValue(0)

        def on_finished(path):
            download_ok[0] = True
            progress.setValue(100)
            # 确保模态事件循环退出
            if progress.isVisible():
                progress.accept()

        def on_error(msg):
            error_msg[0] = msg
            download_ok[0] = False
            progress.close()

        self._download_thread.progress.connect(on_progress)
        self._download_thread.finished.connect(on_finished)
        self._download_thread.error.connect(on_error)
        progress.canceled.connect(self._download_thread.cancel)

        self._download_thread.start()

        # 等待下载完成（模态对话框会阻塞但保持事件循环）
        progress.exec()

        # 用户点击取消
        if not download_ok[0] and progress.wasCanceled():
            error_msg[0] = "下载已取消，可在下次启动时再次更新。"

        # 等待下载线程完全退出
        self._download_thread.wait(5000)

        if not download_ok[0]:
            if error_msg[0]:
                QMessageBox.critical(None, "下载失败", error_msg[0])
            return False

        # SHA256 校验
        sha256 = release_info.get("sha256", "")
        if sha256:
            progress.setLabelText("正在校验文件完整性...")
            progress.setValue(0)
            progress.setMaximum(0)  # 不确定进度
            QApplication.processEvents()

            if not self._verify_sha256(self._download_path, sha256):
                QMessageBox.critical(
                    None, "校验失败",
                    "文件完整性校验失败，下载可能已损坏。\n"
                    "请稍后重试。"
                )
                # 删除损坏文件
                try:
                    os.remove(self._download_path)
                except OSError:
                    pass
                return False

        return True

    # ── 启动更新器 ──────────────────────────────────────────────

    def _start_updater(self):
        """启动 Updater.exe，然后退出当前进程"""
        updater_exe = os.path.join(APP_DIR, "Updater.exe")

        if not os.path.exists(updater_exe):
            QMessageBox.critical(
                None, "错误",
                f"未找到更新程序: {updater_exe}\n"
                "请重新安装程序。"
            )
            return

        # 写入更新信息，供 Updater 读取
        update_info = {
            "download_path": self._download_path,
            "app_dir":       APP_DIR,
            "new_version":   self._latest_release["version"],
        }
        try:
            with open(UPDATE_PENDING, "w", encoding="utf-8") as f:
                json.dump(update_info, f, ensure_ascii=False, indent=2)
        except OSError as e:
            QMessageBox.critical(None, "错误", f"无法写入更新信息: {e}")
            return

        # 启动 Updater（隐藏控制台窗口）
        try:
            subprocess.Popen(
                [updater_exe],
                cwd=APP_DIR,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError as e:
            QMessageBox.critical(None, "错误", f"无法启动更新程序: {e}")
            self._cleanup_update_pending()

    # ── 启动主程序 ──────────────────────────────────────────────

    def _launch_main(self):
        """启动主程序 H3C_Network_Tools.exe"""
        if not os.path.exists(MAIN_EXE):
            # 开发模式：启动 main.py
            main_py = os.path.join(APP_DIR, "main.py")
            if os.path.exists(main_py):
                subprocess.Popen(
                    [sys.executable, main_py],
                    cwd=APP_DIR,
                )
            else:
                QMessageBox.critical(
                    None, "错误",
                    f"未找到主程序:\n{MAIN_EXE}\n"
                    "请重新安装程序。"
                )
            return

        # 创建崩溃检测标记（主程序启动成功后自行删除）
        self._create_crash_marker()

        try:
            subprocess.Popen(
                [MAIN_EXE],
                cwd=APP_DIR,
            )
        except OSError as e:
            self._cleanup_crash_marker()
            QMessageBox.critical(
                None, "启动失败",
                f"无法启动主程序: {e}"
            )

    # ── 更新确认对话框 ──────────────────────────────────────────

    def _show_update_dialog(self, release_info) -> bool:
        """
        显示"发现新版本"对话框，返回 True 表示用户确认更新。
        """
        version    = release_info["version"]
        body       = release_info.get("body", "")
        size_mb    = release_info["size"] / 1024 / 1024 if release_info["size"] else 0

        # 提取更新说明（去掉 SHA256 行）
        notes_lines = []
        for line in body.splitlines():
            if not re.match(r"SHA256\s*[:：]", line.strip()):
                notes_lines.append(line)
        notes = "\n".join(notes_lines).strip()

        msg = (
            f"发现新版本 v{version}\n\n"
            f"更新包大小: {size_mb:.0f} MB\n"
        )
        if notes:
            msg += f"\n更新内容:\n{notes[:500]}"

        # 使用详细对话框
        dialog = QDialog()
        dialog.setWindowTitle("发现新版本")
        dialog.setFixedSize(480, 360)
        layout = QVBoxLayout(dialog)

        title = QLabel(f'<h2>发现新版本 v{version}</h2>')
        title.setWordWrap(True)
        layout.addWidget(title)

        size_label = QLabel(f'更新包大小: {size_mb:.0f} MB')
        layout.addWidget(size_label)

        notes_label = QLabel("更新内容:")
        layout.addWidget(notes_label)

        notes_text = QTextEdit()
        notes_text.setReadOnly(True)
        notes_text.setPlainText(notes if notes else "（无更新说明）")
        notes_text.setMaximumHeight(180)
        layout.addWidget(notes_text)

        layout.addStretch()

        btn_layout = QVBoxLayout()
        update_btn = QPushButton("立即更新")
        update_btn.setDefault(True)
        skip_btn   = QPushButton("稍后再说")
        btn_layout.addWidget(update_btn)
        btn_layout.addWidget(skip_btn)
        layout.addLayout(btn_layout)

        result = [False]

        def on_update():
            result[0] = True
            dialog.accept()

        def on_skip():
            result[0] = False
            dialog.reject()

        update_btn.clicked.connect(on_update)
        skip_btn.clicked.connect(on_skip)

        dialog.exec()
        return result[0]

    # ── 通用弹窗 ────────────────────────────────────────────────

    @staticmethod
    def _show_error(title, msg):
        QMessageBox.critical(None, title, msg)

    @staticmethod
    def _show_info(title, msg):
        QMessageBox.information(None, title, msg)

    # ── 主流程 ──────────────────────────────────────────────────

    def run(self):
        """启动器主入口（由 QTimer 触发，确保事件循环已启动）"""
        # 1. 单实例检查
        if not self._check_single_instance():
            QApplication.quit()
            return

        # 2. 崩溃检测与回滚
        if not self._check_crash_and_rollback():
            QApplication.quit()
            return

        # 3. 检查是否有未完成的更新（Updater 可能崩溃了）
        if os.path.exists(UPDATE_PENDING):
            reply = QMessageBox.question(
                None, "更新未完成",
                "检测到上一次更新过程被中断。\n\n"
                "是否恢复到更新前的版本？\n"
                "（选择「否」将尝试以当前状态启动）",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                restored = self._restore_from_backup()
                if restored:
                    QMessageBox.information(None, "恢复完成", "已成功恢复到更新前的版本。")
                else:
                    QMessageBox.warning(None, "恢复失败", "没有可用的备份，将以当前版本启动。")
            self._cleanup_update_pending()

        # 4. 读取本地版本
        local_version = self._read_local_version()

        # 5. 异步检查 GitHub 更新
        self._check_github_version(lambda release: self._on_version_checked(release, local_version))

    def _on_version_checked(self, release_info, local_version):
        """GitHub 版本检查回调"""
        if release_info is None:
            # 检查失败（网络问题等），静默跳过，启动主程序
            self._launch_main()
            QApplication.quit()
            return

        remote_version = release_info["version"]
        cmp = self._compare_versions(local_version, remote_version)

        if cmp >= 0:
            # 本地版本 >= 远程版本，不需要更新
            self._launch_main()
            QApplication.quit()
            return

        # 发现新版本
        should_update = self._show_update_dialog(release_info)

        if not should_update:
            self._launch_main()
            QApplication.quit()
            return

        # 用户确认更新 → 下载
        ok = self._download_update(release_info)
        if not ok:
            # 下载失败，仍然启动主程序
            self._launch_main()
            QApplication.quit()
            return

        # 下载完成，备份当前版本
        self._create_backup()

        # 启动更新器
        self._start_updater()

        # Launcher 退出，让 Updater 执行后续工作
        QApplication.quit()


# ─── 入口 ──────────────────────────────────────────────────────
def main():
    # 高 DPI 支持
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)

    launcher = Launcher()

    # 使用 QTimer 确保事件循环启动后再执行逻辑
    QTimer.singleShot(0, launcher.run)

    exit_code = app.exec()
    launcher._release_mutex()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
