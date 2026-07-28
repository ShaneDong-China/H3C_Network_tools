"""
H3C SSH 客户端
- 使用 Paramiko 连接 H3C 设备
- 兼容 ssh-rsa 算法（H3C 旧设备需要）
- 支持命令执行和 SFTP 文件传输
"""
import time
import re
import paramiko
import paramiko.transport as _pkt
import paramiko as _pmk
from cryptography.hazmat.primitives import hashes
from pathlib import Path
from typing import Optional


# ── Paramiko 5.x 兼容：H3C 旧设备需要 ssh-rsa ──
_PATCHED = False


def _patch_paramiko():
    """为 H3C 设备启用 ssh-rsa / ssh-dss 算法兼容"""
    global _PATCHED
    if _PATCHED:
        return
    _pkt.Transport._preferred_keys = _pkt.Transport._preferred_keys + ("ssh-rsa",)
    _pkt.Transport._preferred_pubkeys = _pkt.Transport._preferred_pubkeys + ("ssh-rsa",)
    if "ssh-rsa" not in _pkt.Transport._key_info:
        _pkt.Transport._key_info["ssh-rsa"] = _pmk.RSAKey
        _pkt.Transport._key_info["ssh-rsa-cert-v01@openssh.com"] = _pmk.RSAKey
    if "ssh-rsa" not in _pmk.RSAKey.HASHES:
        _pmk.RSAKey.HASHES["ssh-rsa"] = hashes.SHA1
        _pmk.RSAKey.HASHES["ssh-rsa-cert-v01@openssh.com"] = hashes.SHA1
    _PATCHED = True


class H3CClientError(Exception):
    """H3C SSH 客户端异常基类"""
    pass


class ConnectionTimeoutError(H3CClientError):
    """连接超时"""
    pass


class AuthenticationError(H3CClientError):
    """认证失败"""
    pass


class ConnectionRefusedError(H3CClientError):
    """SSH 不可达"""
    pass


class CommandError(H3CClientError):
    """命令执行错误"""
    pass


class H3CSshClient:
    """H3C SSH 客户端封装"""

    # H3C 设备提示符正则
    _PROMPT_RE = re.compile(r'[<\[][\w.&\-@/]+[>\]](?:\s*)$')
    # 错误提示
    _ERROR_RE = re.compile(r'^\s*\^', re.MULTILINE)

    def __init__(self, host: str, port: int = 22,
                 username: str = "admin", password: str = "",
                 timeout: int = 10):
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.timeout = timeout

        self._client: Optional[paramiko.SSHClient] = None
        self._sftp: Optional[paramiko.SFTPClient] = None
        self._shell: Optional[paramiko.Channel] = None

        _patch_paramiko()

    # ── 连接管理 ──

    @staticmethod
    def _extract_hostname(match_text: str) -> str:
        """从 <name> 或 [name] 的原始匹配文本中提取纯设备名"""
        # 先清掉 \r \n \t 等空白字符，再剥尖括号 / 方括号
        return match_text.strip().strip("<>[] ")

    def connect(self) -> None:
        """建立 SSH 连接并打开交互式 shell"""
        try:
            self._client = paramiko.SSHClient()
            self._client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            self._client.connect(
                self.host, port=self.port,
                username=self.username, password=self.password,
                timeout=self.timeout,
                look_for_keys=False, allow_agent=False,
                disabled_algorithms={'keys': []},
                banner_timeout=self.timeout,
                auth_timeout=self.timeout,
            )
        except paramiko.AuthenticationException:
            raise AuthenticationError(
                f"[{self.host}] 认证失败（用户名或密码错误）")
        except paramiko.SSHException as e:
            if "Error reading SSH protocol banner" in str(e):
                raise ConnectionRefusedError(
                    f"[{self.host}] SSH 不可达（端口 {self.port} 未开放）")
            raise ConnectionRefusedError(
                f"[{self.host}] SSH 连接失败: {e}")
        except OSError as e:
            if "Connection refused" in str(e):
                raise ConnectionRefusedError(
                    f"[{self.host}] SSH 不可达（端口 {self.port} 被拒绝）")
            if "Connection timed out" in str(e):
                raise ConnectionTimeoutError(
                    f"[{self.host}] 连接超时（{self.timeout}s）")
            raise ConnectionRefusedError(
                f"[{self.host}] 网络错误: {e}")

        self._device_hostname = ""

        try:
            self._shell = self._client.invoke_shell(
                term='vt100', width=120, height=40)
            self._shell.settimeout(self.timeout)
            # 从初始提示符 <xxx> 中提取设备名，避免单独发命令
            try:
                # ── 第一轮：发回车触发提示符 ──
                time.sleep(0.3)
                self._shell.send('\n')
                time.sleep(0.5)
                initial = b""
                while self._shell.recv_ready():
                    initial += self._shell.recv(4096)
                text = initial.decode('utf-8', errors='replace')
                m = re.search(r'[<\[][\w.&\-@/]+[>\]](?:\s*)$', text, re.MULTILINE)
                if m:
                    self._device_hostname = self._extract_hostname(m.group(0))
            except Exception:
                pass
            self._flush_shell()
            # 关闭分页，避免 --More-- 卡住命令
            self._shell.send('screen-length disable\n')
            time.sleep(0.3)
            # ── 第二轮：screen-length 回显中必然有提示符，作为第二次尝试 ──
            if not self._device_hostname:
                try:
                    after = b""
                    while self._shell.recv_ready():
                        after += self._shell.recv(4096)
                    text2 = after.decode('utf-8', errors='replace')
                    m = re.search(r'[<\[][\w.&\-@/]+[>\]](?:\s*)$', text2, re.MULTILINE)
                    if m:
                        self._device_hostname = self._extract_hostname(m.group(0))
                except Exception:
                    pass
            self._flush_shell()
        except Exception as e:
            self.close()
            raise H3CClientError(f"[{self.host}] Shell 打开失败: {e}")

    def close(self) -> None:
        """关闭连接"""
        try:
            if self._sftp:
                self._sftp.close()
        except Exception:
            pass
        self._sftp = None

        try:
            if self._shell:
                self._shell.close()
        except Exception:
            pass
        self._shell = None

        try:
            if self._client:
                self._client.close()
        except Exception:
            pass
        self._client = None

    @property
    def shell(self):
        return self._shell

    def get_device_hostname(self) -> str:
        """返回从 Shell 提示符提取的设备名"""
        return self._device_hostname

    @property
    def is_connected(self) -> bool:
        return (self._client is not None
                and self._shell is not None
                and self._shell.active)

    # ── 命令执行 ──

    def _flush_shell(self) -> None:
        """清空 shell 缓冲区"""
        if not self._shell:
            return
        try:
            while self._shell.recv_ready():
                self._shell.recv(4096)
        except Exception:
            pass

    def exec_command(self, command: str, timeout: int = 30,
                     prompt_wait: float = 0.1,
                     responses: list = None) -> str:
        """在设备上执行一条命令并返回输出

        Args:
            command: CLI 命令
            timeout: 最大等待时间（秒）
            prompt_wait: 提示符出现后的额外等待时间（秒）
            responses: [(trigger_substring, reply), ...]
                当输出中出现 trigger_substring 时发送 reply（每个 trigger 仅触发一次）

        Returns:
            命令输出文本
        """
        if not self.is_connected:
            raise H3CClientError(f"[{self.host}] SSH 未连接")

        self._flush_shell()
        self._shell.send(command + '\n')

        output = ""
        deadline = time.time() + timeout
        prompt_detected = False
        used_responses = set()

        while time.time() < deadline:
            if self._shell.recv_ready():
                try:
                    data = self._shell.recv(65536)
                    text = data.decode('utf-8', errors='replace')
                    output += text
                except Exception:
                    break

                # 检测 --More-- 并自动翻页
                if '---- More ----' in output:
                    self._shell.send(' ')
                    output = output.rstrip().rsplit('---- More ----', 1)[0]

                # 交互式响应（检测到 trigger 时发送 reply）
                if responses:
                    for i, (trigger, reply) in enumerate(responses):
                        if i in used_responses:
                            continue
                        if trigger in output:
                            used_responses.add(i)
                            self._shell.send(reply + '\n')

                # 检测提示符
                lines = output.strip().split('\n')
                for line in reversed(lines):
                    line = line.strip()
                    if self._PROMPT_RE.search(line):
                        prompt_detected = True
                        break

                if prompt_detected:
                    time.sleep(prompt_wait)
                    # 再读一次收尾
                    while self._shell.recv_ready():
                        try:
                            data = self._shell.recv(65536)
                            output += data.decode('utf-8', errors='replace')
                        except Exception:
                            break
                    break
            else:
                time.sleep(0.1)

        # 清理回声和提示符
        output = self._clean_output(command, output)
        return output

    def exec_commands(self, commands: list,
                      delay: float = 0.1,
                      timeout: int = 30) -> dict:
        """批量执行命令

        Args:
            commands: 命令列表
            delay: 命令间延迟（秒）
            timeout: 每条命令超时（秒）

        Returns:
            {命令: 输出} 字典
        """
        results = {}
        for cmd in commands:
            if not cmd.strip():
                continue
            time.sleep(delay)
            output = self.exec_command(cmd.strip(), timeout=timeout)
            results[cmd.strip()] = output
        return results

    def _clean_output(self, command: str, raw: str) -> str:
        """清理原始输出，去掉命令回声和提示符"""
        lines = raw.split('\n')
        cleaned = []

        # 去掉第一行（命令回声）
        start_idx = 0
        for i, line in enumerate(lines):
            if line.strip() and not self._PROMPT_RE.match(line.strip()):
                if command.strip() not in line:
                    start_idx = i
                    break
            # 如果第一行包含命令，跳过
            if command.strip() in line:
                start_idx = i + 1
                break

        for line in lines[start_idx:]:
            stripped = line.strip()
            if not stripped:
                cleaned.append(line)
                continue
            # 去掉末尾的提示符
            if self._PROMPT_RE.fullmatch(stripped):
                continue
            # 去掉以 -- More -- 开头的行
            if stripped.startswith('---- More'):
                continue
            cleaned.append(line.rstrip())

        return '\n'.join(cleaned).strip()

    # ── SFTP 文件操作 ──

    def _ensure_sftp(self) -> paramiko.SFTPClient:
        """确保 SFTP 会话已打开"""
        if self._sftp is None or self._sftp.sock is None:
            if self._client is None:
                raise H3CClientError(f"[{self.host}] SSH 未连接")
            self._sftp = self._client.open_sftp()
        return self._sftp

    def download_file(self, remote_path: str, local_path: str,
                      progress_callback=None) -> Path:
        """通过 SFTP 下载文件

        Args:
            remote_path: 设备上的文件路径
            local_path: 本地保存路径
            progress_callback: 进度回调函数(bytes_downloaded, total_bytes)

        Returns:
            本地文件路径
        """
        sftp = self._ensure_sftp()
        local = Path(local_path)
        local.parent.mkdir(parents=True, exist_ok=True)

        try:
            stat = sftp.stat(remote_path)
            total = stat.st_size
        except Exception:
            total = 0

        # 带进度的下载
        with open(str(local), 'wb') as f:

            def _callback(downloaded, total_size):
                if progress_callback:
                    progress_callback(downloaded, total_size)

            sftp.get(remote_path, str(local), callback=_callback)

        return local

    def delete_file(self, remote_path: str) -> bool:
        """删除设备上的文件"""
        try:
            sftp = self._ensure_sftp()
            sftp.remove(remote_path)
            return True
        except Exception:
            return False

    def file_exists(self, remote_path: str) -> bool:
        """检查设备上文件是否存在"""
        try:
            sftp = self._ensure_sftp()
            sftp.stat(remote_path)
            return True
        except Exception:
            return False

    def list_files(self, remote_dir: str = ".") -> list:
        """列出设备目录下的文件"""
        sftp = self._ensure_sftp()
        return sftp.listdir_attr(remote_dir)
