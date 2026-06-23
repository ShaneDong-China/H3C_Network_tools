"""
诊断分析引擎

提供：
1. 基于规则的规则分析器（RuleBasedAnalyzer）— 兼容现有代码
2. 基于段落解析的结构化解析函数 — 用于分析页面的深度解析
"""
import re
from typing import List, Optional
from dataclasses import dataclass, field, asdict


# ═════════════════════════════════════════════════════
#  数据结构
# ═════════════════════════════════════════════════════

@dataclass
class AnalysisResult:
    """分析结果（兼容现有代码）"""
    device_ip: str = ""
    overall_status: str = "normal"
    summary: str = ""
    issues: List[dict] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    raw_analyzer: str = "rule-based"


# ═════════════════════════════════════════════════════
#  通用正则
# ═════════════════════════════════════════════════════

RE_HOSTNAME = re.compile(r'(?:sysname|Sysname)[:\s]*(\S+)', re.I)
RE_MODEL = re.compile(r'H3C\s+([\w-]+(?:\s+[\w-]+)*)\s+uptime\b', re.I)
RE_MODEL_DEVICE = re.compile(r'^\s*\d+\s+(\S+)\s+(?:Master|Standby|Normal)', re.MULTILINE)
RE_VERSION = re.compile(r'Version\s+([\d.]+)', re.I)
RE_CPU = re.compile(r'(\d+)%\s+in\s+last\s+5\s+minutes', re.I)
RE_MEM_FREE = re.compile(r'^Mem:.*?(\d+\.?\d*)%', re.I | re.MULTILINE)
RE_SERIAL = re.compile(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', re.I)
RE_UPTIME = re.compile(r'uptime\s+is\s+(.+?)(?:,|\s*$)', re.I)
RE_SOFTWARE_VER = re.compile(r'Software\s+Version[:\s]+([\d\w.]+(?:Release\S+)?)', re.I)


# ═════════════════════════════════════════════════════
#  段落切割
# ═════════════════════════════════════════════════════

def _split_sections(text: str) -> dict:
    """将 display diagnostic-information 输出按标题段落切分

    返回 { "段落标题": "段落内容", ... }
    """
    sections = {}
    # 匹配 ==== display xxx ==== 或 ----- display xxx ----- 或 * display xxx *
    pattern = re.compile(
        r'^\s*[=\-*]+\s*(display\s+\S[^\n]*?)\s*[=\-*]+\s*$',
        re.MULTILINE | re.IGNORECASE
    )
    parts = pattern.split(text)
    # parts[0] 是开头杂项，之后是交替的标题和内容
    if len(parts) > 1:
        # 丢弃第一个前缀部分
        current_section = "_header"
        sections[current_section] = parts[0].strip()
        for i in range(1, len(parts)):
            if i % 2 == 1:
                current_section = parts[i].strip().lower()
            else:
                sections[current_section] = parts[i].strip()
    else:
        sections["_all"] = text.strip()
    return sections


# ═════════════════════════════════════════════════════
#  段落解析器
# ═════════════════════════════════════════════════════

def _find_section(sections: dict, keywords: list) -> str:
    """在段落字典中查找包含任一关键字的段落（按 keywords 优先级，先匹配的先返回）"""
    for kw in keywords:
        for key, val in sections.items():
            if kw in key:
                return val
    return ""


def _section_has_content(text: str) -> bool:
    """判断段落是否包含有意义的实际内容（排除只有 === 分隔符的空段落）"""
    if not text or not text.strip():
        return False
    for line in text.split("\n"):
        stripped = line.strip()
        # 跳过纯分隔符行
        if re.match(r'^[=\-*+]{3,}\s*$', stripped):
            continue
        # 跳过命令失败提示行
        if re.match(r'^\s*display\s+\S+\s+failed', stripped, re.I):
            continue
        # 还有内容则说明段落有实际数据
        if stripped:
            return True
    return False


# ── Device Type Classification ──

DEVICE_TYPE_SECURITY = "security"           # 安全设备（防火墙）
DEVICE_TYPE_SWITCH_ROUTER = "switch_router" # 路由交换设备（交换机/路由器）


def classify_device_type(model: str, sections: dict = None) -> str:
    """根据型号名称和设备段落内容识别设备类型

    优先级：
    1. 型号前缀匹配（快速路径）
    2. 段落内容启发式（型号未知时的 fallback）
    """
    model_lower = model.lower().strip()

    # 前缀匹配
    if model_lower.startswith("secpath"):
        return DEVICE_TYPE_SECURITY
    # 路由设备也归入路由交换
    if model_lower.startswith("msr") or model_lower.startswith("sr"):
        return DEVICE_TYPE_SWITCH_ROUTER
    if model_lower.startswith("s") and len(model_lower) > 1 and model_lower[1].isdigit():
        return DEVICE_TYPE_SWITCH_ROUTER

    # Fallback: 通过段落内容判断
    if sections:
        if _find_section(sections, ["display session", "display nat"]):
            return DEVICE_TYPE_SECURITY
        if _find_section(sections, ["display ospf peer", "display bgp peer"]):
            return DEVICE_TYPE_SWITCH_ROUTER

    # 默认：路由交换（最常见的 H3C 设备类型）
    return DEVICE_TYPE_SWITCH_ROUTER


def parse_basic_info(sections: dict) -> dict:
    """解析设备基本信息"""
    info = {
        "hostname": "",
        "model": "",
        "version": "",
        "serial": "",
        "serials": [],
        "uptime": "",
        "clock_time": "",
        "timezone": "",
    }

    # version 段落
    version_text = _find_section(sections, ["display version"])
    if version_text:
        m = RE_HOSTNAME.search(version_text)
        if m:
            info["hostname"] = m.group(1)
        m = RE_MODEL.search(version_text)
        if m:
            info["model"] = m.group(1)
        m = RE_VERSION.search(version_text)
        if m:
            ver = m.group(1)
            sub = re.search(r',\s*\S+\s+(\S+)', version_text[m.end():], re.M)
            sub_ver = sub.group(1).strip() if sub else ""
            info["version"] = f"{ver}-{sub_ver}" if sub_ver else ver
        m = RE_UPTIME.search(version_text)
        if m:
            info["uptime"] = m.group(1)
        m = RE_SOFTWARE_VER.search(version_text)
        if m and not info["version"]:
            info["version"] = m.group(1)

    # device 段落（型号补充）
    device_text = _find_section(sections, ["display device"])
    if device_text and not info["model"]:
        m = RE_MODEL_DEVICE.search(device_text)
        if m:
            info["model"] = m.group(1)

    # display clock 段落（时间和时区）
    clock_text = _find_section(sections, ["display clock"])
    if clock_text:
        # 第一行: 16:11:32.923 beijing Thu 06/04/2026
        m = re.search(r'(\d{2}:\d{2}:\d{2}(?:\.\d+)?)\s+\S+\s+\S+\s+([\d/]+)', clock_text)
        if m:
            info["clock_time"] = f"{m.group(1)}  {m.group(2)}"
        # 时区行: Time Zone : beijing add 08:00:00
        m = re.search(r'Time Zone\s*:\s*(.+)', clock_text, re.I)
        if m:
            info["timezone"] = m.group(1).strip()

    # manuinfo 段落（多 chassis SN）
    manu_text = _find_section(sections, ["display device manuinfo"])
    if manu_text:
        # 方式一：按 Chassis X: 分割，提取每个 chassis 的 DEVICE_SERIAL_NUMBER
        chassis_blocks = re.split(r'^Chassis\s+(\d+):', manu_text, flags=re.MULTILINE)
        serials = []
        for i in range(1, len(chassis_blocks), 2):
            if i + 1 < len(chassis_blocks):
                chassis_num = chassis_blocks[i]
                chassis_content = chassis_blocks[i + 1]
                m = re.search(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', chassis_content)
                if m:
                    serials.append({"chassis": int(chassis_num), "serial": m.group(1)})

        # 方式二：无 Chassis 头的 IRF 堆叠，从 Slot X CPU 0: 提取
        if not serials and device_text:
            # 判断是否为堆叠（Master/Standby 共存）
            stack_members = re.findall(
                r'^\s*\d+\s+\S+\s+(?:Master|Standby)', device_text, re.MULTILINE)
            if len(stack_members) > 1:
                slot_blocks = re.split(
                    r'^\s*Slot\s+(\d+)\s+CPU\s+\d+:', manu_text, flags=re.MULTILINE)
                for j in range(1, len(slot_blocks), 2):
                    if j + 1 < len(slot_blocks):
                        slot_num = slot_blocks[j]
                        slot_content = slot_blocks[j + 1]
                        m = re.search(r'DEVICE_SERIAL_NUMBER\s*:\s*(\S+)', slot_content)
                        if m:
                            serials.append({"chassis": int(slot_num), "serial": m.group(1)})

        if serials:
            info["serials"] = serials
            info["serial"] = serials[0]["serial"]
        else:
            # 回退：直接从全文找第一个 DEVICE_SERIAL_NUMBER
            m = RE_SERIAL.search(manu_text)
            if m:
                info["serial"] = m.group(1)

    # 补充：从 device 输出中获取 SN
    if not info["serial"] and device_text:
        m = re.search(r'S/N\s*[:=]\s*(\S+)', device_text)
        if m:
            info["serial"] = m.group(1)

    return info


def _parse_fans(text: str) -> dict:
    """解析风扇信息，返回 {status, fans[]}

    兼容格式：
      SLOT 1 Fan 0      Status: Normal  Speed:5084
      Slot 1: / Fan 1: / State: Normal
      Chassis 1: / Fan 1 State: Normal
      Device Info on Slot 0: / Device ID. Status / 1 Normal
    """
    result = {"status": "", "fans": []}

    # 格式1: "SLOT 1 Fan 0      Status: Normal  Speed:5084"
    for m in re.finditer(
        r'(?:SLOT|Slot|Chassis)\s+(\d+)\s+Fan\s+(\d+)\s+Status[:\s]*(\S+)', text, re.I
    ):
        slot = int(m.group(1))
        fan_id = int(m.group(2))
        status = m.group(3).rstrip(":")
        speed_m = re.search(r'Speed[:\s]*(\d+)', text[m.end():])
        speed = int(speed_m.group(1)) if speed_m else None
        result["fans"].append({
            "slot": slot, "fan_id": fan_id,
            "status": status, "speed": speed
        })

    if result["fans"]:
        result["status"] = "正常" if all(
            f["status"].lower() in ("normal", "ok") for f in result["fans"]
        ) else "异常"
        return result

    # 格式2: "Fan 1: / State: Normal" (S6813/S7503, 按 Slot 分块)
    slot_blocks = re.split(r'^Slot\s+(\d+):', text, flags=re.MULTILINE)
    if len(slot_blocks) > 1:
        for i in range(1, len(slot_blocks), 2):
            slot_num = int(slot_blocks[i])
            block = slot_blocks[i + 1] if i + 1 < len(slot_blocks) else ""
            for m in re.finditer(
                r'Fan\s+(\d+)[:\s]*\n?\s*State[:\s]*(\S+)', block, re.I
            ):
                result["fans"].append({
                    "slot": slot_num, "fan_id": int(m.group(1)),
                    "status": m.group(2), "speed": None
                })
        if result["fans"]:
            result["status"] = "正常" if all(
                f["status"].lower() in ("normal", "ok") for f in result["fans"]
            ) else "异常"
            return result

    # 格式3: "Chassis 1: / Fan 1 State: Normal" (S10506X-G)
    chassis_blocks = re.split(r'^Chassis\s+(\d+):', text, flags=re.MULTILINE)
    if len(chassis_blocks) > 1:
        for i in range(1, len(chassis_blocks), 2):
            chassis_num = int(chassis_blocks[i])
            block = chassis_blocks[i + 1] if i + 1 < len(chassis_blocks) else ""
            for m in re.finditer(
                r'Fan\s+(\d+)\s+State[:\s]*(\S+)', block, re.I
            ):
                result["fans"].append({
                    "chassis": chassis_num, "fan_id": int(m.group(1)),
                    "status": m.group(2), "speed": None
                })
        if result["fans"]:
            result["status"] = "正常" if all(
                f["status"].lower() in ("normal", "ok") for f in result["fans"]
            ) else "异常"
            return result

    # 格式4: 表格 "Device ID.  Status / 1 Normal" (MSR36-20)
    ids = re.findall(r'^\s*(\d+)\s+(Normal|Abnormal|Error|Absent)',
                     text, re.MULTILINE)
    if ids:
        for fan_id, st in ids:
            result["fans"].append({
                "fan_id": int(fan_id), "status": st, "slot": 0, "speed": None
            })
        result["status"] = "正常" if all(
            f["status"].lower() == "normal" for f in result["fans"]
        ) else "异常"
        return result

    # 回退：保持原有简单检测
    fan_ok = re.search(r'(?:fan|风扇)\s*(?:\d+\s*)?.*?(?:正常|Normal|ok)', text, re.I)
    fan_err = re.search(r'(?:fan|风扇).*?(?:error|fault|fail|abnormal)', text, re.I)
    if fan_err:
        result["status"] = "异常"
    elif fan_ok or "normal" in text.lower():
        result["status"] = "正常"
    else:
        result["status"] = "未知"
    return result


def _parse_power(text: str) -> dict:
    """解析电源信息，返回 {total_power, supplies[]}

    兼容格式：
      Slot/Chassis 表格: PowerID  State  Mode  Current(A)  Voltage(V)  Power(W)
      Chassis N: / Input Power: X W / 表格
      Slot N: / PowerID State Mode Current Voltage Power
      Device Info on Slot 0: / Device ID. Status
    """
    result = {"total_power": "", "supplies": []}
    current_slot = 0  # 跟踪当前 Slot/Chassis

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped or re.match(r'^[=\-*\s]{5,}$', stripped):
            continue

        # 跟踪 Slot/Chassis 上下文
        m_slot = re.match(r'(?:Slot|Chassis)\s+(\d+):', stripped, re.I)
        if m_slot:
            current_slot = int(m_slot.group(1))
            # 这一行也可能有总功率: "Chassis 1: Input Power: 1094.0 W"
            m_w = re.search(r'(?:Input|Used)\s+Power[:\s]*([\d.]+)\s*W', stripped, re.I)
            if m_w:
                result["total_power"] = f"{m_w.group(1)}W"
            continue

        # 总功率独立行: "Input Power: X W"
        m_w = re.search(r'(?:Input|Used)\s+Power[:\s]*([\d.]+)\s*W', stripped, re.I)
        if m_w and not result["total_power"]:
            result["total_power"] = f"{m_w.group(1)}W"
            continue

        # 跳过表头行
        if re.match(r'^\s*(?:PowerID|Slot|Power|Device)', stripped, re.I):
            continue
        if "State" in stripped and "Mode" in stripped:
            continue

        # 格式1: 数据行带 Slot/Chassis 前缀
        # "Slot 1  0  Normal  AC  6.56  12.18  82.00"
        # "Chassis 1  1  Normal  AC  7.5  12.1  90.4"
        m = re.match(
            r'(?:Slot|Chassis)\s+(\d+)\s+(\d+)\s+(\S+)\s+(\S+)', stripped, re.I
        )
        if m:
            nums = re.findall(r'[\d.]+', stripped)
            result["supplies"].append({
                "slot": int(m.group(1)),
                "power_id": int(m.group(2)),
                "state": m.group(3),
                "mode": m.group(4),
                "current": nums[2] if len(nums) > 2 else "",
                "voltage": nums[3] if len(nums) > 3 else "",
                "wattage": nums[4] if len(nums) > 4 else "",
            })
            continue

        # 格式2: Slot PowerID State Mode 数值行（无 Slot 字符串前缀）
        # "1       0         Normal    AC        6.56    12.18    82.00"
        m = re.match(r'^\s*(\d+)\s+(\d+)\s+(Normal|Abnormal|Absent|Error)\s+(AC|DC)', stripped, re.I)
        if m:
            nums = re.findall(r'[\d.]+', stripped)
            result["supplies"].append({
                "slot": int(m.group(1)),
                "power_id": int(m.group(2)),
                "state": m.group(3),
                "mode": m.group(4),
                "current": nums[2] if len(nums) > 2 else "",
                "voltage": nums[3] if len(nums) > 3 else "",
                "wattage": nums[4] if len(nums) > 4 else "",
            })
            continue

        # 格式3: 只有 PowerID State Mode 数值，无 Slot
        # "1       Normal   AC        1           11          17"
        m = re.match(r'^\s*(\d+)\s+(Normal|Abnormal|Absent|Error)\s+(AC|DC|N/A)', stripped, re.I)
        if m:
            nums = re.findall(r'[\d.]+', stripped)
            result["supplies"].append({
                "slot": current_slot,
                "power_id": int(m.group(1)),
                "state": m.group(2),
                "mode": m.group(3),
                "current": nums[1] if len(nums) > 1 else "",
                "voltage": nums[2] if len(nums) > 2 else "",
                "wattage": nums[3] if len(nums) > 3 else "",
            })
            continue

        # 格式3: 简单状态表格 (MSR36-20)
        # " 1          Normal"
        m = re.match(r'^\s*(\d+)\s+(Normal|Abnormal|Absent)\s*$', stripped)
        if m:
            result["supplies"].append({
                "slot": current_slot,
                "power_id": int(m.group(1)),
                "state": m.group(2),
                "mode": "",
                "current": "", "voltage": "", "wattage": "",
            })

    return result


def parse_hardware(sections: dict) -> dict:
    """解析硬件状态"""
    hw = {
        "cpu_usage": "",
        "memory_usage": "",
        "memory_total": "",
        "temperature": "",
        "fan_status": "",
        "fans": [],
        "power": {"total_power": "", "supplies": []},
    }

    # CPU
    cpu_text = _find_section(sections, ["display cpu-usage", "display cpu"])
    if cpu_text:
        matches = RE_CPU.findall(cpu_text)
        if matches:
            hw["cpu_usage"] = f"{matches[-1]}%"

    # Memory
    mem_text = _find_section(sections, ["display memory"])
    if mem_text:
        m = RE_MEM_FREE.search(mem_text)
        if m:
            free_pct = float(m.group(1))
            used_pct = round(100 - free_pct, 1)
            hw["memory_usage"] = f"{used_pct}%"
        m2 = re.search(r'Mem:\s*(\S+)', mem_text)
        if m2:
            hw["memory_total"] = m2.group(1)

    # Environment（温度）
    env_text = _find_section(sections, ["display environment"])
    if env_text:
        temps = re.findall(r'(?:Temperature|温度)[^:]*:\s*(\d+)', env_text)
        if temps:
            hw["temperature"] = f"{max(int(t) for t in temps)}℃"
        else:
            temps = re.findall(r'(\d+)\s*(?:℃|C)\s*/\s*\d+', env_text)
            if temps:
                hw["temperature"] = f"{max(int(t) for t in temps)}℃"
            else:
                temps = re.findall(
                    r'^\s*\d+\s+\d+\s+\S+\s+\S+\s+(\d+)', env_text, re.MULTILINE)
                if temps:
                    hw["temperature"] = f"{max(int(t) for t in temps)}℃"

    # Fan
    fan_text = _find_section(sections, ["display fan"])
    if fan_text:
        fan_result = _parse_fans(fan_text)
        hw["fan_status"] = fan_result["status"]
        hw["fans"] = fan_result["fans"]

    # Power（排除 display power-supply verbose 等空段）
    pwr_text = _find_section(sections, ["display power-supply "])  # 含空格区分 verbose
    if pwr_text and not _section_has_content(pwr_text):
        pwr_text = ""
    if not pwr_text:
        # 精确匹配 "display power"
        for key, val in sections.items():
            if re.match(r'^display power$', key.strip(), re.I):
                if _section_has_content(val):
                    pwr_text = val
                    break
    if pwr_text:
        hw["power"] = _parse_power(pwr_text)

    return hw


def _parse_irf_topology(text: str) -> list:
    """解析 display irf topology 表格"""
    # 截断：只取前 50 行或遇到非表格内容为止
    entries = []
    for line in text.split("\n"):
        line_stripped = line.strip()
        # 跳过空行、表头、分隔线
        if not line_stripped or re.match(r'^[=\-*\s]{10,}$', line_stripped):
            continue
        if re.search(r'(?:MemberID|Topology|IRF-Port|Belong To)', line_stripped):
            continue
        # 遇到 irf message 等后续内容停止
        if re.match(r'.*irf\s+message', line_stripped, re.I):
            break
        m = re.match(
            r'^\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)', line)
        if m:
            entries.append({
                "member": int(m.group(1)),
                "port1_link": m.group(2),
                "port1_neighbor": m.group(3),
                "port2_link": m.group(4),
                "port2_neighbor": m.group(5),
                "belong_to": m.group(6),
            })
    return entries


def _parse_irf_config(text: str) -> list:
    """解析 display irf configuration 表格（多行端口）

    表格式样:
      MemberID NewID    IRF-Port1                     IRF-Port2
       1        1        disable                       Ten-GigabitEthernet1/0/47
                                                       Ten-GigabitEthernet1/0/48
       2        2        Ten-GigabitEthernet2/0/47     disable
                         Ten-GigabitEthernet2/0/48
    """
    # 截断：只取到第一个 ===== 分隔行或非配置内容之前
    cutoff = re.search(r'^\s*=+\s*(?:display\s|irf\s+message)', text, re.I | re.MULTILINE)
    if cutoff:
        text = text[:cutoff.start()]

    entries = []
    current = None
    PORT2_THRESHOLD = 45  # IRF-Port2 列起始的大致位置

    def _flush():
        nonlocal current
        if current:
            entries.append(current)
            current = None

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue

        # 遇到非内容行（分隔线）停止
        if re.match(r'^[=\-*\s]{10,}$', stripped):
            break

        # 判断是否为成员首行（以数字开头）
        m = re.match(r'^(\d+)\s+(\d+)', stripped)
        if m:
            _flush()
            member = int(m.group(1))
            newid = int(m.group(2))
            current = {
                "member": member,
                "newid": newid,
                "ports": {"IRF-Port1": [], "IRF-Port2": []},
            }
            # 从 NewID 之后的内容中按列位置解析端口
            after_newid = stripped[m.end():].strip()
            # 按 2+ 空格切分，获取 port1 和 port2 值
            parts = re.split(r'\s{2,}', after_newid, maxsplit=1)
            if parts:
                port1_val = parts[0].strip()
                if port1_val.lower() != "disable":
                    current["ports"]["IRF-Port1"].append(port1_val)
                else:
                    current["ports"]["IRF-Port1"].append("disable")
                if len(parts) > 1:
                    port2_val = parts[1].strip()
                    if port2_val.lower() != "disable":
                        current["ports"]["IRF-Port2"].append(port2_val)
                    else:
                        current["ports"]["IRF-Port2"].append("disable")
        elif current:
            # 续行：按缩进位置判断归属列
            pos = len(line) - len(line.lstrip())
            port_name = stripped
            if re.search(r'(?:Ethernet|Gigabit|GE|XGE|HundredGig)\S*', port_name, re.I):
                if pos < PORT2_THRESHOLD:
                    current["ports"]["IRF-Port1"].append(port_name)
                else:
                    current["ports"]["IRF-Port2"].append(port_name)
            elif re.match(r'^\d+>', port_name):
                # 类似 "1> Global ctrl..." 的消息行，停止解析
                break

    _flush()
    return entries


def parse_stack(sections: dict) -> dict:
    """解析堆叠/IRF 信息"""
    stack = {
        "stacked": False,
        "role": "",
        "member_count": 0,
        "members": [],
        "mad_status": "",
        "topology": [],
        "port_config": [],
    }

    irf_text = _find_section(sections, ["display irf", "display stack", "display device irf"])
    device_text = _find_section(sections, ["display device"])
    # 判断是否有堆叠：有 irf 段落（且非空） 或 device 输出中有 Master/Standby
    if irf_text and _section_has_content(irf_text):
        stack["stacked"] = True
    elif device_text and re.search(r'\b(?:Master|Standby)\b', device_text):
        stack["stacked"] = True
        irf_text = device_text
    else:
        return stack

    # 堆叠角色
    role_m = re.search(r'(?:Current\s+)?(?:Role|角色)[:\s]*(\S+)', irf_text, re.I)
    if role_m and role_m.group(1).lower() in ("master", "standby"):
        stack["role"] = role_m.group(1)
    else:
        # 从 display device 中识别（兼容 *+ 标记的 IRF 表格式）
        masters = re.findall(r'^\s*[\*\+]*\d+\s+\S+\s+Master\b', irf_text, re.MULTILINE)
        standbies = re.findall(r'^\s*[\*\+]*\d+\s+\S+\s+Standby\b', irf_text, re.MULTILINE)
        if masters:
            stack["role"] = "Master"
            stack["member_count"] = len(masters) + len(standbies)
        elif standbies:
            stack["role"] = "Standby"

    # 成员编号
    # IRF 表格式: " *+1      0     Master  ..."
    members = re.findall(
        r'^\s*[\*\+]*(\d+)\s+\d+\s+(?:Master|Standby)', irf_text, re.MULTILINE)
    if not members and device_text:
        # 从 display device 输出中抓取行首数字: "1     S6850           Master"
        members = re.findall(r'^(\d+)\s+\S', device_text, re.MULTILINE)
    if members:
        stack["members"] = sorted(set(members), key=int)
        if not stack["member_count"]:
            stack["member_count"] = len(stack["members"])

    # MAD 状态
    mad_text = _find_section(sections, ["display mad", "mad verbose"])
    if mad_text:
        # 直接查找 MAD Status 行
        m = re.search(r'(?:MAD\s+)?(?:Status|状态)[:\s]*(\S+)', mad_text, re.I)
        if m:
            sval = m.group(1).lower()
            if sval in ("normal", "正常"):
                stack["mad_status"] = "正常"
            elif sval in ("recovery", "恢复"):
                stack["mad_status"] = "恢复中"
            elif sval in ("conflict", "冲突"):
                stack["mad_status"] = "冲突"
            else:
                stack["mad_status"] = m.group(1)
        elif "enable" in mad_text.lower() and "disable" not in mad_text.lower():
            stack["mad_status"] = "已启用"
        elif "disable" in mad_text.lower():
            stack["mad_status"] = "未启用"
        else:
            stack["mad_status"] = "已配置"
    elif stack["stacked"]:
        # 从 IRF 输出中看 MAD
        mad_m = re.search(r'(?:MAD\s+)?(?:enable|disable)', irf_text, re.I)
        if mad_m:
            stack["mad_status"] = "已启用" if "enable" in mad_m.group().lower() else "未启用"

    # IRF 拓扑
    topo_text = _find_section(sections, ["display irf topology"])
    if topo_text:
        stack["topology"] = _parse_irf_topology(topo_text)

    # IRF 端口配置
    config_text = _find_section(sections, ["display irf configuration"])
    if config_text:
        stack["port_config"] = _parse_irf_config(config_text)

    return stack


def parse_aggregation(sections: dict) -> list:
    """解析聚合端口信息"""
    aggs = []

    # 缩写映射
    ABBR_MAP = {
        "bagg": "Bridge-Aggregation",
        "ragg": "Route-Aggregation",
        "blagg": "Blade-Aggregation",
    }

    # 优先 verbose（含端口+状态在同一行），其次 summary（表格无端口名），最后 lacp
    agg_text = _find_section(sections, ["display link-aggregation verbose",
                                         "display link-aggregation summary",
                                         "display lacp"])
    # 追加 troubleshooting 段（包含成员端口信息）
    trouble_text = _find_section(sections, ["display link-aggregation troubleshooting"])
    if trouble_text:
        agg_text = (agg_text + "\n" + trouble_text) if agg_text else trouble_text
    if not agg_text:
        return aggs

    # 匹配聚合组
    # 全称: Bridge-Aggregation1, Route-Aggregation1
    # 缩写: BAGG11, RAGG1
    lines = agg_text.split("\n")
    current_group = {}
    capture_ports = True   # 仅采集 Local 段端口，Remote 的不采集
    for line in lines:
        line_stripped = line.strip()

        # 检测 Local/Remote 段落切换
        if re.match(r'Remote\s*:', line_stripped, re.I):
            capture_ports = False
            continue
        elif re.match(r'Local\s*:', line_stripped, re.I):
            capture_ports = True
            continue

        m = re.match(r'(Bridge-Aggregation|Route-Aggregation)(\d+)', line_stripped, re.I)
        if not m:
            # 尝试缩写格式: BAGG11, RAGG1
            m = re.match(r'(BAGG|RAGG|BLAGG)(\d+)', line_stripped, re.I)
        if not m:
            # 尝试 Aggregate Interface: Bridge-Aggregation11 格式
            m = re.search(
                r'Aggregate\s+Interface:\s*(Bridge-Aggregation|Route-Aggregation)(\d+)',
                line_stripped, re.I)
        if m:
            # 新聚合组开始，重置采集标记
            capture_ports = True
            if current_group:
                # 保存/去重旧组
                existing = [a for a in aggs
                            if a["interface"] == current_group["interface"]]
                if not existing:
                    aggs.append(current_group)
                elif not existing[0]["type"] and current_group["type"]:
                    existing[0]["type"] = current_group["type"]

            # 构建新组接口名
            iface_name = m.group(1)
            iface_num = m.group(2)
            iface_lower = iface_name.lower()
            if iface_lower in ABBR_MAP:
                iface_name = ABBR_MAP[iface_lower]
            full_name = f"{iface_name}{iface_num}"

            # 检查是否已存在同名列在 aggs 中
            dup = [a for a in aggs if a["interface"] == full_name]
            if dup:
                current_group = dup[0]  # 复用已有组，端口行会直接追加进去
            else:
                current_group = {
                    "interface": full_name,
                    "type": "",
                    "members": [],
                    "description": "",
                }
                # 同一行可能有类型信息
                if "static" in line_stripped.lower():
                    current_group["type"] = "静态聚合"
                elif "dynamic" in line_stripped.lower() or "lacp" in line_stripped.lower():
                    current_group["type"] = "动态聚合"
                if not current_group["type"]:
                    mode_m = re.match(r'\S+\s+([SD])', line_stripped)
                    if mode_m:
                        current_group["type"] = "静态聚合" if mode_m.group(1) == "S" else "动态聚合"
            continue

        # 类型行
        if current_group:
            if not current_group["type"]:
                if "static" in line_stripped.lower():
                    current_group["type"] = "静态聚合"
                elif "lacp" in line_stripped.lower() or "dynamic" in line_stripped.lower():
                    current_group["type"] = "动态聚合"

            # 成员端口（全称 GigabitEthernet 或缩写 GE/TE/FG/XGE），带状态
            # 注意: display link-aggregation verbose 中端口名可能带 (R) 标记
            # 如 "GE1/1/0/1(R)        S        32768..."
            m = re.match(
                r'((?:Ethernet|HGE|GE|XGE|TE|FG|25GE|40GE)\d[\d/]*(?:\([^)]*\))?)(?:\s+(\S+))?',
                line_stripped, re.I)
            if m and capture_ports and "aggregation" not in line_stripped.lower() and "status" not in line_stripped.lower():
                port = m.group(1)
                # 去除端口名中的 (R) 等 flag 后缀，只保留纯端口名
                port_clean = re.sub(r'\([^)]*\)', '', port).strip()
                if m.group(2):
                    status_word = m.group(2)
                    # 仅当第二个字段是 S/U/I/D 开头才算状态（排除 Remote Actor 的 Priority 数字）
                    s_lower = status_word.lower()
                    if s_lower and s_lower[0] in 'suid':
                        # 标准化：Selected→S, Unselected→U, Individual→I, Down→D
                        if s_lower.startswith("s"):
                            status_abbr = "S"
                        elif s_lower.startswith("u"):
                            status_abbr = "U"
                        elif s_lower.startswith("i"):
                            status_abbr = "I"
                        elif s_lower.startswith("d"):
                            status_abbr = "D"
                        else:
                            status_abbr = status_word[0].upper()
                        member_str = f"{port_clean}({status_abbr})"
                    else:
                        member_str = port_clean  # 数字等非状态字段，只存端口名
                else:
                    member_str = port_clean  # 无状态信息，保持纯端口名
                # 去重（按基础端口名比较）
                if not any(m.startswith(port_clean) for m in current_group["members"]):
                    current_group["members"].append(member_str)

    if current_group:
        if not any(a["interface"] == current_group["interface"] for a in aggs):
            aggs.append(current_group)

    # 如果没有解析到，尝试更宽松的方式
    if not aggs:
        # 全称格式
        aggs_found = re.findall(
            r'(Bridge-Aggregation|Route-Aggregation)(\d+)\s+.*?(static|dynamic|lacp)',
            agg_text, re.I
        )
        # 缩写格式: BAGG11  D  ...
        if not aggs_found:
            aggs_found = re.findall(
                r'(BAGG|RAGG|BLAGG)(\d+)\s+([SD])', agg_text, re.I
            )
        # Aggregate Interface: Bridge-Aggregation11 格式
        if not aggs_found:
            aggs_found = re.findall(
                r'Aggregate\s+Interface:\s*(Bridge-Aggregation|Route-Aggregation)(\d+)',
                agg_text, re.I
            )
        seen = set()
        for match in aggs_found:
            if len(match) == 3:
                abbr, num, mode = match
                full = ABBR_MAP.get(abbr.lower(), abbr)
                key = f"{full}{num}"
                if key not in seen:
                    seen.add(key)
                    aggs.append({
                        "interface": key,
                        "type": "静态聚合" if mode.upper() == "S" else "动态聚合",
                        "members": [],
                        "description": "",
                    })
            elif len(match) == 2:
                iface_type, num = match
                key = f"{iface_type}{num}"
                if key not in seen:
                    seen.add(key)
                    aggs.append({
                        "interface": key,
                        "type": "",
                        "members": [],
                        "description": "",
                    })

    # 补充描述：从 current-configuration 中提取
    if aggs:
        cfg_text = _find_section(sections, ["display current-configuration"])
        if cfg_text:
            for agg in aggs:
                iface = agg["interface"]
                # 找到该接口配置块（从 interface xxx 到下一个 #），再查 description
                m = re.search(
                    r'^interface\s+' + re.escape(iface) + r'\s*$\n(.*?)\n^#',
                    cfg_text, re.MULTILINE | re.DOTALL
                )
                if m:
                    block = m.group(1)
                    dm = re.search(r'^ description\s+(.+)$', block, re.MULTILINE)
                    if dm:
                        agg["description"] = dm.group(1).strip()

    return aggs


def parse_log_summary(sections: dict, max_entries: int = 30) -> dict:
    """解析日志摘要（logbuffer 段）"""
    logs = {
        "total_entries": 0,
        "critical_count": 0,
        "error_count": 0,
        "warning_count": 0,
        "level_0_3_count": 0,
        "recent_logs": [],
    }

    log_text = _find_section(sections, ["display logbuffer", "logbuffer", "display log"])
    if not log_text:
        return logs

    # 日志条目数（兼容多种格式）
    m = re.search(r'(?:Logbuffer|Log\s+buffer)\s+(?:count|总数)[:\s]*(\d+)', log_text, re.I)
    if m:
        logs["total_entries"] = int(m.group(1))
    m = re.search(r'Current\s+messages[:\s]*(\d+)', log_text, re.I)
    if m:
        logs["total_entries"] = int(m.group(1))
    m = re.search(r'(\d+)\s*(?:entries|条)\s*in', log_text, re.I)
    if m:
        logs["total_entries"] = int(m.group(1))

    # 逐行解析日志条目（常见格式: 时间 级别 模块 内容）
    log_lines = []
    for line in log_text.split("\n"):
        line = line.strip()
        if not line:
            continue
        if re.match(r'\w{3}\s+\d+\s+\d{2}:\d{2}:\d{2}', line):
            log_lines.append(line)
        elif re.match(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', line):
            log_lines.append(line)
        elif re.match(r'%\w{3}\s+\d+\s+\d{2}:\d{2}:\d{2}', line):
            log_lines.append(line)

    # 按严重程度分类
    severity_map = {"critical": 0, "error": 0, "warning": 0}
    recent = []
    for log_line in log_lines[-max_entries:]:
        lower = log_line.lower()
        level = "info"
        if any(w in lower for w in ["critical", "fatal", "emergency"]):
            level = "critical"
            logs["critical_count"] += 1
        elif any(w in lower for w in ["error", "failed", "failure"]):
            level = "error"
            logs["error_count"] += 1
        elif any(w in lower for w in ["warning", "alarm"]):
            level = "warning"
            logs["warning_count"] += 1
        recent.append({
            "text": log_line,
            "level": level,
        })

    logs["recent_logs"] = recent[-max_entries:]

    # H3C 格式级别解析（%模块/级别/助记符:），统计 0-3 级日志总数
    level_0_3 = 0
    for line in log_lines:
        m = re.search(r'%\S+.*?/(\d)/[\w-]+:', line)
        if m:
            h3c_level = int(m.group(1))
            if 0 <= h3c_level <= 3:
                level_0_3 += 1
    logs["level_0_3_count"] = level_0_3

    return logs


# ═════════════════════════════════════════════════════
#  设备类型专用分析函数
# ═════════════════════════════════════════════════════

def parse_security_device(sections: dict) -> dict:
    """分析安全设备（防火墙）特有信息：会话量、NAT 规则、攻击检测"""
    sec = {
        "session_current": 0,
        "session_max": 0,
        "nat_rules_total": 0,
        "nat_inactive": 0,
        "attack_detected": False,
        "issues": [],
    }

    # 1. 当前会话数
    session_text = _find_section(sections, ["display session statistics summary"])
    if session_text:
        m = re.search(r'Total sessions\s*(\d+)', session_text)
        if m:
            sec["session_current"] = int(m.group(1))
    # 备选：display session statistics slot X
    if not sec["session_current"]:
        session_slot = _find_section(sections, ["display session statistics slot"])
        if session_slot:
            m = re.search(r'Current sessions:\s*(\d+)', session_slot)
            if m:
                sec["session_current"] = int(m.group(1))

    # 2. 历史最大会话数
    hist_text = _find_section(sections, ["display session statistics history-max"])
    if hist_text:
        m = re.search(r'Max sessions:\s*(\d+)', hist_text)
        if m:
            sec["session_max"] = int(m.group(1))

    # 3. 会话使用率告警
    if sec["session_max"] > 0:
        ratio = sec["session_current"] / sec["session_max"]
        if ratio > 0.8:
            sec["issues"].append({
                "type": "session",
                "severity": "warning",
                "detail": f"会话数 {sec['session_current']}/{sec['session_max']} ({ratio:.0%})，超过 80%",
            })

    # 4. NAT 规则统计
    nat_text = _find_section(sections, ["display nat all"])
    if nat_text:
        out_rules = re.search(r'Totally (\d+) NAT outbound rules', nat_text)
        if out_rules:
            sec["nat_rules_total"] += int(out_rules.group(1))
        server_rules = re.search(r'Totally (\d+) internal servers', nat_text)
        if server_rules:
            sec["nat_rules_total"] += int(server_rules.group(1))
        # 统计无效（Inactive）规则
        sec["nat_inactive"] = len(re.findall(r'Config status:\s+Inactive', nat_text))
        if sec["nat_inactive"] > 0 and sec["nat_rules_total"] > 0:
            inactive_ratio = sec["nat_inactive"] / sec["nat_rules_total"]
            if inactive_ratio > 0.3:
                sec["issues"].append({
                    "type": "nat",
                    "severity": "warning",
                    "detail": f"NAT 无效规则 {sec['nat_inactive']}/{sec['nat_rules_total']} ({inactive_ratio:.0%})，建议清理",
                })

    # 5. 攻击检测
    attack_text = _find_section(sections, ["display attack-defense"])
    if attack_text:
        for line in attack_text.split("\n"):
            # 检查是否有非零的攻击统计
            if re.search(r':\s*[1-9]\d*', line) and "count" in line.lower():
                sec["attack_detected"] = True
                break
        if sec["attack_detected"]:
            sec["issues"].append({
                "type": "attack",
                "severity": "warning",
                "detail": "检测到攻击防御统计中存在攻击记录，请登录设备查看详情",
            })

    return sec


def parse_router(sections: dict) -> dict:
    """分析路由设备特有信息：路由协议、邻居状态"""
    rt = {
        "protocols": [],
        "ospf_neighbors": 0,
        "bgp_peers": 0,
        "routes_total": 0,
        "ospf_raw": "",
        "bgp_raw": "",
        "issues": [],
    }

    # 1. OSPF 邻居
    ospf_text = _find_section(sections, ["display ospf peer"])
    if ospf_text:
        rt["ospf_raw"] = ospf_text
        peers = re.findall(r'Neighbor\s+[\d.]+', ospf_text)
        rt["ospf_neighbors"] = len(peers)
        rt["protocols"].append("OSPF")
        # 检查邻居状态是否为 Full
        ospf_not_full = 0
        for m in re.finditer(r'State:\s*(\S+)', ospf_text, re.I):
            if m.group(1).lower() != "full":
                ospf_not_full += 1
        if ospf_not_full > 0:
            rt["issues"].append({
                "type": "ospf",
                "severity": "warning",
                "detail": f"有 {ospf_not_full} 个 OSPF 邻居未达到 Full 状态",
                "value": ospf_not_full,
            })

    # 2. BGP 对等体
    bgp_text = _find_section(sections, ["display bgp peer"])
    if bgp_text:
        rt["bgp_raw"] = bgp_text
        peers = re.findall(r'^.*\d+.\d+.\d+.\d+', bgp_text, re.MULTILINE)
        peer_count = len(re.findall(r'State\s*:\s*\S+', bgp_text))
        rt["bgp_peers"] = peer_count if peer_count > 0 else len(peers)
        rt["protocols"].append("BGP")
        # 检查对等体状态是否为 Established
        bgp_not_established = 0
        state_matches = re.findall(r'^\s*State\s*:\s*(\S+)', bgp_text, re.I | re.MULTILINE)
        if not state_matches:
            # 表格格式：最后一列为状态
            for line in bgp_text.split("\n"):
                parts = line.strip().split()
                if parts and parts[-1] in (
                    "Established", "Idle", "Active", "Connect",
                    "OpenSent", "OpenConfirm", "Deleted"):
                    if parts[-1].lower() != "established":
                        bgp_not_established += 1
        else:
            for state in state_matches:
                if state.lower() != "established":
                    bgp_not_established += 1
        if bgp_not_established > 0:
            rt["issues"].append({
                "type": "bgp",
                "severity": "warning",
                "detail": f"有 {bgp_not_established} 个 BGP 对等体未达到 Established 状态",
                "value": bgp_not_established,
            })

    # 3. 路由表规模
    route_text = _find_section(sections, ["display ip routing-table"])
    if route_text:
        m = re.search(r'Total\s+(?:routes|destinations)[:\s]*(\d+)', route_text, re.I)
        if m:
            rt["routes_total"] = int(m.group(1))
        else:
            # 统计路由条目行数（去掉标题/分隔线）
            route_lines = [
                l for l in route_text.split("\n")
                if re.match(r'^\s*[\d.]+/\d+\s', l)
            ]
            rt["routes_total"] = len(route_lines)

    return rt


# ═════════════════════════════════════════════════════
#  综合解析入口
# ═════════════════════════════════════════════════════

def _extract_raw_sections(diag_text: str) -> dict:
    """从诊断文本中提取各命令原文段落（供详情弹窗使用，避免二次读盘）"""
    raw = {
        "config": "",
        "irf_topology": "",
        "irf_config": "",
        "logbuffer": "",
    }
    # display current-configuration
    m = re.search(
        r'=+\s*display current-configuration\s*=+(.*?)(?=\n\s*=+\s*display\s|\Z)',
        diag_text, re.I | re.DOTALL
    )
    if m:
        raw["config"] = m.group(1).strip()

    # display irf
    m = re.search(
        r'[=*]+\s*display\s+irf\s*[=*]+(.*?)(?=\n\s*[=\-*]+\s*(?:display|\w)|\Z)',
        diag_text, re.I | re.DOTALL
    )
    if m:
        irf_text = m.group(1).strip()
        cut = re.search(r'\n\s*=+\s*irf\s+message', irf_text, re.I)
        if cut:
            irf_text = irf_text[:cut.start()]
        raw["irf_topology"] = irf_text

    # display irf configuration
    m = re.search(
        r'[=*]+\s*display\s+irf\s+configuration\s*[=*]+(.*?)(?=\n\s*[=\-*]+\s*(?:display|\w)|\Z)',
        diag_text, re.I | re.DOTALL
    )
    if m:
        raw["irf_config"] = m.group(1).strip()

    # display logbuffer
    m = re.search(
        r'[=*]+\s*display\s+logbuffer\b.*?[=*]+(.*?)(?=\n\s*[=\-*]+\s*(?:display|\w)|\Z)',
        diag_text, re.I | re.DOTALL
    )
    if m:
        raw["logbuffer"] = m.group(1).strip()

    return raw


def parse_diag_text(diag_text: str, device_ip: str = "") -> dict:
    """解析诊断文本，返回结构化分析结果

    返回格式:
    {
        "device_ip": "",
        "success": True,
        "basic_info": {...},         # 含 device_type
        "device_type": "switch|security|router",
        "hardware": {...},
        "stack": {...},              # 仅交换/路由设备有实际数据
        "aggregation": [...],        # 仅交换设备有实际数据
        "security_device": {...},    # 仅安全设备有实际数据
        "router": {...},             # 仅路由设备有实际数据
        "logs": {...},
        "issues": [...],
        "suggestions": [...],
        "overall_status": "normal/warning/critical",
        "summary": "...",
        "raw_sections": {...},
    }
    """
    sections = _split_sections(diag_text)
    basic_info = parse_basic_info(sections)
    hardware = parse_hardware(sections)
    logs = parse_log_summary(sections)

    # 从当前配置中提取 sysname（最准确的设备名来源）
    if not basic_info.get("hostname"):
        cfg_text = _find_section(sections, ["display current-configuration"])
        if cfg_text:
            m = RE_HOSTNAME.search(cfg_text)
            if m:
                basic_info["hostname"] = m.group(1)

    # 从原始文本中提取 hostname（从类似 <S6850> 的提示符提取）
    if not basic_info.get("hostname"):
        m = re.search(r'^[<\[][\w.-]+[>\]](?=\s*display)', diag_text, re.MULTILINE)
        if m:
            basic_info["hostname"] = m.group(0).strip("<>[]")

    # ── 设备类型分类 ──
    device_type = classify_device_type(basic_info.get("model", ""), sections)
    basic_info["device_type"] = device_type

    # ── 按设备类型路由分析 ──
    stack = {}
    aggregation = []
    security_device = {}
    router_info = {}

    if device_type == DEVICE_TYPE_SWITCH_ROUTER:
        stack = parse_stack(sections)
        aggregation = parse_aggregation(sections)    # 聚合信息保留
        router_info = parse_router(sections)          # 路由协议也分析
    elif device_type == DEVICE_TYPE_SECURITY:
        stack = parse_stack(sections)           # 部分安全设备支持堆叠，照常检测
        aggregation = parse_aggregation(sections)  # 聚合信息也解析
        security_device = parse_security_device(sections)

    # ── 通用问题检测 ──
    issues = []
    suggestions = []
    max_severity = "normal"

    # CPU 阈值检测
    cpu_val = 0
    if hardware.get("cpu_usage"):
        try:
            cpu_val = int(hardware["cpu_usage"].rstrip("%"))
            if cpu_val >= 90:
                issues.append({"type": "cpu", "severity": "critical",
                               "detail": f"CPU 使用率 {cpu_val}%（超过 90%）", "value": cpu_val})
                max_severity = "critical"
                suggestions.append("检查是否存在异常进程或广播风暴")
            elif cpu_val >= 70:
                issues.append({"type": "cpu", "severity": "warning",
                               "detail": f"CPU 使用率 {cpu_val}%（超过 70%）", "value": cpu_val})
                if max_severity == "normal":
                    max_severity = "warning"
                suggestions.append("监控 CPU 趋势，排查高负载原因")
        except ValueError:
            pass

    # 内存阈值检测
    if hardware.get("memory_usage"):
        try:
            mem_val = int(hardware["memory_usage"].rstrip("%"))
            if mem_val >= 90:
                issues.append({"type": "memory", "severity": "critical",
                               "detail": f"内存使用率 {mem_val}%（超过 90%）", "value": mem_val})
                max_severity = "critical"
                suggestions.append("检查是否存在内存泄漏，建议重启设备")
            elif mem_val >= 70:
                issues.append({"type": "memory", "severity": "warning",
                               "detail": f"内存使用率 {mem_val}%（超过 70%）", "value": mem_val})
                if max_severity == "normal":
                    max_severity = "warning"
                suggestions.append("检查内存使用趋势，考虑升级内存或优化配置")
        except ValueError:
            pass

    # 风扇状态
    if hardware.get("fan_status") == "异常":
        issues.append({"type": "fan", "severity": "critical",
                       "detail": "风扇状态异常", "value": "error"})
        max_severity = "critical"
        suggestions.append("立即检查风扇硬件，防止过热")

    # ── 堆叠 MAD 异常（仅 stacked=True 时）──
    if stack.get("stacked"):
        mad = stack.get("mad_status", "")
        if mad in ("冲突", "Recovery"):
            issues.append({"type": "stack", "severity": "critical",
                           "detail": f"MAD 状态异常: {mad}", "value": mad})
            max_severity = "critical"
            suggestions.append("检查堆叠 MAD 配置，修复冲突")
        elif mad in ("未启用", "disable"):
            issues.append({"type": "stack", "severity": "warning",
                           "detail": "MAD 未启用，存在堆叠分裂风险", "value": mad})
            if max_severity == "normal":
                max_severity = "warning"
            suggestions.append("建议启用 MAD 检测功能")

    # ── 聚合端口状态检测 ──
    for agg in aggregation:
        abnormal_ports = [m for m in agg.get("members", []) if "(U)" in m]
        if abnormal_ports:
            port_list = ", ".join(abnormal_ports)
            issues.append({
                "type": "aggregation",
                "severity": "warning",
                "detail": f"聚合组 {agg['interface']} 存在未选中端口: {port_list}",
                "value": len(abnormal_ports),
            })
            if max_severity == "normal":
                max_severity = "warning"
            suggestions.append(
                f"检查聚合组 {agg['interface']} 的成员链路质量或 LACP 协商状态")

    # ── 类型专用问题 ──
    for iss in security_device.get("issues", []):
        issues.append(iss)
        if iss["severity"] == "critical":
            max_severity = "critical"
        elif max_severity == "normal" and iss["severity"] == "warning":
            max_severity = "warning"

    for iss in router_info.get("issues", []):
        issues.append(iss)
        if iss["severity"] == "critical":
            max_severity = "critical"
        elif max_severity == "normal" and iss["severity"] == "warning":
            max_severity = "warning"

    # ── 日志告警统计（H3C 数字级别 0-3 + 关键字匹配）──
    level_0_3 = logs.get("level_0_3_count", 0)
    if level_0_3 > 0:
        issues.append({
            "type": "log",
            "severity": "critical" if logs.get("critical_count", 0) > 0 else "warning",
            "detail": f"日志中存在 {level_0_3} 条 0-3 级告警日志"
                      f"{'（含严重告警）' if logs.get('critical_count', 0) > 0 else ''}",
            "value": level_0_3,
        })
        max_severity = max_severity if max_severity == "critical" else (
            "critical" if logs.get("critical_count", 0) > 0 else "warning")
        suggestions.append("检查 0-3 级日志对应的故障原因，优先处理 Emergency/Alert 级别事件")
    elif logs.get("error_count", 0) > 5:
        issues.append({"type": "log", "severity": "warning",
                       "detail": f"日志中存在 {logs['error_count']} 条错误",
                       "value": logs["error_count"]})
        if max_severity == "normal":
            max_severity = "warning"

    # ── 摘要 ──
    if max_severity == "critical":
        summary = f"发现 {len(issues)} 个严重问题"
    elif max_severity == "warning":
        summary = f"发现 {len(issues)} 个警告"
    else:
        summary = "设备运行正常"

    # ── 提取原始指令原文 ──
    raw_sections = _extract_raw_sections(diag_text)

    return {
        "device_ip": device_ip,
        "success": True,
        "basic_info": basic_info,
        "device_type": device_type,
        "hardware": hardware,
        "stack": stack,
        "aggregation": aggregation,
        "security_device": security_device,
        "router": router_info,
        "logs": logs,
        "issues": issues,
        "suggestions": list(set(suggestions)),
        "overall_status": max_severity,
        "summary": summary,
        "raw_sections": raw_sections,
    }


# ═════════════════════════════════════════════════════
#  原有规则分析器（兼容现有代码）
# ═════════════════════════════════════════════════════

class BaseAnalyzer:
    """分析器基类"""

    def analyze(self, device_ip: str, diag_text: str,
                device_info: dict = None) -> AnalysisResult:
        raise NotImplementedError

    def batch_analyze(self, devices: list) -> list:
        results = []
        for ip, text, info in devices:
            result = self.analyze(ip, text, info)
            results.append(result)
        return results


class RuleBasedAnalyzer(BaseAnalyzer):
    """基于规则的分析器（兼容第一版）"""

    CPU_WARNING = 70
    CPU_CRITICAL = 90
    MEM_WARNING = 70
    MEM_CRITICAL = 90

    RE_CPU = re.compile(r'CPU\s+(?:usage\s+)?rate\s+is\s+(\d+)%', re.I)
    RE_MEM = re.compile(r'(?:Memory\s+usage[:\s]+|The\s+memory\s+usage\s+is\s+)(\d+)%', re.I)
    RE_IF_ERRORS = re.compile(r'(GigabitEthernet|Ten-GigabitEthernet|FortyGigE)\S+\s+')
    RE_STP_BLOCK = re.compile(r'BLOCK|DISCARDING', re.I)
    RE_FAN_ERR = re.compile(r'FAN\s+(?:error|fault|fail|abnormal|wrong)', re.I)

    def analyze(self, device_ip: str, diag_text: str,
                device_info: dict = None) -> AnalysisResult:
        issues = []
        suggestions = []
        max_severity = "normal"

        cpu_matches = self.RE_CPU.findall(diag_text)
        if cpu_matches:
            cpu_val = max(int(v) for v in cpu_matches)
            if cpu_val >= self.CPU_CRITICAL:
                issues.append({"type": "cpu", "severity": "critical",
                               "detail": f"CPU 使用率 {cpu_val}%（超过 {self.CPU_CRITICAL}%）", "value": cpu_val})
                max_severity = "critical"
                suggestions.append("检查是否存在异常进程或广播风暴")
            elif cpu_val >= self.CPU_WARNING:
                issues.append({"type": "cpu", "severity": "warning",
                               "detail": f"CPU 使用率 {cpu_val}%（超过 {self.CPU_WARNING}%）", "value": cpu_val})
                if max_severity == "normal":
                    max_severity = "warning"
                suggestions.append("监控 CPU 趋势，排查高负载原因")

        mem_matches = self.RE_MEM.findall(diag_text)
        if mem_matches:
            mem_val = max(int(v) for v in mem_matches)
            if mem_val >= self.MEM_CRITICAL:
                issues.append({"type": "memory", "severity": "critical",
                               "detail": f"内存使用率 {mem_val}%（超过 {self.MEM_CRITICAL}%）", "value": mem_val})
                max_severity = "critical"
                suggestions.append("检查是否存在内存泄漏，建议重启设备")
            elif mem_val >= self.MEM_WARNING:
                issues.append({"type": "memory", "severity": "warning",
                               "detail": f"内存使用率 {mem_val}%（超过 {self.MEM_WARNING}%）", "value": mem_val})
                if max_severity == "normal":
                    max_severity = "warning"
                suggestions.append("检查内存使用趋势，考虑升级内存或优化配置")

        if self.RE_FAN_ERR.search(diag_text):
            issues.append({"type": "fan", "severity": "critical",
                           "detail": "风扇状态异常", "value": "error"})
            max_severity = "critical"
            suggestions.append("立即检查风扇硬件，防止过热")

        stp_block = self.RE_STP_BLOCK.findall(diag_text)
        if len(stp_block) > 5:
            issues.append({"type": "stp", "severity": "warning",
                           "detail": f"检测到 {len(stp_block)} 个 STP 阻塞端口", "value": len(stp_block)})
            if max_severity == "normal":
                max_severity = "warning"

        if "error" in diag_text.lower() and "input" in diag_text.lower():
            error_lines = [l for l in diag_text.split('\n')
                           if 'error' in l.lower() and re.search(r'\d+', l)]
            if error_lines:
                issues.append({"type": "interface", "severity": "warning",
                               "detail": f"检测到 {len(error_lines)} 个接口存在错误计数", "value": len(error_lines)})
                if max_severity == "normal":
                    max_severity = "warning"

        if max_severity == "critical":
            summary = f"发现 {len(issues)} 个严重问题"
        elif max_severity == "warning":
            summary = f"发现 {len(issues)} 个警告"
        else:
            summary = "设备运行正常"

        return AnalysisResult(
            device_ip=device_ip,
            overall_status=max_severity,
            summary=summary,
            issues=issues,
            suggestions=list(set(suggestions)),
            raw_analyzer="rule-based",
        )


def create_analyzer(analyzer_type: str = "rule-based") -> BaseAnalyzer:
    if analyzer_type == "ai":
        raise NotImplementedError("AI 分析器尚未实现")
    return RuleBasedAnalyzer()
