"""
Excel 设备列表导入
- 读取 .xlsx / .xls 文件
- 自动匹配列名（host, port, username, password）
- 校验数据完整性
"""
from pathlib import Path
from typing import List, Optional

try:
    import openpyxl
except ImportError:
    openpyxl = None


class ExcelLoadError(Exception):
    """Excel 导入异常"""
    pass


class ExcelLoader:
    """设备列表 Excel 导入器"""

    REQUIRED_COLUMNS = ["host", "port", "username", "password"]

    def load(self, file_path: str) -> List[dict]:
        """从 Excel 文件导入设备列表

        Args:
            file_path: Excel 文件路径

        Returns:
            设备字典列表，每项包含 host/port/username/password

        Raises:
            ExcelLoadError: 文件读取或格式错误
        """
        if openpyxl is None:
            raise ExcelLoadError("缺少 openpyxl 依赖，请执行: pip install openpyxl")

        path = Path(file_path)
        if not path.exists():
            raise ExcelLoadError(f"文件不存在: {file_path}")

        try:
            wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        except Exception as e:
            raise ExcelLoadError(f"无法打开 Excel 文件: {e}")

        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        wb.close()

        if not rows:
            raise ExcelLoadError("Excel 文件为空")

        # ── 解析表头 ──
        header = [str(c).strip().lower() if c is not None else "" for c in rows[0]]

        col_map = {}
        for col_name in self.REQUIRED_COLUMNS:
            try:
                col_map[col_name] = header.index(col_name)
            except ValueError:
                raise ExcelLoadError(
                    f'缺少必需列: "{col_name}"\n'
                    f'Excel 表头需要包含: {", ".join(self.REQUIRED_COLUMNS)}\n'
                    f'实际表头: {", ".join(header)}'
                )

        # ── 读取数据 ──
        devices = []
        errors = []
        for idx, row in enumerate(rows[1:], start=2):
            if not row or not row[col_map["host"]]:
                continue  # 跳过空行

            host = str(row[col_map["host"]]).strip()
            if not host:
                continue

            try:
                port = int(row[col_map["port"]]) if row[col_map["port"]] is not None else 22
            except (ValueError, TypeError):
                port = 22

            username = str(row[col_map["username"]]).strip() if row[col_map["username"]] else "admin"
            password = str(row[col_map["password"]]).strip() if row[col_map["password"]] else ""

            device = {
                "host": host,
                "port": port,
                "username": username,
                "password": password,
            }
            devices.append(device)

        if not devices:
            raise ExcelLoadError("Excel 文件中没有有效的设备数据")

        return devices

    @staticmethod
    def get_supported_extensions() -> list:
        """获取支持的文件扩展名"""
        return [".xlsx", ".xls"]


class ManualDeviceInput:
    """手动添加设备的校验"""

    @staticmethod
    def validate(ip: str, port: int, username: str, password: str) -> Optional[str]:
        """验证手动输入的设备信息

        Returns:
            None 表示通过，str 表示错误信息
        """
        if not ip or not ip.strip():
            return "IP 地址不能为空"

        # 简单 IP 验证
        parts = ip.strip().split(".")
        if len(parts) != 4:
            return "IP 地址格式无效"
        for p in parts:
            try:
                v = int(p)
                if v < 0 or v > 255:
                    return "IP 地址各段范围应为 0-255"
            except ValueError:
                return "IP 地址格式无效"

        if not isinstance(port, int) or port < 1 or port > 65535:
            return "端口号范围应为 1-65535"

        if not username or not username.strip():
            return "用户名不能为空"

        return None  # 验证通过
