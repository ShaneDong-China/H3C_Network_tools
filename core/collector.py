"""
H3C 诊断信息采集器
- detect(): 设备状态检测（SSH + 正则解析）
- collect_diag(): 诊断信息采集（终端文本直接捕获）
"""
import re
import time
import json
import struct
from datetime import datetime
from pathlib import Path
from typing import Optional, Callable

from core.ssh_client import H3CSshClient, H3CClientError


# ── 状态检测命令 ──
# 注意：保持精简——命令过多/过慢会拖长检测时间
# sysname 从 display version 提取，不单独发命令
# 状态检测命令——尽量精简以免拖慢检测时间
# 设备名从 SSH 登录提示符 <xxxx> 提取，无需额外命令
DETECT_COMMANDS = [
    "display version",
    "display device",
    "display cpu-usage",
    "display memory",
    "display device manuinfo",
]

# ── 诊断采集交互式命令 ──
# (命令, [(触发文本, 回复), ...])
DIAG_INTERACTIVE = (
    "display diagnostic-information",
    [
        ("[Y/N]", "N"),
        ("Y=save, N=display", "N"),
        ("Y/n", "N"),
    ],
)

# ── 解析正则 ──
RE_HOSTNAME = re.compile(r'(?:sysname|Sysname)[:\s]*(\S+)', re.I)
RE_MODEL = re.compile(r'H3C\s+([\w-]+(?:\s+[\w-]+)*)\s+uptime\b', re.I)
RE_MODEL_DEVICE = re.compile(r'^\s*\d+\s+(\S+)\s+(?:Master|Standby|Normal)', re.MULTILINE)
RE_VERSION = re.compile(r'Version\s+([\d.]+)', re.I)
RE_CPU = re.compile(r'(\d+)%\s+in\s+last\s+5\s+minutes', re.I)
RE_MEM_FREE = re.compile(r'^Mem:.*?(\d+\.?\d*)%', re.I | re.MULTILINE)
RE_SERIAL = re.compile(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', re.I)

# 设备类型常量（与 analyzer.py 同步）
DEVICE_TYPE_SECURITY = "security"
DEVICE_TYPE_SWITCH_ROUTER = "switch_router"


def _classify_device_type(model: str) -> str:
    """根据型号名称识别设备类型"""
    ml = model.lower().strip()
    if ml.startswith("secpath"):
        return "security"
    # 交换机/路由器统一归为路由交换
    return "switch_router"

# 设备提示符正则（字节版）
_PROMPT_PATTERN = re.compile(rb'^[<\[][\w.&\-@/]+[>\]](?:\s*)$')


def _learn_prompt(data: bytes):
    """从 shell 输出中动态学习提示符

    取最后一行，如果以 > 或 ] 结尾，提取为提示符。
    返回 (pattern, hostname)，失败时返回 (宽松正则, "")。

    宽松正则匹配任何 <...> 或 [...] 结尾的行，防止学习阶段
    数据不干净导致精确匹配失败。
    """
    lines = data.split(b"\n")
    last_prompt = _PROMPT_PATTERN
    hostname = ""

    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        if line[-1:] in (b">", b"]"):
            prompt_str = line.decode("utf-8", errors="replace")
            # 精确匹配（原逻辑）
            escaped = re.escape(prompt_str)
            pattern = re.compile(rb"^" + escaped.encode() + rb"\s*$")
            # 从 <hostname> 或 [hostname] 中提取设备名，保留 RBM_P<name> 等高可用前缀
            m = re.search(r'[<\[][\w.&\-@/]+[>\]]', prompt_str)
            if m:
                name_in_brackets = m.group(0).strip("<>[] ").strip()
                # 捕获括号前的上下文前缀，如 RBM_P<CK_FW5000_01> → RBM_P
                prefix = prompt_str[:m.start()].strip()
                hostname = f"{prefix}_{name_in_brackets}" if prefix else name_in_brackets
            last_prompt = pattern
            # 有 hostname 就返回精确匹配，否则继续找更好的行
            if hostname:
                return pattern, hostname

    # 没有找到精确 hostname，用宽松正则兜底
    return last_prompt, hostname


def _sanitize_filename(name: str) -> str:
    """清理文件名中的特殊字符"""
    return re.sub(r'[\\/:*?"<>|]', "-", name.replace(" ", "-"))


# ═════════════════════════════════════════════════════
#  诊断信息采集函数
# ═════════════════════════════════════════════════════

def collect_diag(ip: str, port: int,
                 username: str, password: str,
                 output_dir: str,
                 device_name: str = "",
                 timestamp: str = "",
                 timeout: int = 300,
                 progress_callback: Optional[Callable] = None) -> dict:
    """采集诊断信息（终端文本直接捕获）

    流程:
    1. SSH 连接
    2. 关闭分页 → 动态学习提示符
    3. 发送 display diagnostic-information → 回复 N（终端输出）
    4. 二进制流实时写入文件
    5. 提示符检测 + 三重超时退出

    Args:
        ip: 设备 IP
        port: SSH 端口
        username: SSH 用户
        password: SSH 密码
        output_dir: 输出目录（如 data/auto/）
        device_name: 设备名称（用于文件名）
        timestamp: 时间戳（用于文件名，如 20260602-161650）
        timeout: 总超时秒数（默认 900=15min）
        progress_callback: 进度回调

    Returns:
        {status: "success"|"failed", file_path, file_size,
         duration_seconds, error}
    """
    result = {
        "status": "failed",
        "file_path": None,
        "file_size": None,
        "duration_seconds": 0,
        "error": None,
    }
    start_ts = time.time()

    # ── 输出目录（先建好，文件名等登录拿到 hostname 再定）──
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = timestamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    file_path = None  # 登录后填充

    # ── SSH 连接 ──
    client = H3CSshClient(ip, port, username, password, timeout=30)
    try:
        if progress_callback:
            progress_callback(f"[{ip}] 🔌 SSH 连接中...")
        client.connect()
    except Exception as e:
        result["error"] = f"SSH连接失败: {e}"
        return result

    shell = client._shell

    # ── 关闭分页 ──
    if progress_callback:
        progress_callback(f"[{ip}] 关闭分页...")
    shell.send(b"screen-length disable\n")
    time.sleep(0.5)
    # 清空回显
    init_data = b""
    deadline_init = time.time() + 5
    while time.time() < deadline_init:
        if shell.recv_ready():
            init_data += shell.recv(4096)
        else:
            time.sleep(0.1)
            if init_data:
                break

    # ── 学习提示符 ──
    shell.send(b"\n")
    time.sleep(0.3)
    prompt_data = init_data
    try:
        while shell.recv_ready():
            prompt_data += shell.recv(4096)
    except Exception:
        pass
    learned_prompt, hostname_from_prompt = _learn_prompt(prompt_data if prompt_data else b"")
    # 从提示符提取的设备名优先，其次调用方传入的 device_name（过滤 N/A），最后用 IP
    name_source = hostname_from_prompt
    if not name_source:
        name_source = device_name if device_name and device_name != "N/A" else ip
    safe_name = _sanitize_filename(name_source)
    file_path = str(out_dir / f"{ts}_{safe_name}_{ip}_diag.txt")
    if progress_callback:
        name_info = hostname_from_prompt or (device_name if device_name != "N/A" else "") or ip
        progress_callback(f"[{ip}] 提示符已学习（{name_info}）")

    # ── 发送采集命令 ──
    if progress_callback:
        progress_callback(f"[{ip}] 📡 正在采集诊断信息...")
    shell.send(b"display diagnostic-information\n")

    # ── 实时捕获循环 ──
    buffer = b""
    y_n_count = 0
    YN_WINDOW = 200  # Y/N 检测滑动窗口
    SILENT_TIMEOUT = 120  # 数据静默超时（秒）
    PROMPT_WAIT = 1.5  # 提示符后等待确认（秒）
    RECV_TIMEOUT = 5  # recv 块超时（秒）
    MAX_YN_REPLIES = 3
    STAGNANT_CHECK = 30  # 文件停滞检测间隔（秒）
    STAGNANT_LIMIT = 90  # 文件大小不增长持续多久算停滞（秒）

    last_data_time = time.time()
    last_stagnant_check = time.time()
    last_file_size = 0
    size_stagnant_since = None
    prompt_seen_at = None
    total_deadline = time.time() + timeout

    # 备用提示符（学习失败时使用）
    fallback_prompt = _PROMPT_PATTERN

    try:
        with open(file_path, "wb") as f:
            while time.time() < total_deadline:
                # ── 检查静默超时 ──
                if time.time() - last_data_time > SILENT_TIMEOUT:
                    result["error"] = f"数据静默超时（{SILENT_TIMEOUT}秒无数据）"
                    break

                # ── 文件停滞检测（大小不再增长 → 采集完成） ──
                if time.time() - last_stagnant_check > STAGNANT_CHECK:
                    last_stagnant_check = time.time()
                    current_size = f.tell()
                    if current_size == last_file_size:
                        if size_stagnant_since is None:
                            size_stagnant_since = time.time()
                        elif time.time() - size_stagnant_since > STAGNANT_LIMIT:
                            result["status"] = "success"
                            break
                    else:
                        size_stagnant_since = None
                    last_file_size = current_size

                # ── 读取数据 ──
                data_received = False
                data_deadline = time.time() + RECV_TIMEOUT
                while time.time() < data_deadline:
                    if shell.recv_ready():
                        try:
                            chunk = shell.recv(4096)
                            if chunk:
                                f.write(chunk)
                                f.flush()
                                buffer += chunk
                                last_data_time = time.time()
                                data_received = True
                                prompt_seen_at = None  # 收到新数据，重置提示符计时
                        except Exception as e:
                            result["error"] = f"数据读取异常: {e}"
                            data_received = True  # 避免死循环
                        break
                    else:
                        time.sleep(0.05)

                if not data_received:
                    # recv 超时，检查是否需要结束
                    if prompt_seen_at is not None:
                        if time.time() - prompt_seen_at >= PROMPT_WAIT:
                            # 提示符 + 静默足够久 → 采集完成
                            result["status"] = "success"
                            break
                    continue

                # ── Y/N 提示检测（滑动窗口 200 字节） ──
                if y_n_count < MAX_YN_REPLIES:
                    window = buffer[-YN_WINDOW:].lower()
                    if (b"[y/n]" in window or b"y=save, n=display" in window
                            or b"y/n" in window):
                        shell.send(b"N\n")
                        y_n_count += 1
                        # 清除匹配窗口，避免重复触发
                        if len(buffer) > YN_WINDOW:
                            buffer = buffer[:-YN_WINDOW]
                        else:
                            buffer = b""
                        if progress_callback:
                            progress_callback(
                                f"[{ip}] 回复 N（第{y_n_count}次）")
                        continue

                # ── 提示符检测 ──
                # 限制缓冲区大小，只扫描最近 4096 字节
                scan_buf = buffer[-4096:]
                lines = scan_buf.split(b"\n")
                matched = False
                for line in reversed(lines):
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if learned_prompt.search(stripped):
                        matched = True
                        break
                    if fallback_prompt.search(stripped):
                        matched = True
                        break

                if matched:
                    if prompt_seen_at is None:
                        prompt_seen_at = time.time()
                else:
                    prompt_seen_at = None

        # 循环结束（正常或超时）
        if result["status"] != "success":
            result["error"] = result.get("error") or "采集超时"

    except Exception as e:
        result["error"] = f"采集异常: {e}"

    # ── 关闭连接 ──
    try:
        client.close()
    except Exception:
        pass

    # ── 填写结果 ──
    result["duration_seconds"] = round(time.time() - start_ts)
    if file_path:
        fp = Path(file_path)
        if fp.exists() and fp.stat().st_size > 0:
            result["file_path"] = file_path
            result["file_size"] = fp.stat().st_size
            if result["status"] != "success":
                result["status"] = "failed"
        else:
            result["status"] = "failed"
            result["error"] = result.get("error") or "文件为空或不存在"

    if progress_callback:
        icon = "✅" if result["status"] == "success" else "❌"
        size_str = f" ({result['file_size'] / 1024:.1f} KB)" if result["file_size"] else ""
        progress_callback(
            f"[{ip}] {icon} 采集{result['status']}{size_str}")

    return result


# ═════════════════════════════════════════════════════
#  设备状态检测
# ═════════════════════════════════════════════════════

def parse_device_info(outputs: dict) -> dict:
    """解析设备信息输出"""
    info = {
        "hostname": "N/A", "model": "N/A", "version": "N/A",
        "cpu": "N/A", "memory": "N/A",
        "serial": "N/A", "status": "N/A",
    }

    for cmd, text in outputs.items():
        if not text:
            continue

        if "display device" in cmd:
            m = RE_MODEL_DEVICE.search(text)
            if m:
                info["model"] = m.group(1)

        if "display version" in cmd:
            if info["version"] == "N/A":
                m = RE_VERSION.search(text)
                if m:
                    ver = m.group(1)
                    sub = re.search(r',\s*\S+\s+(\S+)', text[m.end():], re.M)
                    sub_ver = sub.group(1).strip() if sub else ""
                    info["version"] = f"{ver}-{sub_ver}" if sub_ver else ver

        if "display device manuinfo" in cmd:
            m = RE_SERIAL.search(text)
            if m:
                info["serial"] = m.group(1)

        if "display cpu-usage" in cmd:
            matches = RE_CPU.findall(text)
            if matches:
                info["cpu"] = f"{matches[-1]}%"

        if "display memory" in cmd:
            m = RE_MEM_FREE.search(text)
            if m:
                free_pct = float(m.group(1))
                used_pct = round(100 - free_pct, 1)
                info["memory"] = f"{used_pct}%"

        m = RE_HOSTNAME.search(text)
        if m:
            info["hostname"] = m.group(1)

    # display version 型号覆盖 display device 的结果
    if "display version" in outputs and outputs["display version"]:
        m = RE_MODEL.search(outputs["display version"])
        if m:
            info["model"] = m.group(1)

    # 设备类型（从型号识别）
    info["type"] = _classify_device_type(info.get("model", ""))

    online_indicators = ["Uptime is", "CPU usage", "Memory"]
    if any(ind in str(outputs) for ind in online_indicators):
        info["status"] = "在线"
    else:
        info["status"] = "未知"

    return info


class DeviceCollector:
    """设备信息采集器（状态检测 + 文件校验）"""

    def __init__(self, result_dir: str = "data/result"):
        self.result_dir = Path(result_dir)

    def detect(self, host: str, port: int,
               username: str, password: str,
               timeout: int = 10,
               progress_callback: Optional[Callable] = None) -> dict:
        """设备状态检测"""
        if progress_callback:
            progress_callback(f"[{host}] 正在连接...")

        client = H3CSshClient(host, port, username, password, timeout=timeout)
        try:
            client.connect()
        except Exception as e:
            client.close()
            error_msg = str(e)
            status = "离线"
            if "认证失败" in error_msg:
                status = "认证失败"
            elif "超时" in error_msg:
                status = "连接超时"
            elif "不可达" in error_msg or "拒绝" in error_msg:
                status = "SSH不可达"
            if progress_callback:
                progress_callback(f"[{host}] ❌ {error_msg}")
            return {
                "hostname": "N/A", "model": "N/A", "version": "N/A",
                "cpu": "N/A", "memory": "N/A",
                "serial": "N/A", "status": status,
            }

        if progress_callback:
            progress_callback(f"[{host}] ✅ 连接成功，正在采集信息...")

        try:
            outputs = client.exec_commands(DETECT_COMMANDS, delay=0.05, timeout=10)
        except Exception as e:
            client.close()
            if progress_callback:
                progress_callback(f"[{host}] ❌ 命令执行失败: {e}")
            return {
                "hostname": "N/A", "model": "N/A", "version": "N/A",
                "cpu": "N/A", "memory": "N/A",
                "serial": "N/A", "status": "命令执行失败",
            }

        client.close()
        info = parse_device_info(outputs)
        # 用 SSH 登录提示符 <xxx> 中的设备名覆写入（更准确）
        shell_hostname = client.get_device_hostname()
        if shell_hostname:
            info["hostname"] = shell_hostname
        if progress_callback:
            status_icon = "✅" if info["status"] == "在线" else "⚠️"
            progress_callback(
                f"[{host}] {status_icon} 检测完成: "
                f"{info.get('model', 'N/A')} | "
                f"CPU:{info.get('cpu', 'N/A')} MEM:{info.get('memory', 'N/A')}")
        return info

    @staticmethod
    def verify_diag_file(file_path: str) -> dict:
        """校验诊断文件"""
        path = Path(file_path)
        if not path.exists():
            return {"valid": False, "error": "文件不存在"}
        try:
            # 二进制文件仅校验大小
            size = path.stat().st_size
            return {
                "valid": size > 0,
                "size": size,
                "size_kb": round(size / 1024, 1),
            }
        except Exception as e:
            return {"valid": False, "error": str(e)}
