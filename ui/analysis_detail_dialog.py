"""
诊断分析详情对话框

7 个 Tab 分页展示各维度分析结果：
  Tab1: 基本信息与硬件（QLabel 可选中复制）
  Tab2: 堆叠信息
  Tab3: 聚合信息
  Tab4: 日志信息
  Tab5: 配置文件（display current-configuration）
  Tab6: 问题与建议
  Tab7: 诊断文件原文（支持搜索）
"""
import re
from pathlib import Path

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                                QTabWidget, QWidget, QLabel, QTextEdit,
                                QPushButton, QLineEdit, QTreeWidget,
                                QTreeWidgetItem, QFormLayout, QGroupBox,
                                QDialogButtonBox, QFrame, QCheckBox,
                                QScrollArea)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QColor
from utils.i18n import tr, get_language, translate_issue_detail as _translate_issue_detail, translate_suggestion as _translate_suggestion

# 设备类型显示映射
DEVICE_TYPE_DISPLAY = {
    "security": "安全设备",
    "switch_router": "路由交换",
    "": "未知",
}

def _device_type_text(raw_type: str) -> str:
    mapping = {
        "security": "device_type_security",
        "switch_router": "device_type_switch_router",
        "": "device_type_unknown",
    }
    key = mapping.get(str(raw_type))
    return tr(key) if key else (str(raw_type) if raw_type else tr("device_type_unknown"))

# ── 现代风格通用 QSS ──

GROUP_STYLE = """
    QGroupBox {
        font-weight: 600; font-size: 12px;
        border: 1px solid #e0e0e0; border-radius: 6px;
        margin-top: 10px; padding: 12px 8px 8px 8px;
    }
    QGroupBox::title {
        subcontrol-origin: margin;
        left: 12px; padding: 0 6px;
        color: #333;
    }
"""

LABEL_KEY_STYLE = "font-weight: 600; color: #555; font-size: 12px;"
LABEL_VAL_STYLE = "color: #222; font-size: 12px;"


def _make_val_label(text: str = "") -> QLabel:
    """创建一个可选中复制的值标签"""
    lb = QLabel(text)
    lb.setTextInteractionFlags(
        Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    lb.setStyleSheet(LABEL_VAL_STYLE)
    return lb


def _device_data_text(raw: str) -> str:
    """翻译设备返回的常见中文状态值"""
    mapping = {
        "正常": "Normal",
        "异常": "Abnormal",
        "已配置": "Configured",
        "未配置": "Not Configured",
        "已启用": "Enabled",
        "已禁用": "Disabled",
        "冲突": "Conflict",
        "恢复中": "Recovering",
        "静态聚合": "Static",
        "动态聚合": "Dynamic",
    }
    if get_language() == "en":
        return mapping.get(raw, raw)
    return raw  # 中文保持原样


def _add_row(form: QFormLayout, key: str, val: str):
    """向 QFormLayout 添加左键右值行"""
    form.addRow(
        QLabel(f"  {key}"),
        _make_val_label(val or tr("detail_na")))


def _add_colored_row(form: QFormLayout, key: str, val: str, color: str):
    """带颜色的值行"""
    lb = _make_val_label(val or "N/A")
    lb.setStyleSheet(f"color: {color}; font-weight: 600; font-size: 12px;")
    form.addRow(QLabel(f"  {key}"), lb)


def _add_colored_val(form: QFormLayout, key: str, val: str, color: str):
    """带颜色的值行（不加粗）"""
    lb = _make_val_label(val or "N/A")
    lb.setStyleSheet(f"color: {color}; font-size: 12px;")
    form.addRow(QLabel(f"  {key}"), lb)


def _sep() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet("color: #eee; max-height: 1px; margin: 4px 0;")
    return f


# ═════════════════════════════════════════════════════





class AnalysisDetailDialog(QDialog):
    """分析详情对话框"""

    def __init__(self, record: dict, result_data: dict, parent=None):
        super().__init__(parent)
        self.record = record
        self.data = result_data

        ip = record.get("device_ip", "")
        hostname = result_data.get("basic_info", {}).get("hostname", "") or record.get("hostname", "")
        device_name = hostname if hostname else ip
        self.setWindowTitle(f"{tr('detail_dialog_title')}-{device_name}")
        self.resize(820, 650)
        self.setModal(True)
        # 启用最大化按钮（标题栏双击即最大化/还原）
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint)

        # 全局样式
        self.setStyleSheet("""
            QDialog { font-family: 'Microsoft YaHei UI', 'Segoe UI', sans-serif; }
            QTabWidget::pane { border: 1px solid #ddd; border-radius: 4px; padding: 4px; }
            QTabBar::tab {
                padding: 6px 14px; font-size: 12px;
                border: 1px solid #ddd; border-bottom: none;
                border-top-left-radius: 4px; border-top-right-radius: 4px;
                margin-right: 2px;
            }
            QTabBar::tab:selected { background: #fff; font-weight: 600; }
            QTabBar::tab:!selected { background: #f5f5f5; color: #888; }
        """)

        # 原始文本段落（懒加载，点击 Tab 时才读取）
        self._raw_loaded = False
        self._config_text = ""
        self._irf_topology_text = ""
        self._irf_config_text = ""
        self._logbuffer_text = ""

        # ── 日志级别过滤 ──
        self._visible_log_levels = {0, 1, 2, 3, 4}  # 默认显示 Emergency~Warning
        self._log_entries = []          # 缓存解析后的日志行
        self._level_checkboxes = {}     # level -> QCheckBox

        self._setup_ui()

    def _ensure_raw_loaded(self):
        """从分析结果（数据库）读取原始段落，无需读盘"""
        if self._raw_loaded:
            return
        self._raw_loaded = True

        raw = self.data.get("raw_sections") or {}
        self._config_text = raw.get("config", "")
        self._irf_topology_text = raw.get("irf_topology", "")
        self._irf_config_text = raw.get("irf_config", "")
        self._logbuffer_text = raw.get("logbuffer", "")

        self._load_log_entries()

    def _setup_ui(self):
        # 加载原始段落（从数据库，非读盘）
        self._ensure_raw_loaded()

        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_basic_hardware_tab(), tr("detail_tab_basic"))
        # 按设备类型显示条件 Tab
        dtype = self.data.get("device_type", "")
        # 所有类型都显示聚合信息
        self.tabs.addTab(self._build_aggregation_tab(), tr("detail_tab_aggregation"))
        if dtype == "security":
            self.tabs.addTab(self._build_security_tab(), tr("detail_tab_security"))
        if dtype == "switch_router":
            self.tabs.addTab(self._build_router_tab(), tr("detail_tab_router"))
        self.tabs.addTab(self._build_log_tab(), tr("detail_tab_log"))
        self.tabs.addTab(self._build_config_tab(), tr("detail_tab_config"))
        self.tabs.addTab(self._build_issues_tab(), tr("detail_tab_issues"))
        layout.addWidget(self.tabs)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    # ═════════════════════════════════════════════════
    #  Tab 1: 基本信息与硬件
    # ═════════════════════════════════════════════════

    def _build_basic_hardware_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(4)

        bi = self.data.get("basic_info", {})
        hw = self.data.get("hardware", {})

        # ── 基本信息 ──
        g1 = QGroupBox(tr("detail_basic_info"))
        g1.setStyleSheet(GROUP_STYLE)
        f1 = QFormLayout(g1)
        f1.setSpacing(4)
        f1.setLabelAlignment(Qt.AlignRight)
        _add_row(f1, tr("detail_device_name"), bi.get("hostname", ""))
        dtype_raw = bi.get("device_type", "")
        _add_row(f1, tr("detail_device_type"), _device_type_text(dtype_raw))
        _add_row(f1, tr("detail_model"), bi.get("model", ""))
        _add_row(f1, tr("detail_version"), bi.get("version", ""))

        # 序列号（支持堆叠多 chassis）
        serials = bi.get("serials", [])
        if len(serials) > 1:
            serial_text = "; ".join(
                f"Chassis {s['chassis']}: {s['serial']}" for s in serials)
        else:
            serial_text = bi.get("serial", "")
        _add_row(f1, tr("detail_serial"), serial_text)

        # 时间和时区
        _add_row(f1, tr("detail_clock"), bi.get("clock_time", ""))
        _add_row(f1, tr("detail_timezone"), bi.get("timezone", ""))
        _add_row(f1, tr("detail_uptime"), bi.get("uptime", ""))
        layout.addWidget(g1)

        # ── 硬件状态 ──
        g2 = QGroupBox(tr("detail_hardware"))
        g2.setStyleSheet(GROUP_STYLE)
        f2 = QFormLayout(g2)
        f2.setSpacing(4)
        f2.setLabelAlignment(Qt.AlignRight)

        cpu_val = hw.get("cpu_usage", "")
        try:
            cpu_pct = float(cpu_val.rstrip("%"))
        except (ValueError, AttributeError):
            cpu_pct = 0
        cpu_color = "#CC0000" if cpu_pct >= 90 else (
            "#FF6600" if cpu_pct >= 70 else "#222")
        _add_colored_val(f2, tr("detail_cpu"), cpu_val, cpu_color)

        mem_val = hw.get("memory_usage", "")
        mem_total = hw.get("memory_total", "")
        try:
            mem_pct = float(mem_val.rstrip("%"))
        except (ValueError, AttributeError):
            mem_pct = 0
        mem_color = "#CC0000" if mem_pct >= 90 else (
            "#FF6600" if mem_pct >= 70 else "#222")
        mem_display = f"{mem_val}（{mem_total}）" if mem_val and mem_total else (mem_val or "N/A")
        mem_val = hw.get("memory_usage", "")
        mem_total = hw.get("memory_total", "")
        try:
            mem_pct = float(mem_val.rstrip("%"))
        except (ValueError, AttributeError):
            mem_pct = 0
        mem_color = "#CC0000" if mem_pct >= 90 else (
            "#FF6600" if mem_pct >= 70 else "#222")
        # 内存总量从 KB 转为 MB 显示
        mem_total_mb = ""
        if mem_total:
            try:
                mem_total_mb = f"{int(int(mem_total) / 1024)} MB"
            except (ValueError, TypeError):
                mem_total_mb = str(mem_total)
        mem_display = f"{mem_val}（Total: {mem_total_mb}）" if mem_val and mem_total_mb else (mem_val or "N/A")
        _add_colored_val(f2, tr("detail_memory"), mem_display, mem_color)
        _add_row(f2, tr("detail_temperature"), hw.get("temperature", ""))

        fan = hw.get("fan_status", "")
        fan_color = "#CC0000" if fan in ("异常", "Abnormal") else (
            "#00AA00" if fan in ("正常", "Normal") else "#222")
        _add_colored_val(f2, tr("detail_fan"), _device_data_text(fan), fan_color)

        # 详细风扇列表
        fans = hw.get("fans", [])
        if fans:
            fan_lines = []
            for fa in fans:
                slot_label = f"Chassis {fa.get('chassis', fa.get('slot', '?'))}"
                spd = f" ({fa['speed']} RPM)" if fa.get("speed") else ""
                fan_lines.append(
                    f"{slot_label}  Fan {fa['fan_id']}: {fa['status']}{spd}")
            fan_val = _make_val_label("\n".join(fan_lines))
            fan_val.setFont(QFont("Consolas", 9))
            fan_val.setContentsMargins(0, 3, 0, 0)
            fan_label = QLabel(f"  {tr('detail_fan_list')}")
            fan_label.setAlignment(Qt.AlignTop)
            f2.addRow(fan_label, fan_val)

        # ── 电源信息 ──
        pwr = hw.get("power", {})
        total_power = pwr.get("total_power", "")
        supplies = pwr.get("supplies", [])
        if total_power or supplies:
            pwr_lines = []
            if total_power:
                pwr_lines.append(f"{tr('detail_power_total')}: {total_power}")
            for ps in supplies:
                slot_label = f"Chassis {ps['slot']}" if ps.get("slot", 0) > 0 else ""
                watt = f"  {ps['wattage']}W" if ps.get("wattage") else ""
                pwr_lines.append(
                    f"{slot_label}  Power{ps['power_id']}: {ps['state']}"
                    f"{'  ' + ps['mode'] if ps.get('mode') else ''}{watt}")
            pwr_val = _make_val_label("\n".join(pwr_lines))
            pwr_val.setFont(QFont("Consolas", 9))
            pwr_val.setContentsMargins(0, 3, 0, 0)
            pwr_label = QLabel(f"  {tr('detail_power')}")
            pwr_label.setAlignment(Qt.AlignTop)
            f2.addRow(pwr_label, pwr_val)

        layout.addWidget(g2)

        # ── 堆叠信息（合并到基本信息与硬件）──
        st = self.data.get("stack", {})
        if st.get("stacked"):
            g3 = QGroupBox(tr("detail_stack"))
            g3.setStyleSheet(GROUP_STYLE)
            f3 = QFormLayout(g3)
            f3.setSpacing(4)
            f3.setLabelAlignment(Qt.AlignRight)

            _add_row(f3, tr("detail_stack_status"), tr("detail_stacked"))
            _add_row(f3, tr("detail_role"), st.get("role", ""))
            _add_row(f3, tr("detail_member_count"), str(st.get("member_count", 0)))
            members = st.get("members", [])
            _add_row(f3, tr("detail_member_ids"), ", ".join(members) if members else "")

            mad = st.get("mad_status", "")
            mad_color = "#CC0000" if mad in ("冲突", "Recovery", "恢复中") else (
                "#00AA00" if mad in ("正常", "已启用", "Enabled") else "#222")
            _add_colored_val(f3, tr("detail_mad_status"), _device_data_text(mad), mad_color)

            # IRF 成员信息（原文，可选中复制，去除空行）
            if self._irf_topology_text:
                cleaned = "\n".join(
                    l for l in self._irf_topology_text.split("\n") if l.strip())
                irf_val = _make_val_label(cleaned)
                irf_val.setFont(QFont("Consolas", 9))
                irf_val.setContentsMargins(0, 3, 0, 0)
                irf_label = QLabel(f"  {tr('detail_irf_info')}")
                irf_label.setAlignment(Qt.AlignTop)
                f3.addRow(irf_label, irf_val)

            # IRF 端口配置（原文，可选中复制，去除空行）
            if self._irf_config_text:
                cleaned = "\n".join(
                    l for l in self._irf_config_text.split("\n") if l.strip())
                cfg_val = _make_val_label(cleaned)
                cfg_val.setFont(QFont("Consolas", 9))
                cfg_val.setContentsMargins(0, 3, 0, 0)
                cfg_label = QLabel(f"  {tr('detail_port_config')}")
                cfg_label.setAlignment(Qt.AlignTop)
                f3.addRow(cfg_label, cfg_val)

            layout.addWidget(g3)

        layout.addStretch()

        # 内容可能超出屏幕高度，包进滚动区域
        scroll = QScrollArea()
        scroll.setWidget(w)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        return scroll

    # ═════════════════════════════════════════════════
    #  Tab 2: 聚合信息
    # ═════════════════════════════════════════════════

    # 聚合显示颜色
    _AGG_STATIC_COLOR = "#D4872C"    # 静态聚合 — 橙黄醒目
    _AGG_MEMBER_U_COLOR = "#D4872C"  # U(Unselected) 端口 — 橙黄
    _AGG_MEMBER_I_COLOR = "#8B5CF6"  # I(Individual) 端口 — 紫色

    @staticmethod
    def _agg_member_html(member: str) -> str:
        """将单个成员端口转为带状态颜色的 HTML"""
        m = re.match(r'(.+?)\((\w)\)\s*$', member)
        if m:
            port = m.group(1)
            status = m.group(2).upper()
            if status == "U":
                return f'<span style="color:{AnalysisDetailDialog._AGG_MEMBER_U_COLOR};font-weight:600;">{port}(U)</span>'
            elif status == "I":
                return f'<span style="color:{AnalysisDetailDialog._AGG_MEMBER_I_COLOR};">{port}(I)</span>'
            elif status == "D":
                return f'<span style="color:#CC0000;">{port}(D)</span>'
            elif status == "S":
                return f'<span style="color:#006600;">{port}(S)</span>'
            return f"{port}({status})"
        return member

    @staticmethod
    def _build_agg_html(entries: list) -> str:
        """构建聚合信息 HTML 表格"""
        parts = ['<table style="border-collapse:collapse;width:100%;font-size:12px;font-family:Consolas;">']
        # 表头
        agg_headers = [
            tr("detail_agg_group"),
            tr("detail_agg_desc"),
            tr("detail_agg_mode"),
            tr("detail_agg_members"),
        ]
        parts.append(
            '<tr style="border-bottom:2px solid #ddd;">'
            f'<th style="padding:2px 8px;text-align:left;color:#555;">{agg_headers[0]}</th>'
            f'<th style="padding:2px 8px;text-align:left;color:#555;">{agg_headers[1]}</th>'
            f'<th style="padding:2px 8px;text-align:left;color:#555;">{agg_headers[2]}</th>'
            f'<th style="padding:2px 8px;text-align:left;color:#555;">{agg_headers[3]}</th>'
            '</tr>')

        for agg in entries:
            iface = agg.get("interface", "")
            desc = agg.get("description", "")
            agg_type = agg.get("type", "")
            is_static = "静态" in agg_type or "static" in agg_type.lower()
            type_color = AnalysisDetailDialog._AGG_STATIC_COLOR if is_static else "#333"
            agg_type = _device_data_text(agg_type)

            # 渲染成员（带状态颜色）
            members_html = " ".join(
                AnalysisDetailDialog._agg_member_html(m)
                for m in agg.get("members", []))
            if not members_html:
                members_html = '<span style="color:#999;">N/A</span>'

            parts.append(
                '<tr style="border-bottom:1px solid #eee;">'
                f'<td style="padding:3px 8px;font-weight:600;">{iface}</td>'
                f'<td style="padding:3px 8px;color:#666;">{desc}</td>'
                f'<td style="padding:3px 8px;color:{type_color};'
                f'font-weight:700;">{agg_type}</td>'
                f'<td style="padding:3px 8px;">{members_html}</td>'
                '</tr>')

        parts.append('</table>')
        return "\n".join(parts)

    def _build_aggregation_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(4)

        aggs = self.data.get("aggregation", [])
        if not aggs:
            lb = QLabel(tr("detail_no_aggregation"))
            lb.setAlignment(Qt.AlignCenter)
            lb.setStyleSheet("color: #999; font-size: 13px; padding: 40px;")
            layout.addWidget(lb)
            layout.addStretch()
            return w

        # 分二层/三层
        l2_aggs = [a for a in aggs if "bridge" in a["interface"].lower()]
        l3_aggs = [a for a in aggs if "route" in a["interface"].lower()]

        def _make_agg_group(title: str, entries: list):
            """创建带标题的聚合组 GroupBox，使用 QTextEdit HTML 显示"""
            g = QGroupBox(title)
            g.setStyleSheet(GROUP_STYLE)
            gl = QVBoxLayout(g)
            gl.setSpacing(4)
            gl.setContentsMargins(4, 4, 4, 4)

            html = self._build_agg_html(entries)
            text = QTextEdit()
            text.setReadOnly(True)
            text.setHtml(html)
            text.setMinimumHeight(30 + len(entries) * 24)
            text.setMaximumHeight(60 + len(entries) * 28)
            text.setStyleSheet(
                "QTextEdit { border: none; background: transparent; }")
            text.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            gl.addWidget(text)
            layout.addWidget(g)

        if l2_aggs:
            _make_agg_group(tr("detail_agg_l2"), l2_aggs)
        if l3_aggs:
            _make_agg_group(tr("detail_agg_l3"), l3_aggs)

        layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidget(w)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        return scroll

    # ═════════════════════════════════════════════════
    #  Tab 3: 日志信息
    # ═════════════════════════════════════════════════

    # ═════════════════════════════════════════════════
    #  日志条目缓存和渲染
    # ═════════════════════════════════════════════════

    LOG_LEVEL_COLORS = {
        0: "#8B0000", 1: "#CC0000", 2: "#E53935",
        3: "#FF6600",
        4: "#CC8800",
        5: "#888888",
        6: "#888888",
        7: "#AAAAAA",
    }
    LOG_LEVEL_NAMES = {
        0: "Emergency", 1: "Alert", 2: "Critical",
        3: "Error", 4: "Warning",
        5: "Notification", 6: "Informational",
        7: "Debug",
    }

    def _load_log_entries(self):
        """解析原始日志文本，按行缓存到 self._log_entries"""
        self._log_entries = []
        raw = self._logbuffer_text
        if not raw:
            return
        log_re = re.compile(r'^%\S+.*?/(\d)/[\w-]+:')
        for line in raw.split("\n"):
            if not line.strip():
                continue  # 跳过空白行
            m = log_re.search(line)
            if m:
                level = int(m.group(1))
                color = self.LOG_LEVEL_COLORS.get(level, "#888888")
                escaped = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                html = f'<span style="color:{color}">{escaped}</span><br>'
                self._log_entries.append((level, html))
            else:
                escaped = line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                self._log_entries.append((None, f"{escaped}<br>"))

    def _render_log_display(self):
        """根据当前 _visible_log_levels 过滤并刷新日志显示"""
        if not self._log_entries:
            self._log_text.setPlainText(tr("detail_log_empty"))
            return
        parts = []
        for level, html in self._log_entries:
            if level is None or level in self._visible_log_levels:
                parts.append(html)
        self._log_text.setHtml("\n".join(parts))

    def _build_log_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(4)

        logs = self.data.get("logs", {})
        total = logs.get("total_entries", 0)

        # ── 统计卡片 ──
        card = QFrame()
        card.setStyleSheet("""
            QFrame { background: #f8f9fa; border: 1px solid #e0e0e0;
                     border-radius: 6px; padding: 8px; }
        """)
        card_layout = QHBoxLayout(card)
        card_layout.setSpacing(20)
        for label, key, color in [
            (tr("detail_log_stats"), "total_entries", "#333"),
            (tr("detail_log_critical"), "critical_count", "#CC0000"),
            (tr("detail_log_error"), "error_count", "#CC0000"),
            (tr("detail_log_warning"), "warning_count", "#FF6600"),
        ]:
            v = logs.get(key, 0)
            item = QLabel(f"<b style='font-size:18px;color:{color}'>{v}</b>"
                          f"<br><span style='font-size:11px;color:#888'>{label}</span>")
            item.setTextFormat(Qt.RichText)
            item.setAlignment(Qt.AlignCenter)
            card_layout.addWidget(item)

        # 级别图例（悬停提示）
        legend_btn = QPushButton("ⓘ")
        legend_btn.setFixedSize(22, 22)
        legend_btn.setStyleSheet("QPushButton { border: none; color: #aaa; font-size: 14px; }"
                                 "QPushButton:hover { color: #555; }")
        legend_tip = tr("detail_log_legend")
        legend_btn.setToolTip(legend_tip)
        card_layout.addWidget(legend_btn)
        card_layout.addStretch()
        layout.addWidget(card)

        # ── 日志级别过滤栏 ──
        filter_widget = QWidget()
        filter_layout = QHBoxLayout(filter_widget)
        filter_layout.setContentsMargins(0, 0, 0, 0)
        filter_layout.setSpacing(2)

        filter_label = QLabel(tr("detail_log_level_filter"))
        filter_label.setStyleSheet("font-weight: 600; font-size: 11px; color: #555;")
        filter_layout.addWidget(filter_label)

        for level in range(0, 8):
            name = self.LOG_LEVEL_NAMES.get(level, "Debug")
            color = self.LOG_LEVEL_COLORS.get(level, "#888888")
            cb = QCheckBox(f"{level} {name}")
            cb.setChecked(level <= 5)  # 默认 0-5 勾选
            cb.setStyleSheet(
                f"QCheckBox {{ color: {color}; font-size: 11px; spacing: 2px; }}"
                f"QCheckBox::indicator {{ width: 12px; height: 12px; }}")
            cb.stateChanged.connect(self._on_log_level_changed)
            self._level_checkboxes[level] = cb
            filter_layout.addWidget(cb)

        # 全选/全不选 按钮
        btn_toggle_all = QPushButton(tr("detail_log_select_all"))
        btn_toggle_all.setFixedHeight(20)
        btn_toggle_all.setStyleSheet(
            "QPushButton { font-size: 10px; padding: 0 8px;"
            " border: 1px solid #ccc; border-radius: 3px; background: #f5f5f5; }"
            "QPushButton:hover { background: #e8e8e8; }")
        btn_toggle_all.clicked.connect(self._on_toggle_all_levels)
        filter_layout.addWidget(btn_toggle_all)

        # 复制过滤后日志
        btn_copy_log = QPushButton(tr("detail_log_copy"))
        btn_copy_log.setFixedHeight(20)
        btn_copy_log.setStyleSheet(
            "QPushButton { font-size: 10px; padding: 0 8px;"
            " border: 1px solid #ccc; border-radius: 3px; background: #f5f5f5; }"
            "QPushButton:hover { background: #e8e8e8; }")
        btn_copy_log.clicked.connect(self._copy_filtered_log)
        filter_layout.addWidget(btn_copy_log)

        filter_layout.addStretch()
        layout.addWidget(filter_widget)

        # ── 日志内容（色标 + 级别过滤）──
        self._log_text = QTextEdit()
        self._log_text.setReadOnly(True)
        self._log_text.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self._log_text.setFont(QFont("Consolas", 9))
        self._log_text.setStyleSheet(
            "QTextEdit { border: 1px solid #e0e0e0; border-radius: 4px; }")

        # 初始渲染（默认级别 0-4）
        self._render_log_display()

        layout.addWidget(self._log_text, 1)
        return w

    # ── 级别筛选回调 ──

    def _on_log_level_changed(self):
        """勾选状态变更时重新渲染"""
        self._visible_log_levels.clear()
        for level, cb in self._level_checkboxes.items():
            if cb.isChecked():
                self._visible_log_levels.add(level)
        self._render_log_display()

    def _on_toggle_all_levels(self):
        """全选 / 全不选 切换"""
        any_unchecked = any(
            not cb.isChecked() for cb in self._level_checkboxes.values())
        for cb in self._level_checkboxes.values():
            cb.setChecked(any_unchecked)

    def _copy_filtered_log(self):
        """复制当前过滤显示的日志到剪贴板"""
        from PySide6.QtWidgets import QApplication
        text = self._log_text.toPlainText()
        if text:
            cb = QApplication.clipboard()
            cb.setText(text)
            btn = self.sender()
            if btn:
                old = btn.text()
                btn.setText(tr("detail_log_copied"))
                from PySide6.QtCore import QTimer
                QTimer.singleShot(1500, lambda: btn.setText(old))

    # ═════════════════════════════════════════════════
    #  Tab 4: 配置文件
    # ═════════════════════════════════════════════════

    def _build_config_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # 清理配置文本（去空行、统一换行），供显示和复制共用
        if self._config_text:
            cleaned = "\n".join(
                l.rstrip("\r") for l in self._config_text.split("\n")
                if l.strip()
            )
            self._config_cleaned = cleaned
        else:
            self._config_cleaned = ""

        # 顶栏：来源 + 导出路径（两行）+ 复制按钮
        top_bar = QHBoxLayout()

        # 左侧信息区域（两行垂直排列）
        info_layout = QVBoxLayout()
        info_layout.setSpacing(1)
        if self._config_text:
            src_label = QLabel(
                f"{tr('detail_config_source')}: {Path(self.record.get('file_path','')).name}")
            src_label.setStyleSheet("color: #888; font-size: 11px;")
            info_layout.addWidget(src_label)

            backup_path = self.data.get("config_backup_path", "")
            if backup_path and Path(backup_path).exists():
                exp_label = QLabel(f"{tr('detail_config_exported')}: {backup_path}")
                exp_label.setStyleSheet("color: #2a7; font-size: 11px;")
                exp_label.setToolTip(backup_path)
                info_layout.addWidget(exp_label)
        else:
            info_layout.addWidget(QLabel(tr("detail_config_not_found")))

        top_bar.addLayout(info_layout)
        top_bar.addStretch()

        if self._config_text:
            btn_copy = QPushButton(tr("detail_config_copy"))
            btn_copy.setFixedHeight(24)
            btn_copy.setStyleSheet(
                "QPushButton { font-size: 11px; padding: 0 12px;"
                " border: 1px solid #ccc; border-radius: 3px; background: #f5f5f5; }"
                "QPushButton:hover { background: #e8e8e8; }")
            btn_copy.clicked.connect(self._copy_config)
            top_bar.addWidget(btn_copy)

        layout.addLayout(top_bar)

        text = QTextEdit()
        text.setReadOnly(True)
        text.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        text.setFont(QFont("Consolas", 9))
        text.setStyleSheet(
            "QTextEdit { border: 1px solid #e0e0e0; border-radius: 4px; }")
        text.setPlainText(self._config_cleaned or tr("detail_config_empty"))
        layout.addWidget(text, 1)
        return w
    def _copy_config(self):
        """复制配置文件内容到剪贴板"""
        from PySide6.QtWidgets import QApplication
        cb = QApplication.clipboard()
        cb.setText(self._config_cleaned)
        # 按钮反馈
        btn = self.sender()
        if btn:
            old_text = btn.text()
            btn.setText(tr("detail_log_copied"))
            from PySide6.QtCore import QTimer
            QTimer.singleShot(1500, lambda: btn.setText(old_text))

    # ═════════════════════════════════════════════════
    #  Tab 5: 问题与建议
    # ═════════════════════════════════════════════════

    def _build_issues_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        issues = self.data.get("issues", [])
        suggestions = self.data.get("suggestions", [])

        if issues:
            tree = QTreeWidget()
            tree.setHeaderLabels([
                tr("detail_issues_column_type"),
                tr("detail_issues_column_severity"),
                tr("detail_issues_column_detail"),
            ])
            tree.setColumnWidth(0, 120)
            tree.setColumnWidth(1, 90)
            tree.setStyleSheet(
                "QTreeWidget { border: 1px solid #e0e0e0; border-radius: 4px; }"
                "QHeaderView::section { font-weight: 600; padding: 4px; }")

            for iss in issues:
                item = QTreeWidgetItem([
                    iss.get("type", ""),
                    iss.get("severity", ""),
                    _translate_issue_detail(iss.get("detail", "")),
                ])
                sev = iss.get("severity", "")
                if sev == "critical":
                    item.setForeground(1, QColor("#CC0000"))
                elif sev == "warning":
                    item.setForeground(1, QColor("#FF6600"))
                tree.addTopLevelItem(item)

            layout.addWidget(QLabel(tr("detail_issues_found", len(issues))))
            layout.addWidget(tree, 1)
        else:
            lb = QLabel(tr("detail_no_issues"))
            lb.setStyleSheet("font-size: 14px; color: #00AA00; padding: 20px;")
            lb.setAlignment(Qt.AlignCenter)
            layout.addWidget(lb)

        if suggestions:
            label = QLabel(tr("detail_issues_suggestions"))
            label.setStyleSheet("font-weight: 600; margin-top: 8px;")
            layout.addWidget(label)
            text = QTextEdit()
            text.setReadOnly(True)
            text.setTextInteractionFlags(
                Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            text.setMaximumHeight(120)
            text.setStyleSheet(
                "QTextEdit { border: 1px solid #e0e0e0; border-radius: 4px; }")
            text.setPlainText("\n".join(f"• {_translate_suggestion(s)}" for s in suggestions))
            layout.addWidget(text)

        layout.addStretch()
        return w



    # ═════════════════════════════════════════════════
    #  Tab（安全设备）: 会话与NAT
    # ═════════════════════════════════════════════════

    def _build_security_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setSpacing(4)

        sec = self.data.get("security_device", {})

        # 会话统计
        g1 = QGroupBox(tr("detail_session_stats"))
        g1.setStyleSheet(GROUP_STYLE)
        f1 = QFormLayout(g1)
        f1.setSpacing(4)
        f1.setLabelAlignment(Qt.AlignRight)
        _add_row(f1, tr("detail_session_current"), str(sec.get("session_current", 0)))
        _add_row(f1, tr("detail_session_max"), str(sec.get("session_max", 0)))
        if sec.get("session_max", 0) > 0:
            ratio = sec["session_current"] / sec["session_max"]
            ratio_color = "#CC0000" if ratio > 0.8 else (
                "#FF6600" if ratio > 0.6 else "#222")
            _add_colored_row(f1, tr("detail_session_ratio"), f"{ratio:.1%}", ratio_color)
        layout.addWidget(g1)

        # NAT 配置
        g2 = QGroupBox(tr("detail_nat_config"))
        g2.setStyleSheet(GROUP_STYLE)
        f2 = QFormLayout(g2)
        f2.setSpacing(4)
        f2.setLabelAlignment(Qt.AlignRight)
        _add_row(f2, tr("detail_nat_total"), str(sec.get("nat_rules_total", 0)))
        inactive = sec.get("nat_inactive", 0)
        inactive_color = "#CC0000" if inactive > 0 else "#222"
        _add_colored_row(f2, tr("detail_nat_inactive"), str(inactive), inactive_color)
        layout.addWidget(g2)

        # 安全设备专用告警
        sec_issues = sec.get("issues", [])
        if sec_issues:
            g3 = QGroupBox(tr("detail_security_alerts"))
            g3.setStyleSheet(GROUP_STYLE)
            f3 = QFormLayout(g3)
            f3.setSpacing(4)
            for iss in sec_issues:
                color = "#CC0000" if iss["severity"] == "critical" else "#FF6600"
                _add_colored_row(f3, iss["type"], iss["detail"], color)
            layout.addWidget(g3)

        layout.addStretch()
        return w

    # ═════════════════════════════════════════════════
    #  Tab（路由设备）: 路由协议
    # ═════════════════════════════════════════════════

    def _build_router_tab(self) -> QWidget:
        # 内容面板
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSpacing(4)
        layout.setContentsMargins(0, 0, 0, 0)

        rt = self.data.get("router", {})

        g1 = QGroupBox(tr("detail_router_protocols"))
        g1.setStyleSheet(GROUP_STYLE)
        f1 = QFormLayout(g1)
        f1.setSpacing(4)
        f1.setLabelAlignment(Qt.AlignRight)

        protocols = rt.get("protocols", [])
        _add_row(f1, tr("detail_router_protocols_running"), ", ".join(protocols) if protocols else "N/A")
        _add_row(f1, tr("detail_router_ospf_neighbors"), str(rt.get("ospf_neighbors", 0)))
        _add_row(f1, tr("detail_router_bgp_peers"), str(rt.get("bgp_peers", 0)))
        _add_row(f1, tr("detail_router_routes"), str(rt.get("routes_total", 0)))
        layout.addWidget(g1)

        # OSPF 原文
        ospf_raw = rt.get("ospf_raw", "")
        if ospf_raw:
            g2 = QGroupBox(tr("detail_router_ospf"))
            g2.setStyleSheet(GROUP_STYLE)
            gl2 = QVBoxLayout(g2)
            cleaned = "\n".join(l for l in ospf_raw.split("\n") if l.strip())
            lb2 = QLabel(cleaned)
            lb2.setTextInteractionFlags(
                Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            lb2.setFont(QFont("Consolas", 9))
            lb2.setStyleSheet("color: #222;")
            gl2.addWidget(lb2)
            layout.addWidget(g2)

        # BGP 原文
        bgp_raw = rt.get("bgp_raw", "")
        if bgp_raw:
            g3 = QGroupBox("BGP")
            g3.setStyleSheet(GROUP_STYLE)
            gl3 = QVBoxLayout(g3)
            cleaned = "\n".join(l for l in bgp_raw.split("\n") if l.strip())
            lb3 = QLabel(cleaned)
            lb3.setTextInteractionFlags(
                Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
            lb3.setFont(QFont("Consolas", 9))
            lb3.setStyleSheet("color: #222;")
            gl3.addWidget(lb3)
            layout.addWidget(g3)

        layout.addStretch()

        # 整个内容包进滚动区域，避免内部出现丑陋的独立滚动条
        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        return scroll

    _BTN_SMALL = """
        QPushButton {
            background: #f0f0f0; color: #333;
            border: 1px solid #d0d0d0; padding: 2px 10px;
            border-radius: 3px; font-size: 11px;
        }
        QPushButton:hover { background: #e0e0e0; }
    """

    # ═════════════════════════════════════════════════
