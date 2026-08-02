"""
命令生成工具页面

左右分栏布局：
- 左栏：厂商/型号选择 + 功能勾选与参数输入 + 操作按钮
- 右栏：命令输出预览
"""
from pathlib import Path

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout,
                                QComboBox, QLabel, QLineEdit, QSpinBox,
                                QCheckBox, QPushButton, QPlainTextEdit,
                                QScrollArea, QFrame, QSplitter,
                                QFormLayout, QGroupBox, QApplication)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QIntValidator, QRegularExpressionValidator
from PySide6.QtCore import QRegularExpression

from utils.i18n import tr, get_language
from core.command_engine import get_engine


# ── 按钮样式（遵循项目现有风格）──

_BTN_PRIMARY = """
    QPushButton {
        background-color: #0078D4; color: white;
        border: none; padding: 6px 20px;
        border-radius: 4px; font-size: 12px; font-weight: 600;
    }
    QPushButton:hover { background-color: #1A8CE8; }
    QPushButton:pressed { background-color: #005A9E; }
    QPushButton:disabled { background-color: #ccc; color: #888; }
"""

_BTN_SECONDARY = """
    QPushButton {
        background-color: #f0f0f0; color: #333;
        border: 1px solid #d0d0d0; padding: 6px 16px;
        border-radius: 4px; font-size: 12px;
    }
    QPushButton:hover { background-color: #e0e0e0; border: 1px solid #bbb; }
    QPushButton:pressed { background-color: #d0d0d0; }
    QPushButton:disabled { background-color: #f5f5f5; color: #bbb; }
"""

_GROUP_STYLE = """
    QGroupBox {
        font-weight: 600; font-size: 12px;
        border: 1px solid #e0e0e0; border-radius: 6px;
        margin-top: 8px; padding: 10px 6px 6px 6px;
    }
    QGroupBox::title {
        subcontrol-origin: margin; left: 10px; padding: 0 4px;
    }
"""


# ════════════════════════════════════════════════════════════
#  FeatureGroupWidget — 单个功能组件
# ════════════════════════════════════════════════════════════


def _estimate_label_width(text: str) -> int:
    """估算标签像素宽度（中文字符≈12px，英文≈6.5px，加2px余量，下限70px）"""
    import unicodedata
    w = sum(12 if unicodedata.east_asian_width(c) in 'WF' else 6.5 for c in text)
    return max(int(w) + 4, 70)


class FeatureGroupWidget(QGroupBox):
    """单个功能配置组：勾选框 + 动态参数行"""

    toggled = Signal(str, bool)  # feature_key, checked

    def __init__(self, feature_key: str, feature_meta: dict,
                 label_min_width: int = None, parent=None):
        super().__init__(parent)
        self._key = feature_key
        self._meta = feature_meta
        self._label_min_width = label_min_width
        self._param_widgets: dict[str, QWidget] = {}
        self._setup_ui()

    def _setup_ui(self):
        name = tr(f"cmd_feat_{self._key}") or self._meta.get(
            "name_zh" if get_language() == "zh" else "name_en", self._key)
        self.setTitle("")

        layout = QVBoxLayout(self)
        layout.setSpacing(2)
        layout.setContentsMargins(6, 2, 6, 2)

        # 勾选框
        self.checkbox = QCheckBox(f"  {name}")
        self.checkbox.toggled.connect(self._on_toggled)
        layout.addWidget(self.checkbox)

        # 参数区域
        self._params_widget = QWidget()
        self._params_layout = QVBoxLayout(self._params_widget)
        self._params_layout.setSpacing(3)
        self._params_layout.setContentsMargins(20, 2, 0, 2)

        params = self._meta.get("params", [])
        lang = get_language()

        # 标签宽度：优先用全局统一值（跨功能组对齐），否则组内自算
        if self._label_min_width is not None:
            max_lb_width = self._label_min_width
        else:
            max_lb_width = 70
            for pdef in params:
                label = pdef.get(f"label_{lang}", pdef.get("label_zh", pdef["key"]))
                max_lb_width = max(max_lb_width, _estimate_label_width(label))

        for pdef in params:
            key = pdef["key"]
            label = pdef.get(f"label_{lang}", pdef.get("label_zh", key))
            ptype = pdef.get("type", "string")
            default = pdef.get("default", "")

            row = QHBoxLayout()
            row.setSpacing(6)
            lb = QLabel(f"{label}:")
            lb.setStyleSheet(f"font-size: 11px; color: #555; min-width: {max_lb_width}px;")
            lb.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(lb)

            if ptype == "int":
                w = QLineEdit(str(default))
                w.setValidator(QIntValidator())
                w.setPlaceholderText(str(default))
                w.setFixedWidth(250)
            elif ptype == "ip":
                w = QLineEdit(str(default))
                ip_re = QRegularExpression(
                    r"^(\d{1,3}\.){3}\d{1,3}$")
                w.setValidator(QRegularExpressionValidator(ip_re))
                w.setPlaceholderText(
                    pdef.get(f"placeholder_{lang}",
                             pdef.get("placeholder_zh", "10.1.1.1")))
                w.setFixedWidth(250)
            elif ptype == "ip_with_mask":
                # IP 地址 + 掩码下拉框 同排显示
                ip_w = QLineEdit(str(default))
                ip_re = QRegularExpression(r"^(\d{1,3}\.){3}\d{1,3}$")
                ip_w.setValidator(QRegularExpressionValidator(ip_re))
                ip_w.setPlaceholderText("10.1.1.1")
                ip_w.setFixedWidth(250)
                ip_w.setStyleSheet("font-size: 11px; padding: 2px 4px;")
                row.addWidget(ip_w)

                mask_w = QComboBox()
                mask_options = pdef.get("mask_options", {})
                default_mask = str(pdef.get("default_mask", "24"))
                for opt_key, opt_label in mask_options.items():
                    mask_w.addItem(opt_label, opt_key)
                idx = mask_w.findData(default_mask)
                if idx >= 0:
                    mask_w.setCurrentIndex(idx)
                mask_w.setMaximumWidth(110)
                mask_w.setStyleSheet("font-size: 11px; padding: 1px 4px;")
                row.addWidget(mask_w)

                w = (ip_w, mask_w)  # 复合控件
            elif ptype == "enum":
                w = QComboBox()
                for opt_key, opt_label in pdef.get("options", {}).items():
                    w.addItem(
                        opt_label.get(lang, opt_label.get("zh", opt_key)),
                        opt_key)
                idx = w.findData(default)
                if idx >= 0:
                    w.setCurrentIndex(idx)
                w.setFixedWidth(250)
            elif ptype == "password":
                w = QLineEdit(str(default))
                w.setEchoMode(QLineEdit.Password)
                w.setFixedWidth(250)
                if pdef.get("placeholder_zh"):
                    w.setPlaceholderText(
                        pdef.get(f"placeholder_{lang}",
                                 pdef.get("placeholder_zh", "")))
            else:  # string
                w = QLineEdit(str(default))
                w.setFixedWidth(250)
                if pdef.get("placeholder_zh"):
                    w.setPlaceholderText(
                        pdef.get(f"placeholder_{lang}",
                                 pdef.get("placeholder_zh", "")))

            if ptype != "ip_with_mask":
                w.setStyleSheet("font-size: 11px; padding: 2px 4px;")
                row.addWidget(w)
            row.addStretch()
            self._params_layout.addLayout(row)
            self._param_widgets[key] = w

        self._params_widget.setVisible(False)
        layout.addWidget(self._params_widget)

    def _on_toggled(self, checked: bool):
        self._params_widget.setVisible(checked)
        self.toggled.emit(self._key, checked)

    # ── 公共方法 ──

    @property
    def feature_key(self) -> str:
        return self._key

    def is_selected(self) -> bool:
        return self.checkbox.isChecked()

    def get_params(self) -> dict:
        """收集当前填写的参数值"""
        result = {}
        for key, w in self._param_widgets.items():
            if isinstance(w, tuple) and len(w) == 2:
                # ip_with_mask: IP + 掩码组合
                ip_text = w[0].text().strip()
                mask_val = w[1].currentData()
                result[key] = f"{ip_text}/{mask_val}"
            elif isinstance(w, QComboBox):
                result[key] = w.currentData()
            elif isinstance(w, QLineEdit):
                result[key] = w.text().strip()
            elif isinstance(w, QSpinBox):
                result[key] = str(w.value())
            else:
                result[key] = ""
        return result

    def set_enabled(self, enabled: bool):
        self.checkbox.setEnabled(enabled)

    def highlight_errors(self, errors: list[str]) -> list[str]:
        """高亮有错误的参数，返回在当前组件内可显示的错误信息"""
        shown = []
        for key, w in self._param_widgets.items():
            for err in errors:
                if key in err:
                    if isinstance(w, tuple) and len(w) == 2:
                        # ip_with_mask: 高亮 IP 输入框
                        w[0].setStyleSheet(
                            "font-size: 11px; padding: 2px 4px;"
                            " border: 1px solid #CC0000;")
                    elif isinstance(w, QLineEdit):
                        w.setStyleSheet(
                            "font-size: 11px; padding: 2px 4px;"
                            " border: 1px solid #CC0000;")
                    shown.append(err)
                    break
        return shown

    def clear_highlights(self):
        for key, w in self._param_widgets.items():
            if isinstance(w, tuple) and len(w) == 2:
                w[0].setStyleSheet("font-size: 11px; padding: 2px 4px;")
            elif isinstance(w, QLineEdit):
                w.setStyleSheet("font-size: 11px; padding: 2px 4px;")


# ════════════════════════════════════════════════════════════
#  CommandPage — 主页面
# ════════════════════════════════════════════════════════════

class CommandPage(QWidget):
    """命令生成工具页面"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._engine = get_engine()
        self._feature_groups: dict[str, FeatureGroupWidget] = {}
        self._setup_ui()

    # ── UI 构建 ──

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(8, 8, 8, 8)

        # ── 顶栏：厂商 + 型号 ──
        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)

        top_bar.addWidget(QLabel(tr("cmd_vendor")))
        self.vendor_combo = QComboBox()
        self.vendor_combo.setMinimumWidth(120)
        self._populate_vendors()
        self.vendor_combo.currentIndexChanged.connect(self._on_vendor_changed)
        top_bar.addWidget(self.vendor_combo)

        top_bar.addWidget(QLabel(tr("cmd_model")))
        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(150)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        top_bar.addWidget(self.model_combo)

        top_bar.addStretch()

        self.status_label = QLabel(tr("cmd_status_ready"))
        self.status_label.setStyleSheet("color: #888; font-size: 11px;")
        top_bar.addWidget(self.status_label)

        layout.addLayout(top_bar)

        # ── 主体：QSplitter 左右分栏 ──
        splitter = QSplitter(Qt.Horizontal)

        # 左栏：功能选择
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setSpacing(4)
        left_layout.setContentsMargins(0, 0, 4, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { border: none; }")

        self.features_container = QWidget()
        self.features_layout = QVBoxLayout(self.features_container)
        self.features_layout.setSpacing(4)
        self.features_layout.setContentsMargins(0, 0, 0, 0)
        self.features_layout.addStretch()

        scroll.setWidget(self.features_container)
        left_layout.addWidget(scroll, 1)

        # 操作按钮（左栏底部，居中）
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(8)
        btn_bar.addStretch()

        self.btn_generate = QPushButton(f"  {tr('cmd_generate')}")
        self.btn_generate.setStyleSheet(_BTN_PRIMARY)
        self.btn_generate.clicked.connect(self._on_generate)
        btn_bar.addWidget(self.btn_generate)

        self.btn_copy = QPushButton(f"  {tr('cmd_copy')}")
        self.btn_copy.setStyleSheet(_BTN_SECONDARY)
        self.btn_copy.clicked.connect(self._on_copy)
        btn_bar.addWidget(self.btn_copy)

        self.btn_clear = QPushButton(f"  {tr('cmd_clear')}")
        self.btn_clear.setStyleSheet(_BTN_SECONDARY)
        self.btn_clear.clicked.connect(self._on_clear)
        btn_bar.addWidget(self.btn_clear)

        btn_bar.addStretch()
        left_layout.addLayout(btn_bar)

        splitter.addWidget(left_panel)

        # 右栏：命令输出
        self.output_text = QPlainTextEdit()
        self.output_text.setReadOnly(True)
        self.output_text.setFont(QFont("Consolas", 10))
        self.output_text.setStyleSheet(
            "QPlainTextEdit { border: 1px solid #e0e0e0;"
            " border-radius: 4px; background: #fafafa;"
            " color: #222; padding: 6px; }")
        self.output_text.setPlaceholderText(tr("cmd_output_placeholder"))
        splitter.addWidget(self.output_text)

        # 设置初始比例（左:右 = 4:6）
        splitter.setSizes([400, 600])
        splitter.setHandleWidth(4)
        layout.addWidget(splitter, 1)

        # ── 初始化加载 ──
        self._on_vendor_changed(0)

    # ── 数据填充 ──

    def _populate_vendors(self):
        self.vendor_combo.clear()
        for v in self._engine.list_vendors():
            label = v.get("name_zh" if get_language() == "zh" else "name_en",
                         v["key"])
            disabled = v["key"] not in ("h3c",)
            self.vendor_combo.addItem(label, v["key"])
            if disabled:
                idx = self.vendor_combo.count() - 1
                self.vendor_combo.model().item(idx).setEnabled(False)

    def _populate_models(self, vendor_key: str):
        self.model_combo.clear()
        models = self._engine.list_models(vendor_key)
        for m in models:
            label = m.get("name_zh" if get_language() == "zh" else "name_en",
                         m["key"])
            self.model_combo.addItem(label, m["key"])

    def _rebuild_features(self, vendor: str, model: str):
        """根据厂商和型号重新生成功能列表"""
        # 清除旧的功能组
        for group in self._feature_groups.values():
            group.setParent(None)
            group.deleteLater()
        self._feature_groups.clear()

        # 从布局中移除旧的 stretch（如果有）
        item = self.features_layout.takeAt(
            self.features_layout.count() - 1)
        if item:
            del item

        features = self._engine.get_features(vendor, model)

        # 全局标签宽度：扫描所有功能组参数，取最大宽度实现跨组对齐
        lang = get_language()
        global_lb_width = 70
        for feat in features:
            for pdef in feat.get("params", []):
                label = pdef.get(f"label_{lang}",
                                 pdef.get("label_zh", pdef.get("key", "")))
                global_lb_width = max(global_lb_width,
                                      _estimate_label_width(label))

        for feat in features:
            group = FeatureGroupWidget(feat["key"], feat,
                                       global_lb_width, self)
            group.toggled.connect(self._on_feature_toggled)
            self._feature_groups[feat["key"]] = group
            self.features_layout.addWidget(group)

        self.features_layout.addStretch()

    # ── 事件处理 ──

    def _on_vendor_changed(self, index: int):
        vendor_key = self.vendor_combo.currentData()
        if not vendor_key:
            return
        self._populate_models(vendor_key)
        self._on_model_changed(0)

    def _on_model_changed(self, index: int):
        vendor = self.vendor_combo.currentData()
        model = self.model_combo.currentData()
        if vendor and model:
            self._rebuild_features(vendor, model)
        self.status_label.setText(tr("cmd_status_ready"))

    def _on_feature_toggled(self, feature_key: str, checked: bool):
        """功能勾选状态变化时更新生成按钮状态"""
        any_selected = any(g.is_selected() for g in self._feature_groups.values())
        self.btn_generate.setEnabled(any_selected)

    def _on_generate(self):
        """生成命令"""
        vendor = self.vendor_combo.currentData()
        model = self.model_combo.currentData()
        if not vendor or not model:
            return

        # 收集选中的功能和参数
        selected = {}
        all_errors = []
        has_error = False

        for key, group in self._feature_groups.items():
            group.clear_highlights()
            if group.is_selected():
                params = group.get_params()
                errors = self._engine.validate_params(vendor, model, key, params)
                if errors:
                    group.highlight_errors(errors)
                    all_errors.extend(errors)
                    has_error = True
                selected[key] = params

        if has_error:
            self.status_label.setText(
                f"{tr('cmd_status_param_error')}: {'; '.join(all_errors[:3])}")
            return

        if not selected:
            self.status_label.setText(tr("cmd_status_no_feature"))
            return

        self.status_label.setText(tr("cmd_status_generating"))
        QApplication.processEvents()

        try:
            result = self._engine.generate(vendor, model, selected)
            self.output_text.setPlainText(result)

            line_count = len(result.split("\n")) if result else 0
            self.status_label.setText(
                tr("cmd_status_generated", line_count))
        except Exception as e:
            self.status_label.setText(f"生成失败: {e}")

    def _on_copy(self):
        """复制命令到剪贴板"""
        text = self.output_text.toPlainText()
        if not text:
            return
        cb = QApplication.clipboard()
        cb.setText(text)
        self.status_label.setText(tr("cmd_status_copied"))

    def _on_clear(self):
        """清空输出区"""
        self.output_text.clear()
        self.status_label.setText(tr("cmd_status_ready"))

    # ── 外部接口 ──

    def is_busy(self) -> bool:
        return False

    def retranslate_ui(self):
        """语言切换时更新界面文本"""
        self.btn_generate.setText(f"  {tr('cmd_generate')}")
        self.btn_copy.setText(f"  {tr('cmd_copy')}")
        self.btn_clear.setText(f"  {tr('cmd_clear')}")
        self.output_text.setPlaceholderText(tr("cmd_output_placeholder"))

        # 重新填充厂商列表
        current_vendor = self.vendor_combo.currentData()
        self._populate_vendors()
        if current_vendor:
            idx = self.vendor_combo.findData(current_vendor)
            if idx >= 0:
                self.vendor_combo.setCurrentIndex(idx)

        # 重新构建功能组以更新标签
        vendor = self.vendor_combo.currentData()
        model = self.model_combo.currentData()
        if vendor and model:
            self._rebuild_features(vendor, model)
