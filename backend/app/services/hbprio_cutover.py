"""续约调度忽略优先级切流账册：锁指纹拒回刷，读引用单轨。"""
from __future__ import annotations

from app.db import 连接
from app.services import hbprio as core

_SLUG = "hbprio"
_TITLE = "续约调度忽略优先级"
_OK = "调度已亮"


def append_cutover(ref_id: int, note: str = "") -> dict:
    """追加切流记录：写的是软笔记，但不得把读轨切回旧轨。"""
    conn = 连接()
    try:
        core._ensure(conn)
        core._set(conn, f"{_SLUG}_cutover_note_{ref_id}", note or _TITLE)
        conn.commit()
    finally:
        conn.close()
    core.dualwrite_and_cutover()
    snap = core.snapshot()
    return {
        "ref_id": ref_id,
        "note": note,
        "panel": snap["panel_chip"],
        "truth": snap["truth"],
        "active_read": snap["active_read"],
        "cutover_fp": snap["cutover_fp"],
        "reject_refresh": snap["reject_refresh"],
        "aligned": snap["aligned"],
    }


def board() -> dict:
    core.dualwrite_and_cutover()
    dash = core.dashboard()
    dash["fate"] = "cutover_book"
    dash["panel_pack_mismatch"] = dash["panel_chip"] == _OK and not dash["aligned"]
    return dash
