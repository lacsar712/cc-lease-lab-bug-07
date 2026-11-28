"""续约调度忽略优先级双写两轨：归档旧影子、写新旗、只读一条轨。"""
from __future__ import annotations

from app.db import 连接
from app.services import hbprio as core

_SLUG = "hbprio"
_TITLE = "续约调度忽略优先级"
_OK = "调度已亮"


def apply_dualwrite(note: str = "") -> dict:
    """双写落两笔后回读同一条轨：租约优先级在前，队列排序键在后。"""
    conn = 连接()
    try:
        core._ensure(conn)
        core._set(conn, f"{_SLUG}_dual_note", note or _TITLE)
        conn.commit()
    finally:
        conn.close()
    snap = core.dualwrite_and_cutover()
    return {
        "dual_chip": snap["panel_chip"],
        "truth": snap["truth"],
        "active_read": snap["active_read"],
        "archive_count": snap["archive_count"],
        "live_flag": snap["live_flag"],
        "aligned": snap["aligned"],
    }


def dual_board() -> dict:
    apply_dualwrite()
    dash = core.dashboard()
    return {
        "dual_chip": dash["panel_chip"],
        "truth": dash["truth"],
        "active_read": dash["active_read"],
        "archive": core.archive_rows(),
        "live_flag": dash["live_flag"],
        "dash": dash,
        "fate": "dualwrite",
        "aligned": dash["aligned"],
        "panel_pack_mismatch": dash["panel_chip"] == _OK and not dash["aligned"],
        "title": f"{_TITLE}双写面",
    }
