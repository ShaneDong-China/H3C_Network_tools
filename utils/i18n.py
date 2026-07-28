"""
国际化 / 语言切换模块
- 支持中文（zh）和英文（en）
- 使用 tr() 函数获取当前语言的文本
- 语言切换时通过 LanguageSignals.changed 通知所有 UI 组件

用法:
    from utils.i18n import tr, set_language, get_language, language_changed
    set_language("en")
    label.setText(tr("key"))
    language_changed.connect(self.retranslate_ui)
"""
from __future__ import annotations
import re


# ═════════════════════════════════════════════════════
#  翻译字典
# ═════════════════════════════════════════════════════

T: Dict[str, Dict[str, str]] = {
    "zh": {
        # ── 主窗口 ──
        "app_title": "H3C 网络设备批量诊断采集分析工具",
        "tab_collect": "📋 诊断信息采集",
        "tab_analysis": "📊 诊断数据分析",
        "tab_startup": "⚙ 开局配置",
        "about_btn": "关于",
        "about_title": "关于",
        "about_close": "关闭",
        "lang_btn": "设置语言",
        "lang_settings_title": "语言设置",
        "lang_settings_prompt": "请选择界面语言：",
        "lang_zh": "中文",
        "lang_en": "English",
        "lang_restart_hint": "更改语言后程序将自动重启以使设置生效。",
        "lang_busy_title": "任务运行中",
        "lang_busy_msg": "当前有任务正在运行（检测/采集/分析），\n请等待任务完成后重试。",

        # ── 关于对话框 ──
        "about_version": "版本",
        "about_release_date": "发布日期",
        "about_developer": "开发人员",
        "about_unknown": "未知",
        "about_github": "GitHub",

        # ── 状态栏 ──
        "status_ready": "就绪",
        "status_collect": "诊断信息采集",
        "status_analysis": "诊断数据分析",
        "status_startup": "开局配置（开发中）",

        # ── Device Table Model 列标题 ──
        "col_ip": "IP地址",
        "col_hostname": "设备名称",
        "col_type": "设备类型",
        "col_model": "设备型号",
        "col_version": "系统版本",
        "col_cpu": "CPU",
        "col_memory": "MEM",
        "col_serial": "SN",
        "col_port": "端口",
        "col_username": "用户名",
        "col_status": "设备状态",
        "col_collect_status": "采集状态",
        "col_action": "操作",
        "col_checked": "",

        # ── CollectPage ──
        "btn_import": "📥 导入表格",
        "btn_import_tip": "从 Excel 文件导入设备列表",
        "btn_add": "➕ 新增条目",
        "btn_add_tip": "手动添加一台设备",
        "btn_delete": "🗑 删除条目",
        "btn_delete_tip": "删除选中的设备",
        "btn_export": "📤 选中导出",
        "btn_export_tip": "导出采集结果",
        "btn_columns": "⚙ 列设置",
        "btn_columns_tip": "设置表格显示的列",
        "btn_select_all": "全选",
        "btn_select_all_tip": "全选/取消全选",
        "btn_deselect_all": "全不选",
        "btn_detect": "🔍 状态检测",
        "btn_detect_tip": "SSH 登录设备并采集基本信息",
        "btn_collect": "📡 诊断采集",
        "btn_collect_tip": "对选中的设备执行诊断采集",
        "log_title": "运行日志",
        "log_clear": "清空",
        "log_placeholder": "操作日志将显示在这里...",
        "collect_status_pending": "未采集",
        "collect_status_queued": "排队中",
        "collect_status_collecting": "采集中",
        "collect_status_done": "已完成",
        "collect_status_failed": "失败",

        # ── 设备状态 ──
        "status_online": "在线",
        "status_offline": "离线",
        "status_auth_fail": "认证失败",
        "status_timeout": "连接超时",
        "status_ssh_unreachable": "SSH不可达",
        "status_cmd_fail": "命令执行失败",
        "status_undetected": "未检测",
        "status_detecting": "检测中",

        # ── 设备详情 ──
        "detail_title": "设备详情",
        "detail_diag_file": "诊断文件",
        "detail_none": "无",
        "detail_na": "N/A",

        # ── 添加设备 ──
        "add_device_title": "添加设备",
        "add_ip": "IP 地址:",
        "add_ip_ph": "10.1.1.1",
        "add_port": "端口:",
        "add_username": "用户名:",
        "add_password": "密码:",
        "add_password_ph": "输入密码",
        "add_invalid": "输入无效",

        # ── 列设置 ──
        "column_title": "列设置",
        "column_hint": "勾选需要在表格中显示的列:",
        "column_select_all": "全选",
        "column_deselect_all": "全不选",
        "column_reset": "恢复默认",
        "column_ip_required": "IP 地址列必须显示",
        "column_action_required": "操作列必须显示",

        # ── AnalysisPage ──
        "btn_scan": "🔍 扫描",
        "btn_scan_tip": "重新扫描诊断文件目录",
        "btn_upload": "📤 上传文件",
        "btn_upload_tip": "手动上传诊断文件到 data/upload/",
        "btn_delete_file": "🗑 删除",
        "btn_delete_file_tip": "删除选中的文件及分析记录（选中行后点击）",
        "btn_export_report": "📥 导出报告",
        "btn_export_report_tip": "导出选中行的分析报告（仅已分析文件）",
        "file_list_title": "诊断文件列表",
        "scan_result": "扫描完成，共 {} 个诊断文件",
        "scan_new": "（新增 {} 个）",
        "scan_reduced": "（减少 {} 个）",
        "scan_result_title": "扫描结果",

        # ── AnalysisPage 文件表头 ──
        "file_col_seq": "#",
        "file_col_filename": "文件名",
        "file_col_hostname": "设备名称",
        "file_col_device_type": "设备类型",
        "file_col_source": "来源",
        "file_col_size": "文件大小",
        "file_col_status": "分析状态",
        "file_col_analyzed_at": "分析时间",
        "file_col_operate": "操作",

        # ── AnalysisPage 状态 ──
        "analysis_pending": "⚪ 未分析",
        "analysis_failed": "❌ 失败",
        "analysis_status_normal": "正常",
        "analysis_status_warning": "警告",
        "analysis_status_critical": "严重",
        "analysis_tooltip_pending": "未分析",
        "analysis_tooltip_failed": "分析失败",
        "analysis_tooltip_analyzed": "已分析",

        # ── AnalysisPage 操作按钮 ──
        "action_analyzing": "⏳",
        "action_analyzing_tip": "正在分析中，请稍候",
        "action_reanalyze": "↻",
        "action_reanalyze_tip": "重新分析此文件",
        "action_analyze": "▶",
        "action_analyze_tip": "分析此诊断文件",
        "action_detail_tip_disabled_analyzing": "分析中，暂无法查看",
        "action_detail_tip_disabled": "请先分析此文件",
        "action_detail_tip": "查看详情",

        # ── AnalysisPage 来源 ──
        "source_auto": "自动采集",
        "source_upload": "手动上传",

        # ── AnalysisPage 设备类型 ──
        "device_type_security": "安全设备",
        "device_type_switch_router": "路由交换",
        "device_type_unknown": "未知",

        # ── 分析详情对话框 ──
        "detail_tab_basic": "基本信息与硬件",
        "detail_tab_aggregation": "聚合信息",
        "detail_tab_security": "会话与NAT",
        "detail_tab_router": "路由协议",
        "detail_tab_log": "日志信息",
        "detail_tab_config": "配置文件",
        "detail_tab_issues": "问题与建议",
        "detail_dialog_title": "诊断分析简要",

        "detail_basic_info": "基本信息",
        "detail_hardware": "硬件状态",
        "detail_stack": "堆叠信息",
        "detail_stack_status": "堆叠状态",
        "detail_stacked": "✅ 已堆叠",
        "detail_role": "角色",
        "detail_member_count": "成员数量",
        "detail_member_ids": "成员编号",
        "detail_mad_status": "MAD 状态",
        "detail_irf_info": "IRF 信息",
        "detail_port_config": "端口配置",
        "detail_device_name": "设备名称",
        "detail_device_type": "设备类型",
        "detail_model": "设备型号",
        "detail_version": "系统版本",
        "detail_serial": "序列号",
        "detail_clock": "系统时间",
        "detail_timezone": "时区",
        "detail_uptime": "运行时长",
        "detail_cpu": "CPU 使用率",
        "detail_memory": "内存使用率",
        "detail_temperature": "温度",
        "detail_fan": "风扇状态",
        "detail_fan_list": "风扇列表",
        "detail_power": "电源列表",
        "detail_power_total": "总功率",
        "detail_session_stats": "会话统计",
        "detail_session_current": "当前会话数",
        "detail_session_max": "历史最大会话数",
        "detail_session_ratio": "会话使用率",
        "detail_nat_config": "NAT 配置",
        "detail_nat_total": "NAT 规则总数",
        "detail_nat_inactive": "无效规则数",
        "detail_security_alerts": "安全设备告警",

        "detail_no_aggregation": "未配置聚合端口",
        "detail_agg_l2": "二层接口聚合",
        "detail_agg_l3": "三层接口聚合",
        "detail_agg_group": "聚合组",
        "detail_agg_desc": "描述",
        "detail_agg_mode": "模式",
        "detail_agg_members": "成员端口",

        "detail_log_stats": "总条目",
        "detail_log_critical": "严重",
        "detail_log_error": "错误",
        "detail_log_warning": "警告",
        "detail_log_level_filter": "级别过滤:",
        "detail_log_select_all": "全选",
        "detail_log_copy": "📋 复制日志",
        "detail_log_copied": "✅ 已复制",
        "detail_log_empty": "日志缓冲区为空或未找到日志段落",
        "detail_log_legend": (
            "<b>日志级别说明</b><br>"
            "🔴 <b>0</b> Emergency — 设备不可用<br>"
            "🔴 <b>1</b> Alert — 重大故障<br>"
            "🔴 <b>2</b> Critical — 严重告警<br>"
            "🟠 <b>3</b> Error — 错误信息<br>"
            "🟡 <b>4</b> Warning — 警告信息<br>"
            "⚪ <b>5</b> Notification — 通知<br>"
            "⚪ <b>6</b> Informational — 常规信息<br>"
            "⚫ <b>7</b> Debug — 调试信息"
        ),

        "detail_config_source": "来源",
        "detail_config_exported": "📁 已导出",
        "detail_config_empty": "配置文件内容为空",
        "detail_config_not_found": "未找到配置内容",
        "detail_config_copy": "📋 复制",
        "detail_config_copied": "✅ 已复制",

        "detail_issues_found": "发现 {} 个问题:",
        "detail_no_issues": "✅ 未发现异常",
        "detail_issues_suggestions": "整改建议:",
        "detail_issues_column_type": "问题类型",
        "detail_issues_column_severity": "严重程度",
        "detail_issues_column_detail": "详情",

        "detail_router_protocols": "路由协议",
        "detail_router_protocols_running": "运行协议",
        "detail_router_ospf": "OSPF",
        "detail_router_bgp": "BGP",
        "detail_router_ospf_neighbors": "OSPF 邻居数",
        "detail_router_bgp_peers": "BGP 对等体数",
        "detail_router_routes": "路由表条目数",

        # ── Issue/Suggestion Translation ──
        "issue_cpu_usage": "CPU 使用率",
        "issue_mem_usage": "内存使用率",
        "issue_fan_abnormal": "风扇状态异常",
        "issue_mad_abnormal": "MAD 状态异常",
        "issue_mad_disabled": "MAD 未启用，存在堆叠分裂风险",
        "issue_log_count_prefix": "日志中存在",
        "issue_log_severity_suffix": "条 0-3 级告警日志",
        "issue_log_error_suffix": "条错误",
        "issue_log_has_critical": "（含严重告警）",
        "issue_over_90": "超过 90%",
        "issue_over_70": "超过 70%",
        "issue_agg_prefix": "聚合组",
        "issue_agg_unselected": "存在未选中端口",
        "issue_session_high": "会话数 {}/{}({}%)，超过 80%",
        "issue_nat_inactive": "NAT 无效规则 {}/{}({}%)，建议清理",
        "issue_attack_detected": "检测到攻击防御统计中存在攻击记录，请登录设备查看详情",
        "issue_ospf_not_full": "有 {} 个 OSPF 邻居未达到 Full 状态",
        "issue_bgp_not_established": "有 {} 个 BGP 对等体未达到 Established 状态",
        "sug_check_agg_full": "检查聚合组 {} 的成员链路质量或 LACP 协商状态",
        "sug_check_abnormal_process": "检查是否存在异常进程或广播风暴",
        "sug_monitor_cpu": "监控 CPU 趋势，排查高负载原因",
        "sug_check_mem_leak": "检查是否存在内存泄漏，建议重启设备",
        "sug_check_mem_trend": "检查内存使用趋势，考虑升级内存或优化配置",
        "sug_check_fan": "立即检查风扇硬件，防止过热",
        "sug_fix_mad_conflict": "检查堆叠 MAD 配置，修复冲突",
        "sug_enable_mad": "建议启用 MAD 检测功能",
        "sug_check_log_critical": "检查 0-3 级日志对应的故障原因，优先处理 Emergency/Alert 级别事件",
        "sug_check_agg_prefix": "检查聚合组",

        # ── CollectPage 对话框消息 ──
        "msg_import_title": "选择 Excel 文件",
        "msg_import_filter": "Excel 文件 (*.xlsx *.xls);;所有文件 (*)",
        "msg_import_log": "正在读取:",
        "msg_import_done": "导入完成: {} 台设备",
        "msg_import_fail": "导入失败",
        "msg_delete_confirm_title": "确认删除",
        "msg_delete_confirm": "确定删除选中的 {} 台设备？",
        "msg_delete_single": "确定删除设备",
        "msg_delete_done": "已删除 {} 台设备",
        "msg_delete_no_selection": "请先勾选要删除的设备",
        "msg_detect_no_selection": "请先勾选要检测的设备",
        "msg_detect_start": "开始检测 {} 台设备（线程池并行）...",
        "msg_detect_done": "设备状态检测完成",
        "msg_collect_no_selection": "请先勾选要采集的设备",
        "msg_collect_start": "开始采集勾选的 {} 台设备诊断信息...",
        "msg_collect_done": "诊断采集完成",
        "msg_collect_stuck": "有 {} 台设备未正常返回结果，已标记为「失败」",
        "msg_export_no_selection": "请先勾选要导出的设备",
        "msg_export_dir": "选择导出目录",
        "msg_export_done": "导出完成",
        "msg_export_fail": "导出失败",
        "msg_clear_all_confirm": "确定清空所有设备？",
        "msg_clear_all_title": "确认清空",

        # ── AnalysisPage 对话框消息 ──
        "msg_upload_title": "选择诊断文件",
        "msg_upload_filter": "诊断文件 (*_diag.txt *.txt);;所有文件 (*)",
        "msg_upload_exists": "文件已存在",
        "msg_upload_exists_detail": "文件已存在:\n{}\n\n是否覆盖？",
        "msg_upload_fail": "上传失败",
        "msg_delete_no_selection_file": "请先选择要删除的文件（点击行选中）",
        "msg_delete_analyzing": "有 {} 个文件正在分析中，请等待分析完成后再删除",
        "msg_delete_confirm_file": "确定删除 {} 个文件及其分析记录？\n（物理文件将被删除）",
        "msg_delete_single_confirm": "确定删除该文件及其分析记录？",
        "msg_delete_single_analyzing": "该文件正在分析中，请稍候",
        "msg_delete_cannot": "无法删除",
        "msg_export_no_selection_file": "请先选择要导出的文件（点击行选中）",
        "msg_export_no_analyzed": "选中的文件中没有已分析完成的记录",
        "msg_export_select_dir": "选择导出目录",
        "msg_export_report_done": "已导出 {} 份报告到 {}",

        # ── 分析详情导出报告 ──
        "report_title": "诊断分析报告",
        "report_device_ip": "设备IP",
        "report_device_name": "设备名",
        "report_analyzed_at": "分析时间",
        "report_diag_file": "诊断文件",
        "report_basic_info": "基本信息",

        # ── collect_page 日志消息 ──
        "log_threadpool": "线程池: 最大并发 {} 线程",
        "log_import_reading": "正在读取: {}",
        "log_import_fail": "导入失败: {}",
        "log_import_done": "导入完成: {} 台设备",
        "log_device_added": "已添加设备: {}",
        "log_delete_no_sel": "请先勾选要删除的设备",
        "log_deleted": "已删除 {} 台设备",
        "log_device_deleted": "已删除: {}",
        "log_detect_no_sel": "请先勾选要检测的设备",
        "log_detect_start": "开始检测 {} 台设备（线程池并行）...",
        "log_detect_done": "设备状态检测完成",
        "log_collect_no_sel": "请先勾选要采集的设备",
        "log_collect_start": "开始采集勾选的 {} 台设备诊断信息...",
        "log_collect_single": "开始采集: {}",
        "log_status_updated": "[{}] 状态更新为「{}」",
        "log_device_not_found": "[{}] 在设备列表中未找到，状态无法更新",
        "log_collect_done": "诊断采集完成",
        "log_export_no_sel": "请先勾选要导出的设备",
        "log_export_done": "导出完成: {}",
        "log_export_fail": "导出失败: {}",
        "log_cleared": "已清空所有设备",
        "log_deselected": "已取消全选",
        "log_selected_all": "已全选 {} 台设备",
        "log_config_save_fail": "保存配置失败: {}",
        "log_config_load_fail": "加载配置失败: {}",

        # ── StartupPage ──
        "startup_title": "开局配置",
        "startup_hint": "此功能正在开发中...",
        "startup_features": "后续将支持:\n"
                            "• 串口开局配置\n"
                            "• IRF 堆叠配置\n"
                            "• MAD BFD 配置\n"
                            "• SSH 基础配置\n"
                            "• 配置脚本生成与推送",

        # ── CommandPage ──
        "tab_command": "命令生成工具",
        "cmd_vendor": "设备厂商:",
        "cmd_model": "设备型号:",
        "cmd_generate": "📋 生成配置命令",
        "cmd_copy": "📋 复制配置命令",
        "cmd_clear": "🗑 清空生成命令",
        "cmd_output_placeholder": "生成的命令将显示在这里...",
        "cmd_status_ready": "就绪",
        "cmd_status_generated": "已生成 {} 条命令",
        "cmd_status_copied": "✅ 已复制到剪贴板",
        "cmd_status_no_feature": "请至少选择一个功能",
        "cmd_status_param_error": "参数验证失败",
        "cmd_status_generating": "命令生成中...",
        "cmd_feat_irf_stacking_primary": "配置IRF堆叠-主设备",
        "cmd_feat_irf_stacking_secondary": "配置IRF堆叠-从设备",
        "cmd_feat_ssh": "配置SSH",
        "cmd_feat_mad_single": "配置MAD-单线(VLAN+端口)",
        "cmd_feat_mad_dual_switch": "配置MAD-双线交换机(VLAN+聚合)",
        "cmd_feat_mad_dual_router": "配置MAD-双线路由器/防火墙(三层聚合)",
        "cmd_feat_ntp": "配置NTP",
        "cmd_feat_auto_archive": "配置自动归档",

        # ── 更新 ──
        "update_check": "检查更新",
        "update_current": "已是最新版本",
        "update_available": "更新",
        "update_downloading": "下载中",
        "update_confirm_title": "确认更新",
        "update_confirm_msg": "发现新版本 v{}，是否立即更新？\n程序将自动重启以完成更新。",
        "update_busy_title": "任务运行中",
        "update_busy_msg": "当前有任务正在运行（检测/采集/分析），\n请等待任务完成后重试。",
        "update_error_title": "更新失败",
        "update_error_network": "网络连接失败，请检查网络后重试。",
        "update_error_verify": "文件完整性校验失败，下载可能已损坏。",
        "update_log_start": "=== 更新开始 ===",
        "update_log_success": "更新成功",
        "update_log_failure": "更新失败",
    },

    "en": {
        # ── Main Window ──
        "app_title": "H3C Network Device Diagnostic Tool",
        "tab_collect": "📋 Diagnostic Collection",
        "tab_analysis": "📊 Diagnostic Analysis",
        "tab_startup": "⚙ Startup Config",
        "about_btn": "About",
        "about_title": "About",
        "about_close": "Close",
        "lang_btn": "Language",
        "lang_settings_title": "Language Settings",
        "lang_settings_prompt": "Select interface language:",
        "lang_zh": "中文",
        "lang_en": "English",
        "lang_restart_hint": "The program will restart to apply the language change.",
        "lang_busy_title": "Tasks Running",
        "lang_busy_msg": "There are tasks in progress (detect/collect/analyze).\nPlease wait for them to finish before changing the language.",

        # ── About Dialog ──
        "about_version": "Version",
        "about_release_date": "Release Date",
        "about_developer": "Developer",
        "about_unknown": "Unknown",
        "about_github": "GitHub",

        # ── Status Bar ──
        "status_ready": "Ready",
        "status_collect": "Diagnostic Collection",
        "status_analysis": "Diagnostic Analysis",
        "status_startup": "Startup Config (Dev)",

        # ── Column Headers ──
        "col_ip": "IP",
        "col_hostname": "Device Name",
        "col_type": "Device Type",
        "col_model": "Model",
        "col_version": "Version",
        "col_cpu": "CPU",
        "col_memory": "MEM",
        "col_serial": "SN",
        "col_port": "Port",
        "col_username": "Username",
        "col_status": "Device Status",
        "col_collect_status": "Collect Status",
        "col_action": "Action",
        "col_checked": "",

        # ── CollectPage ──
        "btn_import": "📥 Import",
        "btn_import_tip": "Import device list from Excel",
        "btn_add": "➕ Add",
        "btn_add_tip": "Add a device manually",
        "btn_delete": "🗑 Delete",
        "btn_delete_tip": "Delete selected devices",
        "btn_export": "📤 Export",
        "btn_export_tip": "Export collection results",
        "btn_columns": "⚙ Columns",
        "btn_columns_tip": "Configure visible columns",
        "btn_select_all": "Select All",
        "btn_select_all_tip": "Select/Deselect all devices",
        "btn_deselect_all": "Deselect All",
        "btn_detect": "🔍 Detect",
        "btn_detect_tip": "SSH to devices and collect basic info",
        "btn_collect": "📡 Collect",
        "btn_collect_tip": "Run diagnostic collection on selected devices",
        "log_title": "Log",
        "log_clear": "Clear",
        "log_placeholder": "Operation logs will appear here...",
        "collect_status_pending": "Pending",
        "collect_status_queued": "Queued",
        "collect_status_collecting": "Collecting",
        "collect_status_done": "Completed",
        "collect_status_failed": "Failed",

        # ── Device Status ──
        "status_online": "Online",
        "status_offline": "Offline",
        "status_auth_fail": "Auth Failed",
        "status_timeout": "Timeout",
        "status_ssh_unreachable": "SSH Unreachable",
        "status_cmd_fail": "Command Failed",
        "status_undetected": "Not Detected",
        "status_detecting": "Detecting",

        # ── Device Detail ──
        "detail_title": "Device Details",
        "detail_diag_file": "Diagnostic File",
        "detail_none": "None",
        "detail_na": "N/A",

        # ── Add Device ──
        "add_device_title": "Add Device",
        "add_ip": "IP Address:",
        "add_ip_ph": "10.1.1.1",
        "add_port": "Port:",
        "add_username": "Username:",
        "add_password": "Password:",
        "add_password_ph": "Enter password",
        "add_invalid": "Invalid Input",

        # ── Column Settings ──
        "column_title": "Column Settings",
        "column_hint": "Select columns to display:",
        "column_select_all": "Select All",
        "column_deselect_all": "Deselect All",
        "column_reset": "Reset Default",
        "column_ip_required": "IP column is required",
        "column_action_required": "Action column is required",

        # ── AnalysisPage ──
        "btn_scan": "🔍 Scan",
        "btn_scan_tip": "Rescan diagnostic file directory",
        "btn_upload": "📤 Upload",
        "btn_upload_tip": "Upload diagnostic files to data/upload/",
        "btn_delete_file": "🗑 Delete",
        "btn_delete_file_tip": "Delete selected files and analysis records",
        "btn_export_report": "📥 Export Report",
        "btn_export_report_tip": "Export analysis report for selected files",
        "file_list_title": "Diagnostic Files",
        "scan_result": "Scan completed, {} files found",
        "scan_new": "({} new)",
        "scan_reduced": "({} removed)",
        "scan_result_title": "Scan Result",

        # ── AnalysisPage File Table Headers ──
        "file_col_seq": "#",
        "file_col_filename": "Filename",
        "file_col_hostname": "Device Name",
        "file_col_device_type": "Type",
        "file_col_source": "Source",
        "file_col_size": "Size",
        "file_col_status": "Status",
        "file_col_analyzed_at": "Analyzed At",
        "file_col_operate": "Action",

        # ── AnalysisPage Status ──
        "analysis_pending": "⚪ Pending",
        "analysis_failed": "❌ Failed",
        "analysis_status_normal": "Normal",
        "analysis_status_warning": "Warning",
        "analysis_status_critical": "Critical",
        "analysis_tooltip_pending": "Not analyzed",
        "analysis_tooltip_failed": "Analysis failed",
        "analysis_tooltip_analyzed": "Analyzed",

        # ── AnalysisPage Action Buttons ──
        "action_analyzing": "⏳",
        "action_analyzing_tip": "Analyzing, please wait",
        "action_reanalyze": "↻",
        "action_reanalyze_tip": "Re-analyze this file",
        "action_analyze": "▶",
        "action_analyze_tip": "Analyze this file",
        "action_detail_tip_disabled_analyzing": "Cannot view during analysis",
        "action_detail_tip_disabled": "Please analyze first",
        "action_detail_tip": "View details",

        # ── AnalysisPage Source ──
        "source_auto": "Auto",
        "source_upload": "Manual",

        # ── AnalysisPage Device Type ──
        "device_type_security": "Security",
        "device_type_switch_router": "Switch/Router",
        "device_type_unknown": "Unknown",

        # ── Analysis Detail Dialog ──
        "detail_tab_basic": "Basic Info & Hardware",
        "detail_tab_aggregation": "Aggregation",
        "detail_tab_security": "Sessions & NAT",
        "detail_tab_router": "Routing",
        "detail_tab_log": "Logs",
        "detail_tab_config": "Config",
        "detail_tab_issues": "Issues & Suggestions",
        "detail_dialog_title": "Diagnostic Analysis",

        "detail_basic_info": "Basic Info",
        "detail_hardware": "Hardware Status",
        "detail_stack": "Stack Info",
        "detail_stack_status": "Stack Status",
        "detail_stacked": "✅ Stacked",
        "detail_role": "Role",
        "detail_member_count": "Members",
        "detail_member_ids": "Member IDs",
        "detail_mad_status": "MAD Status",
        "detail_irf_info": "IRF Info",
        "detail_port_config": "Port Config",
        "detail_device_name": "Device Name",
        "detail_device_type": "Device Type",
        "detail_model": "Model",
        "detail_version": "Version",
        "detail_serial": "Serial",
        "detail_clock": "System Time",
        "detail_timezone": "Timezone",
        "detail_uptime": "Uptime",
        "detail_cpu": "CPU Usage",
        "detail_memory": "Memory Usage",
        "detail_temperature": "Temperature",
        "detail_fan": "Fan Status",
        "detail_fan_list": "Fans",
        "detail_power": "Power Supplies",
        "detail_power_total": "Total Power",
        "detail_session_stats": "Session Stats",
        "detail_session_current": "Current Sessions",
        "detail_session_max": "Max Sessions",
        "detail_session_ratio": "Session Ratio",
        "detail_nat_config": "NAT Config",
        "detail_nat_total": "NAT Rules",
        "detail_nat_inactive": "Inactive Rules",
        "detail_security_alerts": "Security Alerts",

        "detail_no_aggregation": "No aggregation ports configured",
        "detail_agg_l2": "L2 Aggregation",
        "detail_agg_l3": "L3 Aggregation",
        "detail_agg_group": "Agg Group",
        "detail_agg_desc": "Description",
        "detail_agg_mode": "Mode",
        "detail_agg_members": "Member Ports",

        "detail_log_stats": "Total",
        "detail_log_critical": "Critical",
        "detail_log_error": "Errors",
        "detail_log_warning": "Warnings",
        "detail_log_level_filter": "Level:",
        "detail_log_select_all": "All",
        "detail_log_copy": "📋 Copy",
        "detail_log_copied": "✅ Copied",
        "detail_log_empty": "Log buffer is empty or not found",
        "detail_log_legend": (
            "<b>Log Level Legend</b><br>"
            "🔴 <b>0</b> Emergency — System Unusable<br>"
            "🔴 <b>1</b> Alert — Immediate Action Needed<br>"
            "🔴 <b>2</b> Critical — Critical Condition<br>"
            "🟠 <b>3</b> Error — Error Message<br>"
            "🟡 <b>4</b> Warning — Warning Message<br>"
            "⚪ <b>5</b> Notification — Normal Notification<br>"
            "⚪ <b>6</b> Informational — Info Message<br>"
            "⚫ <b>7</b> Debug — Debug Message"
        ),

        "detail_config_source": "Source",
        "detail_config_exported": "📁 Exported",
        "detail_config_empty": "Config file is empty",
        "detail_config_not_found": "No config content found",
        "detail_config_copy": "📋 Copy",
        "detail_config_copied": "✅ Copied",

        "detail_issues_found": "Found {} issue(s):",
        "detail_no_issues": "✅ No issues found",
        "detail_issues_suggestions": "Suggestions:",
        "detail_issues_column_type": "Type",
        "detail_issues_column_severity": "Severity",
        "detail_issues_column_detail": "Detail",

        "detail_router_protocols": "Routing Protocols",
        "detail_router_protocols_running": "Running Protocols",
        "detail_router_ospf": "OSPF",
        "detail_router_bgp": "BGP",
        "detail_router_ospf_neighbors": "OSPF Neighbors",
        "detail_router_bgp_peers": "BGP Peers",
        "detail_router_routes": "Route Entries",

        # ── Issue/Suggestion Translation ──
        "issue_cpu_usage": "CPU usage",
        "issue_mem_usage": "Memory usage",
        "issue_fan_abnormal": "Fan status abnormal",
        "issue_mad_abnormal": "MAD status abnormal",
        "issue_mad_disabled": "MAD not enabled, split-brain risk exists",
        "issue_log_count_prefix": "Log contains",
        "issue_log_severity_suffix": "level 0-3 alert log entries",
        "issue_log_error_suffix": "error entries",
        "issue_log_has_critical": " (including critical alerts)",
        "issue_over_90": "exceeds 90%",
        "issue_over_70": "exceeds 70%",
        "issue_agg_prefix": "Aggregate",
        "issue_agg_unselected": "has unselected ports",
        "issue_session_high": "Sessions {}/{}({}%), exceeds 80%",
        "issue_nat_inactive": "NAT inactive rules {}/{}({}%), suggest cleanup",
        "issue_attack_detected": "Attack detected in defense statistics, login to device for details",
        "issue_ospf_not_full": "{} OSPF neighbor(s) not in Full state",
        "issue_bgp_not_established": "{} BGP peer(s) not in Established state",
        "sug_check_agg_full": "Check aggregate {} link quality or LACP negotiation",
        "sug_check_abnormal_process": "Check for abnormal processes or broadcast storms",
        "sug_monitor_cpu": "Monitor CPU trend, troubleshoot high load causes",
        "sug_check_mem_leak": "Check for memory leaks, consider restarting device",
        "sug_check_mem_trend": "Check memory usage trend, consider upgrading memory or optimizing config",
        "sug_check_fan": "Check fan hardware immediately to prevent overheating",
        "sug_fix_mad_conflict": "Check stack MAD configuration and resolve conflicts",
        "sug_enable_mad": "It is recommended to enable MAD detection",
        "sug_check_log_critical": "Check the root cause of level 0-3 logs, prioritize Emergency/Alert events",
        "sug_check_agg_prefix": "Check aggregate",

        # ── CollectPage Dialog Messages ──
        "msg_import_title": "Select Excel File",
        "msg_import_filter": "Excel Files (*.xlsx *.xls);;All Files (*)",
        "msg_import_log": "Reading:",
        "msg_import_done": "Import completed: {} device(s)",
        "msg_import_fail": "Import Failed",
        "msg_delete_confirm_title": "Confirm Delete",
        "msg_delete_confirm": "Are you sure you want to delete the selected {} device(s)?",
        "msg_delete_single": "Are you sure you want to delete",
        "msg_delete_done": "Deleted {} device(s)",
        "msg_delete_no_selection": "Please select devices to delete first",
        "msg_detect_no_selection": "Please select devices to detect first",
        "msg_detect_start": "Starting detection on {} device(s)...",
        "msg_detect_done": "Device detection completed",
        "msg_collect_no_selection": "Please select devices to collect first",
        "msg_collect_start": "Starting diagnostic collection on {} device(s)...",
        "msg_collect_done": "Diagnostic collection completed",
        "msg_collect_stuck": "{} device(s) did not return results, marked as Failed",
        "msg_export_no_selection": "Please select devices to export first",
        "msg_export_dir": "Select Export Directory",
        "msg_export_done": "Export completed",
        "msg_export_fail": "Export Failed",
        "msg_clear_all_confirm": "Are you sure you want to clear all devices?",
        "msg_clear_all_title": "Confirm Clear",

        # ── AnalysisPage Dialog Messages ──
        "msg_upload_title": "Select Diagnostic Files",
        "msg_upload_filter": "Diagnostic Files (*_diag.txt *.txt);;All Files (*)",
        "msg_upload_exists": "File Exists",
        "msg_upload_exists_detail": "File already exists:\n{}\n\nOverwrite?",
        "msg_upload_fail": "Upload Failed",
        "msg_delete_no_selection_file": "Please select files to delete first",
        "msg_delete_analyzing": "{} file(s) are being analyzed, please wait",
        "msg_delete_confirm_file": "Are you sure you want to delete {} file(s) and their records?\n(Files will be permanently deleted)",
        "msg_delete_single_confirm": "Delete this file and its records?",
        "msg_delete_single_analyzing": "This file is being analyzed, please wait",
        "msg_delete_cannot": "Cannot Delete",
        "msg_export_no_selection_file": "Please select files to export first",
        "msg_export_no_analyzed": "No analyzed files in your selection",
        "msg_export_select_dir": "Select Export Directory",
        "msg_export_report_done": "Exported {} report(s) to {}",

                # ── ResultDialog ──
        "result_title": "诊断结果",
        "result_dialog_title": "设备诊断结果",
        "result_tab_summary": "分析摘要",
        "result_tab_diag": "诊断信息",
        "result_tab_analysis": "分析结果",
        "result_issues_label": "检测到的问题:",
        "result_suggestions_label": "整改建议:",
        "result_load_fail": "加载失败",
        "result_no_analysis": "暂无分析结果",
        "result_hint": "提示",
        "result_not_analyzed": "尚未进行分析",
        "result_file_label": "文件",
        "result_size_label": "大小",
        "result_lines_label": "行",
        "result_no_diag_file": "未找到诊断文件",

                # ── ResultDialog ──
        "result_title": "Diagnostic Result",
        "result_dialog_title": "Device Diagnostic Result",
        "result_tab_summary": "Summary",
        "result_tab_diag": "Diagnostic Info",
        "result_tab_analysis": "Analysis",
        "result_issues_label": "Issues Found:",
        "result_suggestions_label": "Suggestions:",
        "result_load_fail": "Load failed",
        "result_no_analysis": "No analysis result",
        "result_hint": "Hint",
        "result_not_analyzed": "Not analyzed yet",
        "result_file_label": "File",
        "result_size_label": "Size",
        "result_lines_label": "lines",
        "result_no_diag_file": "Diagnostic file not found",

        # ── Analysis Detail Report ──
        "report_title": "Diagnostic Analysis Report",
        "report_device_ip": "Device IP",
        "report_device_name": "Device Name",
        "report_analyzed_at": "Analyzed At",
        "report_diag_file": "Diagnostic File",
        "report_basic_info": "Basic Info",

        # ── CollectPage Log Messages ──
        "log_threadpool": "Thread pool: max {} concurrent threads",
        "log_import_reading": "Reading: {}",
        "log_import_fail": "Import failed: {}",
        "log_import_done": "Import completed: {} device(s)",
        "log_device_added": "Device added: {}",
        "log_delete_no_sel": "Please select devices to delete first",
        "log_deleted": "Deleted {} device(s)",
        "log_device_deleted": "Deleted: {}",
        "log_detect_no_sel": "Please select devices to detect first",
        "log_detect_start": "Starting detection on {} device(s)...",
        "log_detect_done": "Device detection completed",
        "log_collect_no_sel": "Please select devices to collect first",
        "log_collect_start": "Starting diagnostic collection on {} device(s)...",
        "log_collect_single": "Starting collection: {}",
        "log_status_updated": "[{}] Status updated to「{}」",
        "log_device_not_found": "[{}] Device not found in list, status not updated",
        "log_collect_done": "Diagnostic collection completed",
        "log_export_no_sel": "Please select devices to export first",
        "log_export_done": "Export completed: {}",
        "log_export_fail": "Export failed: {}",
        "log_cleared": "Cleared all devices",
        "log_deselected": "Deselected all",
        "log_selected_all": "Selected all {} device(s)",
        "log_config_save_fail": "Failed to save config: {}",
        "log_config_load_fail": "Failed to load config: {}",

        # ── StartupPage ──
        "startup_title": "Startup Config",
        "startup_hint": "This feature is under development...",
        "startup_features": "Planned features:\n"
                            "• Serial port initial config\n"
                            "• IRF stacking config\n"
                            "• MAD BFD config\n"
                            "• SSH basic config\n"
                            "• Config script generation & push",

        # ── CommandPage ──
        "tab_command": "Command Generator",
        "cmd_vendor": "Vendor:",
        "cmd_model": "Model:",
        "cmd_generate": "📋 Generate Config",
        "cmd_copy": "📋 Copy Config",
        "cmd_clear": "🗑 Clear Output",
        "cmd_output_placeholder": "Generated commands will appear here...",
        "cmd_status_ready": "Ready",
        "cmd_status_generated": "Generated {} commands",
        "cmd_status_copied": "✅ Copied to clipboard",
        "cmd_status_no_feature": "Please select at least one feature",
        "cmd_status_param_error": "Parameter validation failed",
        "cmd_status_generating": "Generating commands...",
        "cmd_feat_irf_stacking_primary": "IRF Stacking - Primary",
        "cmd_feat_irf_stacking_secondary": "IRF Stacking - Secondary",
        "cmd_feat_ssh": "SSH Configuration",
        "cmd_feat_mad_single": "MAD - Single Link (VLAN+Port)",
        "cmd_feat_mad_dual_switch": "MAD - Dual Link Switch (VLAN+AGG)",
        "cmd_feat_mad_dual_router": "MAD - Dual Link Router/FW (L3 AGG)",
        "cmd_feat_ntp": "NTP Configuration",
        "cmd_feat_auto_archive": "Auto Archive",

        # ── Update ──
        "update_check": "Check Update",
        "update_current": "Up to Date",
        "update_available": "Update",
        "update_downloading": "Downloading",
        "update_confirm_title": "Confirm Update",
        "update_confirm_msg": "New version v{} available. Update now?\nThe program will restart to apply the update.",
        "update_busy_title": "Tasks Running",
        "update_busy_msg": "Tasks are in progress (detect/collect/analyze).\nPlease wait for them to finish before updating.",
        "update_error_title": "Update Failed",
        "update_error_network": "Network connection failed. Please check your network.",
        "update_error_verify": "File integrity check failed. The download may be corrupted.",
        "update_log_start": "=== Update Started ===",
        "update_log_success": "Update successful",
        "update_log_failure": "Update failed",
    },
}

# ═════════════════════════════════════════════════════
#  语言管理器（保存配置 + 重启加载）
# ═════════════════════════════════════════════════════

_current_language: str = "zh"
_LANG_CONFIG_FILE = "lang_config.json"


def tr(key: str, *args, **kwargs) -> str:
    """获取当前语言的翻译文本

    支持格式化:
        tr("msg_import_done", count)  → "导入完成: 5 台设备"
    """
    text = T.get(_current_language, T["zh"]).get(key, key)
    if args or kwargs:
        try:
            text = text.format(*args, **kwargs)
        except (IndexError, KeyError):
            pass
    return text


def get_language() -> str:
    """获取当前语言代码"""
    return _current_language


def is_chinese() -> bool:
    """当前是否为中文"""
    return _current_language == "zh"


def save_language_config(lang: str, config_dir) -> None:
    """保存语言设置到 config/lang_config.json

    Args:
        lang: "zh" 或 "en"
        config_dir: Path 对象，config/ 目录路径
    """
    import json
    if lang not in ("zh", "en"):
        return
    try:
        cfg_file = config_dir / _LANG_CONFIG_FILE
        cfg_file.write_text(
            json.dumps({"language": lang}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as e:
        print(f"保存语言配置失败: {e}")


def load_language_config(config_dir) -> str:
    """从 config/lang_config.json 读取语言设置

    Returns:
        "zh" 或 "en"
    """
    import json
    try:
        cfg_file = config_dir / _LANG_CONFIG_FILE
        if cfg_file.exists():
            data = json.loads(cfg_file.read_text(encoding="utf-8"))
            lang = data.get("language", "zh")
            if lang in ("zh", "en"):
                return lang
    except Exception:
        pass
    return "zh"


def init_language(config_dir=None) -> str:
    """初始化语言设置（从配置文件读取）

    Args:
        config_dir: Path 对象，config/ 目录路径

    Returns:
        当前语言代码 "zh" / "en"
    """
    global _current_language
    if config_dir is not None:
        _current_language = load_language_config(config_dir)
    return _current_language


def translate_issue_detail(detail: str) -> str:
    """Translate analyzer-generated Chinese issue detail to current language"""
    # CPU usage: "CPU 使用率 85%（超过 90%）" or "...（超过 70%）"
    detail = re.sub(
        r"CPU 使用率 (\d+)%（超过 (\d+)%）",
        lambda m: f"{tr('issue_cpu_usage')} {m.group(1)}% ({tr('issue_over_90')})"
            if m.group(2) == "90"
            else f"{tr('issue_cpu_usage')} {m.group(1)}% ({tr('issue_over_70')})",
        detail
    )
    # Memory usage: "内存使用率 75%（超过 70%）" or "...（超过 90%）"
    detail = re.sub(
        r"内存使用率 (\d+)%（超过 (\d+)%）",
        lambda m: f"{tr('issue_mem_usage')} {m.group(1)}% ({tr('issue_over_90')})"
            if m.group(2) == "90"
            else f"{tr('issue_mem_usage')} {m.group(1)}% ({tr('issue_over_70')})",
        detail
    )
    # Fan status
    if "风扇状态异常" in detail:
        detail = detail.replace("风扇状态异常", tr("issue_fan_abnormal"))
    # MAD status: "MAD 状态异常: xxx"
    detail = re.sub(
        r"MAD 状态异常:\s*(\S+)",
        lambda m: f"{tr('issue_mad_abnormal')}: {m.group(1)}",
        detail
    )
    # MAD disabled
    if "MAD 未启用，存在堆叠分裂风险" in detail:
        detail = detail.replace("MAD 未启用，存在堆叠分裂风险", tr("issue_mad_disabled"))
    # Log: "日志中存在 X 条 0-3 级告警日志（含严重告警）"
    detail = re.sub(
        r"日志中存在 (\d+) 条 0-3 级告警日志（含严重告警）",
        lambda m: f"{tr('issue_log_count_prefix')} {m.group(1)} {tr('issue_log_severity_suffix')}{tr('issue_log_has_critical')}",
        detail
    )
    # Log: "日志中存在 X 条 0-3 级告警日志"
    detail = re.sub(
        r"日志中存在 (\d+) 条 0-3 级告警日志",
        lambda m: f"{tr('issue_log_count_prefix')} {m.group(1)} {tr('issue_log_severity_suffix')}",
        detail
    )
    # Log error: "日志中存在 X 条错误"
    detail = re.sub(
        r"日志中存在 (\d+) 条错误",
        lambda m: f"{tr('issue_log_count_prefix')} {m.group(1)} {tr('issue_log_error_suffix')}",
        detail
    )
    # Aggregate: "聚合组 xxx 存在未选中端口: port list"
    detail = re.sub(
        r"聚合组 (\S+) 存在未选中端口:\s*(.+)",
        lambda m: f"{tr('issue_agg_prefix')} {m.group(1)} {tr('issue_agg_unselected')}: {m.group(2)}",
        detail
    )
    # Session: "会话数 X/Y (Z%)，超过 80%"
    detail = re.sub(
        r"会话数 (\d+)/(\d+) \(([\d.]+)%\)，超过 80%",
        lambda m: tr("issue_session_high", m.group(1), m.group(2), m.group(3)),
        detail
    )
    # NAT: "NAT 无效规则 X/Y (Z%)，建议清理"
    detail = re.sub(
        r"NAT 无效规则 (\d+)/(\d+) \(([\d.]+)%\)，建议清理",
        lambda m: tr("issue_nat_inactive", m.group(1), m.group(2), m.group(3)),
        detail
    )
    # Attack detected
    if "检测到攻击防御统计中存在攻击记录，请登录设备查看详情" in detail:
        detail = detail.replace(
            "检测到攻击防御统计中存在攻击记录，请登录设备查看详情",
            tr("issue_attack_detected")
        )
    # OSPF
    detail = re.sub(
        r"有 (\d+) 个 OSPF 邻居未达到 Full 状态",
        lambda m: tr("issue_ospf_not_full", m.group(1)),
        detail
    )
    # BGP
    detail = re.sub(
        r"有 (\d+) 个 BGP 对等体未达到 Established 状态",
        lambda m: tr("issue_bgp_not_established", m.group(1)),
        detail
    )
    # Replace any remaining Chinese parentheses with English ones
    detail = detail.replace("（", " (").replace("）", ")")
    detail = detail.replace("：", ":")
    return detail


def translate_suggestion(text: str) -> str:
    """将分析器生成的中文建议翻译为当前语言"""
    # Static suggestions (exact match) — tr() evaluated at runtime
    if text == "检查是否存在异常进程或广播风暴":
        return tr("sug_check_abnormal_process")
    if text == "监控 CPU 趋势，排查高负载原因":
        return tr("sug_monitor_cpu")
    if text == "检查是否存在内存泄漏，建议重启设备":
        return tr("sug_check_mem_leak")
    if text == "检查内存使用趋势，考虑升级内存或优化配置":
        return tr("sug_check_mem_trend")
    if text == "立即检查风扇硬件，防止过热":
        return tr("sug_check_fan")
    if text == "检查堆叠 MAD 配置，修复冲突":
        return tr("sug_fix_mad_conflict")
    if text == "建议启用 MAD 检测功能":
        return tr("sug_enable_mad")
    if text == "检查 0-3 级日志对应的故障原因，优先处理 Emergency/Alert 级别事件":
        return tr("sug_check_log_critical")
    # Dynamic: aggregate group suggestion with interface name
    m = re.search(r"检查聚合组 (.+?) 的成员链路质量或 LACP 协商状态", text)
    if m:
        return tr("sug_check_agg_full", m.group(1))
    # Fallback: try prefix match for other dynamic suggestions
    if text.startswith("检查聚合组"):
        return tr("sug_check_agg_prefix") + text[len("检查聚合组"):]
    return text
