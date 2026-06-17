#!/usr/bin/env python3
"""
Updater - H3C 网络工具更新器

职责：
  1. 等待主程序退出
  2. 解压新版 zip
  3. 逐文件覆盖（跳过受保护目录）
  4. 更新 version.json
  5. 清理临时文件
  6. 启动 Launcher

通信：通过 .update_pending.json 接收 Launcher 的指令
"""
import json
import os
import sys
import shutil
import zipfile
import subprocess
import time
import logging

# ──────────────────────────────────────────────
# 日志（写入文件，不弹窗）
# ──────────────────────────────────────────────
LOG_FILE = os.path.join(
    os.path.dirname(os.path.abspath(sys.argv[0])),
    "_update_log.txt",
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("Updater")

# ──────────────────────────────────────────────
# 常量
# ──────────────────────────────────────────────
APP_DIR = os.path.dirname(os.path.abspath(sys.argv[0]))
UPDATE_PENDING = os.path.join(APP_DIR, ".update_pending.json")
VERSION_FILE   = os.path.join(APP_DIR, "config", "version.json")
LAUNCHER_EXE   = os.path.join(APP_DIR, "Launcher.exe")
MAIN_EXE       = os.path.join(APP_DIR, "H3C_Network_Tools.exe")

# 受保护目录/文件（不覆盖）
PROTECTED_PATHS = [
    "data",
    "input",
    "_backup",
    "_downloads",
    ".crash_check",
    ".update_pending.json",
]

# 受保护的用户配置文件（不覆盖）
PROTECTED_CONFIG_FILES = [
    "ui_config.json",
    "window_config.json",
    "version.json",
]

# 最大等待主程序退出的时间（秒）
WAIT_TIMEOUT = 60

# ──────────────────────────────────────────────
# Windows 弹窗（ctypes，无需 PySide6）
# ──────────────────────────────────────────────
def _message_box(title, text, is_error=True):
    """使用 Windows API 弹窗"""
    try:
        import ctypes
        icon = 0x10 if is_error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, text, title, icon)
    except Exception:
        log.error(f"弹窗失败: {title} - {text}")


def _is_process_running(pid):
    """检查进程是否还在运行（Windows）"""
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x400, False, pid)
        if not handle:
            return False
        exit_code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        kernel32.CloseHandle(handle)
        return exit_code.value == 259  # STILL_ACTIVE
    except Exception:
        return False


def _get_process_id_by_name(name):
    """通过进程名模糊匹配 PID（Windows）"""
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10,
        )
        pids = []
        for line in result.stdout.strip().splitlines():
            parts = line.strip('"').split('","')
            if len(parts) >= 2:
                try:
                    pids.append(int(parts[1]))
                except ValueError:
                    pass
        return pids
    except Exception:
        return []


# ──────────────────────────────────────────────
# 更新流程
# ──────────────────────────────────────────────
class Updater:
    def __init__(self):
        self.app_dir = APP_DIR
        self.update_info = {}
        self.temp_extract_dir = ""

    def run(self):
        log.info("=== Updater 启动 ===")

        # 1. 加载更新信息
        if not self._load_update_info():
            log.error("未找到更新信息，退出")
            return

        # 2. 等待主程序退出
        if not self._wait_main_exit():
            log.error("主程序未能在超时时间内退出")
            _message_box(
                "更新失败",
                "主程序未能在规定时间内退出，请手动关闭后重试。",
                is_error=True,
            )
            return

        # 3. 解压新版
        if not self._extract_zip():
            log.error("解压失败")
            _message_box(
                "更新失败",
                "解压更新包失败，文件可能已损坏。",
                is_error=True,
            )
            return

        # 4. 替换文件
        if not self._apply_update():
            log.error("文件替换失败，尝试回滚")
            _message_box(
                "更新失败",
                "文件替换失败，正在尝试自动回滚到上一个版本...",
                is_error=True,
            )
            self._rollback()
            return

        # 5. 更新 version.json
        self._update_version()

        # 6. 清理
        self._cleanup()

        log.info("更新成功")

        # 7. 启动 Launcher
        self._start_launcher()

    def _load_update_info(self) -> bool:
        """加载 .update_pending.json"""
        if not os.path.exists(UPDATE_PENDING):
            log.error(f"文件不存在: {UPDATE_PENDING}")
            return False
        try:
            with open(UPDATE_PENDING, "r", encoding="utf-8") as f:
                self.update_info = json.load(f)
            log.info(f"更新信息: {json.dumps(self.update_info, ensure_ascii=False)}")
            return True
        except (json.JSONDecodeError, OSError) as e:
            log.error(f"读取更新信息失败: {e}")
            return False

    def _wait_main_exit(self) -> bool:
        """等待主程序（及 Launcher）完全退出"""
        log.info("等待主程序退出...")

        # 先等 Launcher.exe 退出（它启动了本进程后应该很快退出）
        time.sleep(1)

        # 检查主程序是否在运行
        for prog_name in ["H3C_Network_Tools.exe", "main.exe", "main.py"]:
            deadline = time.time() + WAIT_TIMEOUT
            while time.time() < deadline:
                pids = _get_process_id_by_name(prog_name)
                pids = [p for p in pids if p != os.getpid()]
                if not pids:
                    break
                log.info(f"等待 {prog_name} (PID: {pids}) 退出...")
                time.sleep(2)

        # 额外等待，确保文件句柄释放
        time.sleep(1)
        log.info("主程序已退出")
        return True

    def _extract_zip(self) -> bool:
        """解压 zip 到临时目录"""
        zip_path = self.update_info.get("download_path", "")
        if not zip_path or not os.path.exists(zip_path):
            log.error(f"更新包不存在: {zip_path}")
            return False

        self.temp_extract_dir = os.path.join(
            os.path.dirname(zip_path),
            "_extracted",
        )

        # 清理旧的临时目录
        if os.path.exists(self.temp_extract_dir):
            try:
                shutil.rmtree(self.temp_extract_dir)
            except OSError as e:
                log.error(f"清理临时目录失败: {e}")

        try:
            os.makedirs(self.temp_extract_dir, exist_ok=True)
            log.info(f"解压到: {self.temp_extract_dir}")

            with zipfile.ZipFile(zip_path, "r") as zf:
                # 检查 zip 中是否包含顶层目录
                top_dirs = set()
                for name in zf.namelist():
                    parts = name.replace("\\", "/").split("/")
                    if parts[0]:
                        top_dirs.add(parts[0])

                # 如果 zip 根目录只有一个顶层目录（例如 H3C_Network_Tools/）
                # 则提取时跳过这个顶层目录
                prefix = ""
                if len(top_dirs) == 1 and all(
                    n.startswith(list(top_dirs)[0]) for n in zf.namelist()
                ):
                    prefix = list(top_dirs)[0] + "/"
                    log.info(f"检测到顶层目录，跳过前缀: {prefix}")

                for name in zf.namelist():
                    # 跳过目录项
                    if name.endswith("/"):
                        continue
                    # 跳过前缀
                    rel_name = name
                    if prefix and rel_name.startswith(prefix):
                        rel_name = rel_name[len(prefix):]

                    target_path = os.path.normpath(
                        os.path.join(self.temp_extract_dir, rel_name)
                    )
                    # 路径穿越防护
                    if not target_path.startswith(
                        os.path.normpath(self.temp_extract_dir)
                    ):
                        log.warning(f"跳过越界路径: {name}")
                        continue

                    os.makedirs(os.path.dirname(target_path), exist_ok=True)
                    with zf.open(name) as src, open(target_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)

            log.info("解压完成")
            return True

        except (zipfile.BadZipFile, OSError) as e:
            log.error(f"解压失败: {e}")
            return False

    def _is_protected(self, rel_path: str) -> bool:
        """
        判断路径是否受保护（不应该被覆盖）
        rel_path: 相对于 APP_DIR 的路径，统一用正斜杠
        """
        norm = os.path.normpath(rel_path).replace("\\", "/").rstrip("/")

        # 检查受保护目录（匹配前缀）
        for p in PROTECTED_PATHS:
            pp = os.path.normpath(p).replace("\\", "/").rstrip("/")
            if norm == pp or norm.startswith(pp + "/"):
                return True

        # 检查受保护配置文件
        for p in PROTECTED_CONFIG_FILES:
            if norm == f"config/{p}" or norm.endswith(f"/{p}"):
                return True

        # 检查带扩展名的标记文件
        if norm.startswith("."):
            return True

        return False

    def _apply_update(self) -> bool:
        """将解压的文件复制到 APP_DIR（跳过受保护文件）"""
        if not self.temp_extract_dir or not os.path.exists(self.temp_extract_dir):
            log.error("临时目录不存在")
            return False

        log.info("开始替换文件...")
        success = True
        replaced_count = 0
        skipped_count = 0

        for root, dirs, files in os.walk(self.temp_extract_dir):
            for name in files:
                src_path = os.path.join(root, name)
                rel_path = os.path.relpath(src_path, self.temp_extract_dir)
                dst_path = os.path.join(self.app_dir, rel_path)

                # 检查是否受保护
                if self._is_protected(rel_path):
                    log.info(f"跳过受保护文件: {rel_path}")
                    skipped_count += 1
                    continue

                try:
                    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
                    shutil.copy2(src_path, dst_path)
                    replaced_count += 1
                except OSError as e:
                    log.error(f"替换失败 {rel_path}: {e}")
                    success = False

        log.info(f"替换完成: {replaced_count} 个文件已更新, {skipped_count} 个已跳过")
        return success

    def _update_version(self):
        """更新本地 version.json 中的版本号"""
        new_ver = self.update_info.get("new_version", "")
        if not new_ver:
            log.warning("没有新版本号信息，跳过 version.json 更新")
            return

        try:
            data = {}
            if os.path.exists(VERSION_FILE):
                with open(VERSION_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)

            data["version"] = new_ver
            data["release_date"] = time.strftime("%Y-%m-%d")

            with open(VERSION_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            log.info(f"版本已更新: {new_ver}")
        except OSError as e:
            log.error(f"更新 version.json 失败: {e}")

    def _rollback(self):
        """从 _backup 恢复（应急）"""
        backup_dir = os.path.join(APP_DIR, "_backup")
        if not os.path.exists(backup_dir):
            log.error("没有备份可恢复")
            _message_box(
                "更新失败",
                "更新失败且没有可用备份，请重新安装程序。",
                is_error=True,
            )
            return

        try:
            for item in os.listdir(backup_dir):
                src = os.path.join(backup_dir, item)
                dst = os.path.join(APP_DIR, item)
                if self._is_protected(item):
                    continue
                if os.path.isdir(src):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst, ignore_dangling_symlinks=True)
                else:
                    shutil.copy2(src, dst)

            log.info("回滚成功")
            _message_box(
                "已回滚",
                "更新失败，已自动回滚到上一个版本。\n程序即将启动。",
                is_error=False,
            )
        except OSError as e:
            log.error(f"回滚失败: {e}")
            _message_box(
                "回滚失败",
                f"自动回滚失败: {e}\n请重新安装程序。",
                is_error=True,
            )

    def _cleanup(self):
        """清理临时文件"""
        # 删除下载的 zip
        zip_path = self.update_info.get("download_path", "")
        if zip_path and os.path.exists(zip_path):
            try:
                os.remove(zip_path)
                log.info("已删除下载的 zip 文件")
            except OSError as e:
                log.warning(f"删除 zip 文件失败: {e}")

        # 删除解压目录
        if self.temp_extract_dir and os.path.exists(self.temp_extract_dir):
            try:
                shutil.rmtree(self.temp_extract_dir)
                log.info("已删除临时解压目录")
            except OSError as e:
                log.warning(f"删除临时目录失败: {e}")

        # 删除更新挂起标记
        if os.path.exists(UPDATE_PENDING):
            try:
                os.remove(UPDATE_PENDING)
                log.info("已删除更新挂起标记")
            except OSError as e:
                log.warning(f"删除更新标记失败: {e}")

    def _start_launcher(self):
        """启动 Launcher.exe"""
        if os.path.exists(LAUNCHER_EXE):
            log.info("启动 Launcher.exe")
            try:
                subprocess.Popen(
                    [LAUNCHER_EXE],
                    cwd=APP_DIR,
                )
                return
            except OSError as e:
                log.error(f"启动 Launcher 失败: {e}")

        # 兜底：直接启动主程序
        if os.path.exists(MAIN_EXE):
            log.info("启动 H3C_Network_Tools.exe（兜底）")
            try:
                subprocess.Popen(
                    [MAIN_EXE],
                    cwd=APP_DIR,
                )
            except OSError as e:
                log.error(f"启动主程序失败: {e}")
                _message_box(
                    "启动失败",
                    f"无法启动程序: {e}",
                    is_error=True,
                )


# ──────────────────────────────────────────────
# 入口
# ──────────────────────────────────────────────
def main():
    # 检查命令行参数
    if "--version" in sys.argv:
        print("H3C Network Tools Updater v1.0.0")
        return

    updater = Updater()
    updater.run()


if __name__ == "__main__":
    main()
