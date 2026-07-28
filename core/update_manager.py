"""
更新管理器 - 嵌入主程序的更新引擎

职责:
  1. 后台查询 GitHub Release 版本号（VersionCheckThread）
  2. 下载新版 zip（DownloadThread）
  3. SHA256 校验
  4. 解压 + 预处理排除受保护的文件
  5. 生成 update.bat（等待主程序退出 → xcopy → 重启 → 自删）

与旧方案的区别:
  - 不再需要独立的 launcher.exe / updater.exe
  - 全部逻辑嵌入主程序，nuitka --standalone 单次编译
  - 使用临时 .bat 脚本实现运行中自替换
"""
import json
import os
import sys
import re
import hashlib
import shutil
import tempfile
import zipfile
import logging
import urllib.request
import urllib.error
import ssl
import time
from pathlib import Path

from PySide6.QtCore import QThread, Signal, QObject

# ── 日志 ──────────────────────────────────────────────────
LOG_FILE = "_update_log.txt"  # 相对于 APP_DIR 运行
log = logging.getLogger("UpdateManager")


def _get_log_path(app_dir: str) -> str:
    return os.path.join(app_dir, LOG_FILE)


def _write_log(app_dir: str, message: str):
    """追加一行日志到 _update_log.txt"""
    path = _get_log_path(app_dir)
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except OSError:
        pass


# ── 常量 ──────────────────────────────────────────────────

GITHUB_API = "https://api.github.com/repos/{owner}/{repo}/releases/latest"
USER_AGENT = "H3C-Network-Tools/3.0"

# 排除列表默认值（config/update_exclude.json 不存在时兜底）
DEFAULT_EXCLUDE = {
    "protected_dirs": ["data"],
    "protected_files": [
        "config/ui_config.json",
        "config/window_config.json",
        "config/lang_config.json",
    ],
    "protected_logs": ["_update_log.txt"],
    "preserve_existing_inputs": True,
}


def _create_ssl_context(verify=False):
    ctx = ssl.create_default_context()
    if not verify:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


# ═════════════════════════════════════════════════════════════
#  后台线程：远程版本检查
# ═════════════════════════════════════════════════════════════

class VersionCheckThread(QThread):
    """查询 GitHub Release 最新版本"""
    finished = Signal(dict)  # {version, body, download_url, size, sha256}
    error = Signal(str)

    def __init__(self, api_url, timeout=15, parent=None):
        super().__init__(parent)
        self.api_url = api_url
        self.timeout = timeout

    def run(self):
        try:
            req = urllib.request.Request(
                self.api_url,
                headers={"User-Agent": USER_AGENT},
            )
            # 忽略 SSL 证书错误（部分企业网络环境）
            ctx = _create_ssl_context()
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as resp:
                data = json.loads(resp.read().decode("utf-8"))

            tag_name = data.get("tag_name", "").lstrip("v")
            body = data.get("body", "")

            # 从 assets 中找 zip 文件
            download_url = ""
            file_size = 0
            for asset in data.get("assets", []):
                name = asset.get("name", "")
                if name.endswith(".zip"):
                    download_url = asset.get("browser_download_url", "") or ""
                    file_size = asset.get("size", 0) or 0
                    break

            if not download_url:
                self.error.emit("Release 中未找到 zip 文件")
                return

            # 从 Release body 中解析 SHA256
            sha256 = ""
            for line in body.splitlines():
                m = re.match(r"SHA256\s*[:：]\s*([a-fA-F0-9]{64})", line.strip())
                if m:
                    sha256 = m.group(1).lower()
                    break

            self.finished.emit({
                "version": tag_name,
                "body": body,
                "download_url": download_url,
                "size": file_size,
                "sha256": sha256,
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


# ═════════════════════════════════════════════════════════════
#  后台线程：下载
# ═════════════════════════════════════════════════════════════

class DownloadThread(QThread):
    """流式下载，支持进度和取消"""
    progress = Signal(int, int)  # current_bytes, total_bytes
    finished = Signal(str)       # 文件路径
    error = Signal(str)

    def __init__(self, url, save_path, parent=None):
        super().__init__(parent)
        self.url = url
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
            ctx = _create_ssl_context()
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
            if os.path.exists(self.save_path):
                try:
                    os.remove(self.save_path)
                except OSError:
                    pass
            self.error.emit(f"下载失败: {e}")


# ═════════════════════════════════════════════════════════════
#  UpdateManager — 高层的更新管理器
# ═════════════════════════════════════════════════════════════

class UpdateManager(QObject):
    """管理更新生命周期：检查 → 下载 → 解压 → 生成 bat → 退出"""

    update_available = Signal(dict)    # {version, body, download_url, size, sha256}
    up_to_date = Signal()              # 已是最新版本
    version_check_error = Signal(str)  # 版本检查失败
    download_progress = Signal(int, int)  # current, total
    download_error = Signal(str)       # 错误描述
    update_ready = Signal()            # bat 已就绪，主程序可退出

    def __init__(self, parent=None):
        super().__init__(parent)
        self._app_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        # 检测当前可执行文件名（Nuitka 编译后 .py → .exe），用于更新重启脚本
        self._exe_name = self._detect_exe_name()
        self._version_config = {}
        self._load_version_config()

    @staticmethod
    def _detect_exe_name() -> str:
        """检测当前可执行文件名，兼容编译模式和脚本模式"""
        argv0 = sys.argv[0] if sys.argv else ""

        # ── 1. 从实际运行的 exe 路径检测（Nuitka 编译模式） ──
        exe_path = None
        if argv0.lower().endswith(".exe"):
            exe_path = argv0
        elif sys.executable and sys.executable.lower().endswith(".exe") \
                and "python" not in os.path.basename(sys.executable).lower():
            exe_path = sys.executable
        if exe_path:
            name = os.path.basename(exe_path)
            if "python" not in name.lower():
                return name

        # ── 2. 在 app_dir 中扫描存在的 .exe ──
        app_dir = os.path.dirname(os.path.abspath(argv0)) if argv0 else os.getcwd()
        try:
            for f in os.listdir(app_dir):
                if f.lower().endswith(".exe") and "python" not in f.lower():
                    return f
        except OSError:
            pass

        # ── 3. 从入口 .py 文件名推导（仅限主入口，排除 test_ 脚本） ──
        if argv0.lower().endswith(".py"):
            base = os.path.basename(argv0)
            # test_ 开头的脚本（如 test_update_local.py）不推导
            if not base.lower().startswith("test_"):
                return os.path.splitext(base)[0] + ".exe"

        # ── 4. 终极兜底 ──
        return "H3C_Network_tool.exe"

    # ── 配置文件读取 ────────────────────────────────────────

    def _load_version_config(self):
        """从 version.json 加载 GitHub 仓库信息和本地版本"""
        ver_file = os.path.join(self._app_dir, "config", "version.json")
        try:
            if os.path.exists(ver_file):
                with open(ver_file, "r", encoding="utf-8") as f:
                    self._version_config = json.load(f)
        except (json.JSONDecodeError, OSError):
            pass

    def _load_exclude_config(self) -> dict:
        """
        从 config/update_exclude.json 读取排除列表。
        文件不存在或格式错误时返回 DEFAULT_EXCLUDE 兜底。
        """
        exc_file = os.path.join(self._app_dir, "config", "update_exclude.json")
        try:
            if os.path.exists(exc_file):
                with open(exc_file, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                # 验证必要字段存在
                if all(k in cfg for k in ("protected_dirs", "protected_files")):
                    return cfg
        except (json.JSONDecodeError, OSError):
            pass
        # 兜底回默认值
        _write_log(self._app_dir, f"排除列表文件不存在或无效，使用默认排除规则")
        return dict(DEFAULT_EXCLUDE)

    def get_local_version(self) -> str:
        """返回本地版本号"""
        return str(self._version_config.get("version", "0.0.0"))

    def get_github_owner(self) -> str:
        return self._version_config.get("github_owner", "").strip()

    def get_github_repo(self) -> str:
        return self._version_config.get("github_repo", "").strip()

    # ── 版本比较 ────────────────────────────────────────────

    @staticmethod
    def compare_versions(v1: str, v2: str) -> int:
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

    # ── 版本检查 ────────────────────────────────────────────

    def check_for_updates(self):
        """启动后台版本检查（由主窗口启动后调用）"""
        owner = self.get_github_owner()
        repo = self.get_github_repo()
        if not owner or not repo:
            _write_log(self._app_dir, "GitHub 仓库未配置，跳过版本检查")
            return

        api_url = GITHUB_API.format(owner=owner, repo=repo)

        self._version_thread = VersionCheckThread(api_url, timeout=15)
        self._version_thread.finished.connect(self._on_version_checked)
        self._version_thread.error.connect(self._on_version_error)
        self._version_thread.start()

    def _on_version_checked(self, release_info):
        """版本检查完成回调"""
        remote_version = release_info["version"]
        local_version = self.get_local_version()
        cmp = self.compare_versions(local_version, remote_version)

        _write_log(self._app_dir,
                   f"版本检查: 本地={local_version}, 远程={remote_version}")

        if cmp >= 0:
            # 本地 >= 远程，无需更新
            self.up_to_date.emit()
            return

        # 有新版本
        self.update_available.emit(release_info)

    def _on_version_error(self, msg):
        """版本检查失败"""
        _write_log(self._app_dir, f"版本检查失败: {msg}")
        self.version_check_error.emit(msg)

    # ── SHA256 校验 ─────────────────────────────────────────

    @staticmethod
    def verify_sha256(file_path: str, expected: str) -> bool:
        """校验文件 SHA256，expected 为空时跳过"""
        if not expected:
            return True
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

    # ── 开始下载 ────────────────────────────────────────────

    def start_download(self, url: str, sha256: str):
        """下载新版 zip 到临时目录"""
        # 创建临时目录: {APP_DIR}/_update_temp_{random8}/
        rand_suffix = os.urandom(4).hex()
        self._update_dir = os.path.join(self._app_dir, f"_update_temp_{rand_suffix}")
        os.makedirs(self._update_dir, exist_ok=True)

        self._sha256 = sha256
        self._zip_path = os.path.join(self._update_dir, "update.zip")

        _write_log(self._app_dir, f"开始下载: {url}")
        _write_log(self._app_dir, f"下载到: {self._zip_path}")

        self._download_thread = DownloadThread(url, self._zip_path)
        self._download_thread.progress.connect(self.download_progress.emit)
        self._download_thread.finished.connect(self._on_download_finished)
        self._download_thread.error.connect(self._on_download_failed)
        self._download_thread.start()

    # ── 本地测试更新（跳过 GitHub，直接拿本地 zip） ────────

    def start_local_update(self, zip_path: str, sha256: str = ""):
        """
        用本地 zip 文件触发更新流程（跳过网络下载），用于测试。

        流程：校验 → 解压 → 预处理 → 生成 update.bat → 触发退出。
        """
        import shutil

        if not os.path.isfile(zip_path):
            _write_log(self._app_dir, f"本地更新包不存在: {zip_path}")
            return

        # 创建临时目录
        rand_suffix = os.urandom(4).hex()
        self._update_dir = os.path.join(self._app_dir, f"_update_temp_{rand_suffix}")
        os.makedirs(self._update_dir, exist_ok=True)

        # 复制 zip 到临时目录
        self._zip_path = os.path.join(self._update_dir, "update.zip")
        self._sha256 = sha256
        shutil.copy2(zip_path, self._zip_path)
        _write_log(self._app_dir, f"本地更新包已复制: {zip_path} → {self._zip_path}")

        # 直接走下载完成后的流程（校验→解压→bat）
        self._on_download_finished(self._zip_path)

    def _on_download_finished(self, path: str):
        """下载完成 → SHA256 校验 → 解压 → 预处理 → 生成 bat"""
        _write_log(self._app_dir, f"下载完成: {path}")

        # SHA256 校验
        if self._sha256:
            _write_log(self._app_dir, f"校验 SHA256: {self._sha256}")
            if not self.verify_sha256(path, self._sha256):
                msg = "文件完整性校验失败，下载可能已损坏"
                _write_log(self._app_dir, f"SHA256 校验失败")
                self.download_error.emit(msg)
                self._cleanup_update_dir()
                return
            _write_log(self._app_dir, "SHA256 校验通过")

        # 解压
        extract_dir = os.path.join(self._update_dir, "extracted")
        if not self._extract_zip(self._zip_path, extract_dir):
            msg = "解压更新包失败"
            _write_log(self._app_dir, msg)
            self.download_error.emit(msg)
            self._cleanup_update_dir()
            return

        # 预处理排除受保护的文件
        self._prepare_update_files(extract_dir)

        # 生成 update.bat
        bat_path = self._write_update_bat(extract_dir)

        _write_log(self._app_dir, f"更新脚本已生成: {bat_path}")
        _write_log(self._app_dir, "准备退出，由 bat 接管后续更新")

        # 通知主程序可以退出了
        self.update_ready.emit()

    def _on_download_failed(self, msg: str):
        """下载失败"""
        _write_log(self._app_dir, f"下载失败: {msg}")
        self._cleanup_update_dir()
        self.download_error.emit(msg)

    # ── 解压 ────────────────────────────────────────────────

    def _extract_zip(self, zip_path: str, extract_dir: str) -> bool:
        """解压 zip 到 extract_dir，跳过顶层目录（如果有且唯一）"""
        try:
            if os.path.exists(extract_dir):
                shutil.rmtree(extract_dir)
            os.makedirs(extract_dir, exist_ok=True)

            with zipfile.ZipFile(zip_path, "r") as zf:
                # 检测是否只有一个顶层目录
                top_dirs = set()
                for name in zf.namelist():
                    parts = name.replace("\\", "/").split("/")
                    if parts[0]:
                        top_dirs.add(parts[0])

                prefix = ""
                if len(top_dirs) == 1 and all(
                    n.startswith(list(top_dirs)[0]) for n in zf.namelist()
                ):
                    prefix = list(top_dirs)[0] + "/"
                    _write_log(self._app_dir, f"跳过 zip 顶层目录: {prefix}")

                for name in zf.namelist():
                    if name.endswith("/"):
                        continue
                    rel_name = name
                    if prefix and rel_name.startswith(prefix):
                        rel_name = rel_name[len(prefix):]

                    target = os.path.normpath(os.path.join(extract_dir, rel_name))
                    if not target.startswith(os.path.normpath(extract_dir)):
                        _write_log(self._app_dir, f"跳过越界路径: {name}")
                        continue

                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with zf.open(name) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)

            _write_log(self._app_dir, f"解压完成: {extract_dir}")
            return True

        except (zipfile.BadZipFile, OSError) as e:
            _write_log(self._app_dir, f"解压失败: {e}")
            return False

    # ── 预处理排除 ──────────────────────────────────────────

    def _prepare_update_files(self, extract_dir: str):
        """
        从 extracted/ 中删除受保护文件，使 xcopy 时直通。
        规则从 config/update_exclude.json 读取，不存在时用默认值。
        """
        exclude = self._load_exclude_config()
        _write_log(self._app_dir, f"预处理排除受保护文件...")

        # 1. 删除受保护目录（如 data/）
        for d in exclude.get("protected_dirs", []):
            target = os.path.join(extract_dir, d)
            if os.path.exists(target):
                shutil.rmtree(target)
                _write_log(self._app_dir, f"  排除目录: {d}/")

        # 2. 删除受保护的配置文件
        for cfg in exclude.get("protected_files", []):
            target = os.path.join(extract_dir, cfg)
            if os.path.exists(target):
                os.remove(target)
                _write_log(self._app_dir, f"  排除文件: {cfg}")

        # 3. 删除受保护的日志文件
        for log_name in exclude.get("protected_logs", []):
            target = os.path.join(extract_dir, log_name)
            if os.path.exists(target):
                os.remove(target)
                _write_log(self._app_dir, f"  排除日志: {log_name}")

        # 4. 保留 input/ 中已存在的文件（用户可能修改过）
        if exclude.get("preserve_existing_inputs", True):
            input_extracted = os.path.join(extract_dir, "input")
            input_app = os.path.join(self._app_dir, "input")
            if os.path.exists(input_extracted) and os.path.exists(input_app):
                for root, _dirs, files in os.walk(input_extracted):
                    for f in files:
                        rel = os.path.relpath(os.path.join(root, f), input_extracted)
                        dst = os.path.join(input_app, rel)
                        if os.path.exists(dst):
                            os.remove(os.path.join(root, f))
                            _write_log(self._app_dir, f"  保留已有输入文件: input/{rel}")

        _write_log(self._app_dir, "预处理完成")

    # ── 生成 update.bat ─────────────────────────────────────

    def _write_update_bat(self, extract_dir: str) -> str:
        """
        生成 update.bat，写入 _update_temp_{random}/ 目录。
        bat 逻辑：等待当前程序退出 → xcopy → 重启 → 自删
        """
        exe_name = self._exe_name
        bat_path = os.path.join(self._update_dir, "update.bat")
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

        # extract_dir 是 _update_temp_{random}/extracted/
        # bat 在 _update_temp_{random}/update.bat
        # APP_DIR = %~dp0..  = _update_temp_{random}/../ = APP_DIR
        #
        # 注意: app_dir 可能包含中文或空格，用引号包裹
        log_file = os.path.join(self._app_dir, LOG_FILE)

        content = f"""@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

:: ==========================================================
:: H3C 自动更新脚本 — 生成于 {timestamp}
:: ==========================================================

set "LOG={log_file}"

echo [%DATE% %TIME%] === Bat 更新脚本启动 === >> "%LOG%"

:: 1. 等待 {exe_name} 完全退出
:WAIT
tasklist /FI "IMAGENAME eq {exe_name}" 2>NUL | find /I "{exe_name}" >NUL
if "!ERRORLEVEL!"=="0" (
    timeout /t 2 /nobreak >nul
    goto WAIT
)
timeout /t 3 /nobreak >nul
echo [%DATE% %TIME%] {exe_name} 已退出，开始复制文件 >> "%LOG%"

:: 2. xcopy 替换文件（受保护文件已在 Python 侧预处理中删除）
xcopy "%~dp0extracted\\*" "%~dp0..\\" /s /e /y >> "%LOG%" 2>&1
echo [%DATE% %TIME%] 文件复制完成 >> "%LOG%"

:: 3. 重启新版程序（临时目录由下次启动时自动清理）
echo [%DATE% %TIME%] 启动新版程序 >> "%LOG%"
start "" /D "%~dp0.." "%~dp0..\\{exe_name}"

:: 4. 自删除
(goto) 2>nul & del "%~f0"
"""
        try:
            with open(bat_path, "w", encoding="utf-8") as f:
                f.write(content)
            _write_log(self._app_dir, f"update.bat 已生成: {bat_path}")
        except OSError as e:
            _write_log(self._app_dir, f"生成 update.bat 失败: {e}")
            raise

        return bat_path

    # ── 启动 bat + 退出 ─────────────────────────────────────

    def launch_update_bat(self):
        """启动 update.bat（在主程序退出前调用）"""
        bat_path = os.path.join(self._update_dir, "update.bat")
        if not os.path.exists(bat_path):
            _write_log(self._app_dir, f"update.bat 不存在: {bat_path}")
            return

        _write_log(self._app_dir, "启动 update.bat")
        try:
            import subprocess
            subprocess.Popen(
                [bat_path],
                cwd=self._app_dir,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError as e:
            _write_log(self._app_dir, f"启动 update.bat 失败: {e}")

    # ── 清理 ────────────────────────────────────────────────

    def _cleanup_update_dir(self):
        """删除 _update_temp_* 目录"""
        if hasattr(self, '_update_dir') and os.path.exists(self._update_dir):
            try:
                shutil.rmtree(self._update_dir)
                _write_log(self._app_dir, f"已清理临时目录: {self._update_dir}")
            except OSError as e:
                _write_log(self._app_dir, f"清理临时目录失败: {e}")

    def get_update_dir(self) -> str:
        """返回当前更新临时目录路径"""
        return getattr(self, '_update_dir', '')

    # ── 启动时清理残留 ──────────────────────────────────────

    @staticmethod
    def clean_stale_temp_dirs(app_dir: str):
        """
        启动时调用，清理上次更新可能残留的 _update_temp_* 目录。
        """
        try:
            for item in os.listdir(app_dir):
                if item.startswith("_update_temp_") and os.path.isdir(
                        os.path.join(app_dir, item)):
                    try:
                        shutil.rmtree(os.path.join(app_dir, item))
                        _write_log(app_dir, f"清理残留: {item}")
                    except OSError:
                        pass
        except OSError:
            pass
