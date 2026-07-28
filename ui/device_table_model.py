"""
设备表格数据模型
- QAbstractTableModel 自定义模型
- 列可见性控制
- 复选框支持
- 数据排序
"""
import json
from pathlib import Path
from typing import List, Optional
from PySide6.QtCore import (Qt, QAbstractTableModel, QModelIndex,
                             QSortFilterProxyModel)
from utils.i18n import tr


# ── 所有字段定义 ──
# (field_key, display_name, default_visible, width)
ALL_COLUMNS = [
    ("checked",   "",       True,  40),
    ("ip",       "IP地址",   True,  150),
    ("hostname", "设备名称", True,  130),
    ("type",     "设备类型", True,  80),
    ("model",    "设备型号", True,  160),
    ("version",  "系统版本", True,  130),
    ("cpu",      "CPU",     True,   70),
    ("memory",   "MEM",     True,   70),
    ("serial",   "SN",      True,  170),
    ("port",     "端口",    False,  60),
    ("username", "用户名",  False, 100),
    ("status",   "设备状态", True,  100),
    ("collect_status", "采集状态", True,  110),
    ("action",   "操作",     True,  120),
]

# 字段到显示名称的映射
FIELD_DISPLAY = {f[0]: f[1] for f in ALL_COLUMNS}
FIELD_DEFAULT_VISIBLE = {f[0]: f[2] for f in ALL_COLUMNS}
FIELD_WIDTH = {f[0]: f[3] for f in ALL_COLUMNS}
FIELD_KEYS = [f[0] for f in ALL_COLUMNS]

# 设备类型显示映射
DEVICE_TYPE_DISPLAY = {
    "security": "安全设备",
    "switch_router": "路由交换",
    "": "未知",
}

# i18n 设备类型显示
def _device_type_text(raw_type: str) -> str:
    """返回翻译后的设备类型文本"""
    mapping = {
        "security": "device_type_security",
        "switch_router": "device_type_switch_router",
        "": "device_type_unknown",
    }
    key = mapping.get(str(raw_type))
    return tr(key) if key else (str(raw_type) if raw_type else tr("device_type_unknown"))


def _status_text(raw_status: str) -> str:
    """返回翻译后的设备状态文本（内部保持中文值供颜色映射）"""
    mapping = {
        "在线": "status_online",
        "离线": "status_offline",
        "认证失败": "status_auth_fail",
        "连接超时": "status_timeout",
        "SSH不可达": "status_ssh_unreachable",
        "命令执行失败": "status_cmd_fail",
        "未检测": "status_undetected",
        "检测中": "status_detecting",
    }
    key = mapping.get(str(raw_status))
    return tr(key) if key else str(raw_status)


def _collect_status_text(raw_status: str) -> str:
    """返回翻译后的采集状态文本"""
    mapping = {
        "未采集": "collect_status_pending",
        "排队中": "collect_status_queued",
        "采集中": "collect_status_collecting",
        "已完成": "collect_status_done",
        "失败": "collect_status_failed",
    }
    key = mapping.get(str(raw_status))
    return tr(key) if key else str(raw_status)


# ── 自定义角色 ──
class DeviceRoles:
    """自定义数据角色"""
    IP = Qt.UserRole + 1
    FIELD_DATA = Qt.UserRole + 2  # 存储原始字段数据
    DEVICE_INDEX = Qt.UserRole + 3  # 设备在列表中的索引


class DeviceTableModel(QAbstractTableModel):
    """设备列表表格模型"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._devices: List[dict] = []
        self._checked_rows: set = set()
        # 当前可见字段（保持顺序与 ALL_COLUMNS 一致）
        self._visible_fields: List[str] = [
            f[0] for f in ALL_COLUMNS if f[2]
        ]

    # ── 列可见性管理 ──

    def set_visible_fields(self, fields: List[str]):
        """设置可见字段列表（checked / ip / action 始终显示）"""
        self.beginResetModel()
        # 保持 ALL_COLUMNS 中定义的顺序
        ordered = [f for f in FIELD_KEYS if f in fields]
        # 强制包含始终显示的列
        for must_have in ("checked", "ip", "action"):
            if must_have not in ordered:
                ordered.insert(0, must_have) if must_have == "checked" else ordered.append(must_have)
        self._visible_fields = ordered
        self.endResetModel()

    def get_visible_fields(self) -> List[str]:
        return self._visible_fields.copy()

    def get_all_fields(self) -> List[str]:
        return FIELD_KEYS.copy()

    def get_field_display_name(self, field: str) -> str:
        return FIELD_DISPLAY.get(field, field)

    def is_field_visible(self, field: str) -> bool:
        return field in self._visible_fields

    # ── 设备数据管理 ──

    def set_devices(self, devices: List[dict]):
        """设置设备列表"""
        self.beginResetModel()
        self._devices = devices
        self._checked_rows = set()
        self.endResetModel()

    def get_devices(self) -> List[dict]:
        return self._devices

    def add_device(self, device: dict) -> int:
        """添加单个设备，返回行号"""
        row = len(self._devices)
        self.beginInsertRows(QModelIndex(), row, row)
        self._devices.append(device)
        self.endInsertRows()
        return row

    def remove_device(self, row: int):
        """删除指定行"""
        if 0 <= row < len(self._devices):
            self.beginRemoveRows(QModelIndex(), row, row)
            self._devices.pop(row)
            # 调整 checked 集合
            self._checked_rows = {
                r if r < row else r - 1
                for r in self._checked_rows if r != row
            }
            self.endRemoveRows()

    def remove_selected(self, rows: List[int]):
        """删除指定行（倒序删除避免索引偏移）"""
        for row in sorted(set(rows), reverse=True):
            self.remove_device(row)

    def remove_all(self):
        """清空所有设备"""
        self.beginResetModel()
        self._devices = []
        self._checked_rows = set()
        self.endResetModel()

    def get_device(self, row: int) -> Optional[dict]:
        """获取指定行的设备数据"""
        if 0 <= row < len(self._devices):
            return self._devices[row]
        return None

    def get_checked_devices(self) -> List[dict]:
        """获取勾选的设备列表"""
        return [self._devices[r] for r in sorted(self._checked_rows)
                if 0 <= r < len(self._devices)]

    def get_checked_rows(self) -> List[int]:
        return sorted(self._checked_rows)

    def update_device_field(self, row: int, field: str, value):
        """更新设备某个字段"""
        if 0 <= row < len(self._devices) and field in self._devices[row]:
            self._devices[row][field] = value
            col = self._field_to_visible_column(field)
            if col is not None:
                idx = self.index(row, col)
                self.dataChanged.emit(idx, idx, [Qt.DisplayRole])

    def update_device_info(self, row: int, info: dict):
        """批量更新设备信息字段"""
        if 0 <= row < len(self._devices):
            self._devices[row].update(info)
            top_left = self.index(row, 0)
            bottom_right = self.index(row, self.columnCount() - 1)
            self.dataChanged.emit(top_left, bottom_right,
                                  [Qt.DisplayRole, Qt.ForegroundRole])

    # ── 内部映射 ──

    def _field_to_visible_column(self, field: str) -> Optional[int]:
        """字段名 → 可见列索引（不在visible中返回None）"""
        if field in self._visible_fields:
            return self._visible_fields.index(field)
        return None

    def _visible_column_to_field(self, col: int) -> Optional[str]:
        """可见列索引 → 字段名"""
        if 0 <= col < len(self._visible_fields):
            return self._visible_fields[col]
        return None

    # ── QAbstractTableModel 接口 ──

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._devices)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(self._visible_fields)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None

        row, col = index.row(), index.column()
        if row >= len(self._devices):
            return None

        field = self._visible_column_to_field(col)
        if field is None:
            return None

        device = self._devices[row]
        value = device.get(field, "")

        if role == Qt.DisplayRole:
            if field == "checked":
                return ""
            if field == "action":
                return ""  # 用 setIndexWidget 渲染按钮
            if field == "type":
                return _device_type_text(str(value))
            if field == "status":
                return _status_text(str(value))
            if field == "collect_status":
                return _collect_status_text(str(value))
            return str(value) if value else tr("detail_na")

        if role == Qt.CheckStateRole:
            return None  # 用 setIndexWidget 的 QCheckBox，不由委托绘制

        if role == Qt.ForegroundRole:
            if field == "status":
                from PySide6.QtGui import QColor
                color_map = {
                    "在线": QColor("#00AA00"),
                    "离线": QColor("#CC0000"),
                    "认证失败": QColor("#FF6600"),
                    "连接超时": QColor("#FF6600"),
                    "SSH不可达": QColor("#CC0000"),
                    "命令执行失败": QColor("#FF6600"),
                    "未检测": QColor("#888888"),
                }
                return color_map.get(str(value))
            if field == "collect_status":
                from PySide6.QtGui import QColor
                color_map = {
                    "未采集": QColor("#888888"),
                    "排队中": QColor("#0078D4"),
                    "采集中": QColor("#0078D4"),
                    "已完成": QColor("#00AA00"),
                    "失败": QColor("#CC0000"),
                }
                for key, color in color_map.items():
                    if str(value).startswith(key):
                        return color
                return None
            return None

        if role == Qt.TextAlignmentRole:
            if field in ("cpu", "memory", "port", "status"):
                return Qt.AlignCenter
            return Qt.AlignLeft | Qt.AlignVCenter

        if role == Qt.ToolTipRole:
            if field == "status":
                return f"{tr('col_status')}: {value}"
            return f"{tr(f'col_{field}')}: {value}"

        if role == DeviceRoles.IP:
            return device.get("ip", "")

        if role == DeviceRoles.FIELD_DATA:
            return value

        if role == DeviceRoles.DEVICE_INDEX:
            return row

        return None

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid():
            return False

        row, col = index.row(), index.column()
        field = self._visible_column_to_field(col)

        if role == Qt.CheckStateRole and field == "checked":
            if value == Qt.Checked:
                self._checked_rows.add(row)
            else:
                self._checked_rows.discard(row)
            self.dataChanged.emit(index, index, [Qt.CheckStateRole])
            return True

        return False

    def flags(self, index):
        if not index.isValid():
            return Qt.NoItemFlags

        field = self._visible_column_to_field(index.column())
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable

        if field == "checked":
            pass  # 用 setIndexWidget 的 QCheckBox，不依赖委托绘制

        return flags

    def set_all_checked(self, checked: bool):
        """全选 / 全不选"""
        if checked:
            self._checked_rows = set(range(len(self._devices)))
        else:
            self._checked_rows = set()
        if self._devices:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._devices) - 1, 0)
            self.dataChanged.emit(top_left, bottom_right,
                                  [Qt.CheckStateRole])

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            field = self._visible_column_to_field(section)
            if field:
                return tr(f"col_{field}")
        return None

    def sort(self, column, order=Qt.AscendingOrder):
        """排序（复选框列不可排序）"""
        field = self._visible_column_to_field(column)
        if field is None or field == "checked":
            return

        self.beginResetModel()
        reverse = order == Qt.DescendingOrder
        self._devices.sort(
            key=lambda d: str(d.get(field, "")).lower(),
            reverse=reverse)
        self.endResetModel()


class DeviceSortProxy(QSortFilterProxyModel):
    """设备排序代理模型"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.setSortCaseSensitivity(Qt.CaseInsensitive)
        self._search_text = ""

    def set_search_text(self, text: str):
        self._search_text = text
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        if not self._search_text:
            return True
        model = self.sourceModel()
        if not isinstance(model, DeviceTableModel):
            return True

        device = model.get_device(row)
        if not device:
            return True

        text = self._search_text.lower()
        return (text in device.get("ip", "").lower() or
                text in device.get("hostname", "").lower() or
                text in device.get("type", "").lower() or
                text in _device_type_text(device.get("type", "")).lower() or
                text in device.get("model", "").lower())
