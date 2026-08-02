"""
命令生成引擎

负责：
1. 加载和解析 JSON 命令模板
2. 三级模板解析（精确型号 → 厂商通用 → 内置兜底）
3. 参数校验
4. 命令文本生成（参数替换）
"""
import json
import re
import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── 内置兜底命令（模板文件缺失时使用）──

_BUILTIN_TEMPLATES = {
    "h3c": {
        "irf_stacking": [
            "irf domain {domain_id}",
            "irf member {member_id} priority {priority}",
        ],
        "ssh": [
            "ssh server enable",
            "local-user {ssh_user} class manage",
            " password simple {ssh_password}",
            " service-type ssh",
            " authorization-attribute user-role network-admin",
            "quit",
            "user-interface vty 0 4",
            " authentication-mode scheme",
            " protocol inbound ssh",
            "quit",
        ],
        "mad": [
            "mad enable",
            "mad vlan {mad_vlan}",
        ],
        "ntp": [
            "ntp-service enable",
            "ntp-service unicast-server {ntp_server}",
        ],
        "auto_archive": [
            "archive configuration interval {archive_interval}",
            "archive configuration server tftp://{archive_server}{archive_path}",
        ],
    },
}


class CommandEngine:
    """命令生成引擎"""

    def __init__(self, templates_dir: str = None):
        self._templates_dir = Path(templates_dir) if templates_dir else (
            Path(__file__).resolve().parent.parent / "config" / "templates")
        self._index_cache: Optional[dict] = None
        self._template_cache: dict[str, dict] = {}

    # ── 厂商 / 型号列表 ──

    def list_vendors(self) -> list[dict]:
        """返回厂商列表"""
        index = self._load_index()
        return index.get("vendors", [])

    def list_models(self, vendor_key: str) -> list[dict]:
        """返回指定厂商的型号列表"""
        for v in self.list_vendors():
            if v["key"] == vendor_key:
                return v.get("models", [])
        return []

    # ── 功能列表 ──

    def get_features(self, vendor: str, model: str) -> list[dict]:
        """返回指定厂商+型号的功能定义列表（含参数元信息）"""
        template = self._load_template(vendor, model)
        features = template.get("features", {})
        result = []
        for key, meta in features.items():
            if not meta.get("commands") and not meta.get("params"):
                continue
            result.append({
                "key": key,
                "name_zh": meta.get("name_zh", key),
                "name_en": meta.get("name_en", key),
                "params": meta.get("params", []),
                "has_commands": bool(meta.get("commands")),
            })
        return result

    # ── 参数校验 ──

    def validate_params(self, vendor: str, model: str,
                        feature_key: str, params: dict) -> list[str]:
        """校验某功能的参数，返回错误信息列表（空=通过）"""
        errors = []
        template = self._load_template(vendor, model)
        feature = template.get("features", {}).get(feature_key, {})
        param_defs = feature.get("params", [])

        for pdef in param_defs:
            key = pdef["key"]
            value = params.get(key, pdef.get("default", ""))
            required = pdef.get("required", False)
            ptype = pdef.get("type", "string")

            # 空值检查
            if required and (value is None or str(value).strip() == ""):
                errors.append(f"{pdef.get('label_zh', key)} 不能为空")
                continue

            if not value or str(value).strip() == "":
                continue

            # 类型检查
            val_str = str(value).strip()
            if ptype == "int":
                try:
                    int(val_str)
                except ValueError:
                    label = pdef.get("label_zh", key)
                    errors.append(f"{label} 必须是整数")
            elif ptype == "ip":
                parts = val_str.split(".")
                if len(parts) != 4 or not all(
                        p.isdigit() and 0 <= int(p) <= 255 for p in parts):
                    label = pdef.get("label_zh", key)
                    errors.append(f"{label} 格式不正确")
            elif ptype == "ip_with_mask":
                # 格式: IP/掩码, 如 192.168.64.1/30
                if "/" not in val_str:
                    label = pdef.get("label_zh", key)
                    errors.append(f"{label} 格式应为 IP/掩码，如 192.168.64.1/30")
                else:
                    ip_part, mask_part = val_str.rsplit("/", 1)
                    ip_parts = ip_part.split(".")
                    valid_ip = (len(ip_parts) == 4 and all(
                        p.isdigit() and 0 <= int(p) <= 255 for p in ip_parts))
                    if not valid_ip:
                        label = pdef.get("label_zh", key)
                        errors.append(f"{label} IP 地址格式不正确")
                    if not mask_part.isdigit() or not (0 <= int(mask_part) <= 32):
                        mask_label = "掩码"
                        errors.append(f"{mask_label} 长度应在 0-32 之间")
            elif ptype == "enum":
                valid = list(pdef.get("options", {}).keys())
                if val_str not in valid:
                    errors.append(f"{pdef.get('label_zh', key)} 取值无效")

        return errors

    # ── 命令生成 ──

    def generate(self, vendor: str, model: str,
                 selected_features: dict[str, dict]) -> str:
        """生成命令文本

        Args:
            vendor: 厂商 key
            model: 型号 key
            selected_features: {feature_key: {param_key: value, ...}, ...}

        Returns:
            完整命令文本（以换行分隔）
        """
        template = self._load_template(vendor, model)
        output_lines = []

        for feat_key, feat_params in selected_features.items():
            feature = template.get("features", {}).get(feat_key)
            if not feature:
                # 尝试从内置模板获取
                builtin = _BUILTIN_TEMPLATES.get(vendor, {}).get(feat_key)
                if builtin:
                    lines = self._substitute_lines(builtin, feat_params)
                    if lines:
                        feat_name = feat_key
                        output_lines.append(f"# {feat_name}")
                        output_lines.extend(lines)
                        output_lines.append("")
                continue

            commands = feature.get("commands", [])
            if not commands:
                # 尝试内置兜底
                builtin = _BUILTIN_TEMPLATES.get(vendor, {}).get(feat_key, [])
                commands = builtin

            if feature.get("show_header", True):
                feat_name = feature.get("name_zh", feat_key)
                output_lines.append(f"# {feat_name}")
            lines = self._substitute_lines(commands, feat_params)
            output_lines.extend(lines)
            output_lines.append("")

        return "\n".join(output_lines).strip()

    # ── 内部方法 ──

    def _load_index(self) -> dict:
        if self._index_cache:
            return self._index_cache
        idx_file = self._templates_dir / "index.json"
        if idx_file.exists():
            try:
                self._index_cache = json.loads(
                    idx_file.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"加载模板索引失败: {e}，使用空索引")
                self._index_cache = {"vendors": []}
        else:
            self._index_cache = {"vendors": []}
        return self._index_cache

    def _load_template(self, vendor: str, model: str) -> dict:
        """三级模板解析：精确型号 → 厂商通用 → 内置兜底"""
        cache_key = f"{vendor}/{model}"
        if cache_key in self._template_cache:
            return self._template_cache[cache_key]

        index = self._load_index()
        vendor_info = None
        for v in index.get("vendors", []):
            if v["key"] == vendor:
                vendor_info = v
                break

        if vendor_info:
            template_dir_name = vendor_info.get("template_dir", vendor)
            template_dir = self._templates_dir / template_dir_name

            # 1. 精确型号匹配
            model_file = template_dir / f"{model}.json"
            if model_file.exists():
                try:
                    template = json.loads(
                        model_file.read_text(encoding="utf-8"))
                    self._template_cache[cache_key] = template
                    return template
                except Exception as e:
                    logger.warning(f"加载模板 {model_file} 失败: {e}")

            # 2. 厂商通用模板
            default_file = template_dir / "_default.json"
            if default_file.exists():
                try:
                    template = json.loads(
                        default_file.read_text(encoding="utf-8"))
                    self._template_cache[cache_key] = template
                    return template
                except Exception as e:
                    logger.warning(f"加载默认模板 {default_file} 失败: {e}")

        # 3. 内置兜底
        builtin = _BUILTIN_TEMPLATES.get(vendor, {})
        template = {
            "vendor": vendor,
            "model": model,
            "features": {},
        }
        for feat_key, commands in builtin.items():
            template["features"][feat_key] = {
                "name_zh": feat_key,
                "name_en": feat_key,
                "params": [],
                "commands": commands,
            }
        self._template_cache[cache_key] = template
        return template

    def _substitute_lines(self, commands: list[str], params: dict) -> list[str]:
        """执行参数替换

        支持条件指令（行首）：
          {#if KEY}     — 当 KEY 非空时包含该行
          {#ifnot KEY}  — 当 KEY 为空时包含该行
        替换后为空的行自动跳过。
        """
        result = []
        for line in commands:
            # 条件判断
            stripped = line.lstrip()
            m_if = re.match(r"\{#if\s+(\w+)\}", stripped)
            m_ifnot = re.match(r"\{#ifnot\s+(\w+)\}", stripped)
            if m_if:
                key = m_if.group(1)
                val = params.get(key, "")
                if not val or str(val).strip() == "":
                    continue  # 条件不满足，跳过整行
                line = line.replace(m_if.group(0), "")  # 移除条件标记
            elif m_ifnot:
                key = m_ifnot.group(1)
                val = params.get(key, "")
                if val and str(val).strip() != "":
                    continue  # 条件不满足（值非空），跳过
                line = line.replace(m_ifnot.group(0), "")  # 移除条件标记

            # 参数替换
            def _replace(m):
                key = m.group(1)
                return str(params.get(key, ""))
            substituted = re.sub(r"\{(\w+)\}", _replace, line)
            if substituted.strip():
                result.append(substituted)
        return result


# ── 便捷函数 ──

_engine: Optional[CommandEngine] = None


def get_engine() -> CommandEngine:
    """获取全局单例 CommandEngine"""
    global _engine
    if _engine is None:
        _engine = CommandEngine()
    return _engine
