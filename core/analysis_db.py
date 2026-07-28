"""
诊断分析 SQLite 数据库层

持久化存储：
- 诊断文件记录（路径、来源、设备标识）
- 分析结果（状态、摘要、完整 JSON）
"""
import json
import sqlite3
from pathlib import Path
from typing import Optional, List
from datetime import datetime


DB_PATH = Path(__file__).resolve().parent.parent / "data" / "analysis.db"


def _get_conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    """初始化数据库表结构"""
    with _get_conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS file_records (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path   TEXT UNIQUE NOT NULL,
                device_ip   TEXT DEFAULT '',
                hostname    TEXT DEFAULT '',
                device_type TEXT DEFAULT '',
                source      TEXT DEFAULT 'auto',
                file_size   INTEGER DEFAULT 0,
                file_mtime  TEXT DEFAULT '',
                created_at  TEXT DEFAULT (datetime('now', 'localtime')),
                analyzed_at TEXT,
                status      TEXT DEFAULT 'pending',
                summary     TEXT DEFAULT '',
                result_json TEXT DEFAULT ''
            )
        """)
        # 兼容已有数据库：增加 device_type 列
        try:
            conn.execute("ALTER TABLE file_records ADD COLUMN device_type TEXT DEFAULT ''")
        except sqlite3.OperationalError:
            pass  # 列已存在


def upsert_file_record(file_path: str, device_ip: str = "",
                       hostname: str = "", source: str = "auto",
                       file_size: int = 0, file_mtime: str = "") -> int:
    """插入或更新文件记录（file_path 唯一）"""
    with _get_conn() as conn:
        cur = conn.execute("""
            INSERT INTO file_records
                (file_path, device_ip, hostname, source, file_size, file_mtime)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_path) DO UPDATE SET
                device_ip  = COALESCE(NULLIF(?, ''), device_ip),
                hostname   = COALESCE(NULLIF(?, ''), hostname),
                file_size  = ?,
                file_mtime = ?
        """, (file_path, device_ip, hostname, source, file_size, file_mtime,
              device_ip, hostname, file_size, file_mtime))
        return cur.lastrowid


def get_all_file_records() -> List[dict]:
    """获取所有文件记录"""
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM file_records ORDER BY file_path DESC
        """).fetchall()
        return [dict(r) for r in rows]


def get_file_record(file_path: str) -> Optional[dict]:
    """按文件路径获取单条记录"""
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM file_records WHERE file_path = ?",
            (file_path,)
        ).fetchone()
        return dict(row) if row else None


def save_analysis(file_path: str, result: dict) -> int:
    """保存分析结果，同时从分析数据中提取真实设备名写入 DB"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    status = "analyzed" if result.get("success", False) else "failed"
    summary = result.get("summary", "")
    result_json = json.dumps(result, ensure_ascii=False, indent=2)
    # 从分析结果中提取真实设备名（sysname）和设备类型
    hostname = result.get("basic_info", {}).get("hostname", "")
    device_type = result.get("device_type", "")

    with _get_conn() as conn:
        cur = conn.execute("""
            UPDATE file_records SET
                analyzed_at = ?,
                status      = ?,
                summary     = ?,
                result_json = ?,
                hostname    = ?,
                device_type = ?
            WHERE file_path = ?
        """, (now, status, summary, result_json, hostname, device_type, file_path))
        return cur.lastrowid


def batch_save_analysis(results: list):
    """批量保存分析结果"""
    with _get_conn() as conn:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        data = []
        for r in results:
            file_path = r.get("file_path", "")
            status = "analyzed" if r.get("success", False) else "failed"
            summary = r.get("summary", "")
            result_json = json.dumps(r, ensure_ascii=False, indent=2)
            hostname = r.get("basic_info", {}).get("hostname", "")
            device_type = r.get("device_type", "")
            data.append((now, status, summary, result_json, hostname, device_type, file_path))
        conn.executemany("""
            UPDATE file_records SET
                analyzed_at = ?, status = ?, summary = ?, result_json = ?,
                hostname = ?, device_type = ?
            WHERE file_path = ?
        """, data)


def delete_records(file_paths: list):
    """删除指定文件路径的记录"""
    if not file_paths:
        return
    with _get_conn() as conn:
        placeholders = ",".join("?" * len(file_paths))
        conn.execute(
            f"DELETE FROM file_records WHERE file_path IN ({placeholders})",
            file_paths
        )


def get_analysis_history() -> List[dict]:
    """获取所有分析记录（按分析时间降序）"""
    with _get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM file_records
            WHERE analyzed_at IS NOT NULL
            ORDER BY analyzed_at DESC
        """).fetchall()
        return [dict(r) for r in rows]
