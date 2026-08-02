"""
正则表达式常量（共享模块）

消除 collector.py 和 analyzer.py 之间的重复定义。
所有正则保持与原文件完全一致的行为。
"""
import re

# ── 设备基础信息 ──

RE_HOSTNAME = re.compile(r'(?:sysname|Sysname)[:\s]*(\S+)', re.I)
RE_MODEL = re.compile(r'H3C\s+([\w-]+(?:\s+[\w-]+)*)\s+uptime\b', re.I)
RE_MODEL_DEVICE = re.compile(
    r'^\s*\d+\s+(\S+)\s+(?:Master|Standby|Normal)', re.MULTILINE)
RE_VERSION = re.compile(r'Version\s+([\d.]+)', re.I)
RE_SERIAL = re.compile(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', re.I)
RE_UPTIME = re.compile(r'uptime\s+is\s+(.+?)(?:,|\s*$)', re.I)
RE_SOFTWARE_VER = re.compile(
    r'Software\s+Version[:\s]+([\d\w.]+(?:Release\S+)?)', re.I)

# ── 硬件状态 ──

RE_CPU = re.compile(r'(\d+)%\s+in\s+last\s+5\s+minutes', re.I)
RE_MEM_FREE = re.compile(r'^Mem:.*?(\d+\.?\d*)%', re.I | re.MULTILINE)

# ── 设备提示符 ──

PROMPT_PATTERN = re.compile(rb'^[<\[][\w.&\-@/]+[>\]](?:\s*)$')
PROMPT_PATTERN_STR = re.compile(r'[<\[][\w.&\-@/]+[>\]](?:\s*)$')
