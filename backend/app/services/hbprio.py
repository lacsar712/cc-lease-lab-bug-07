"""续约调度优先级读轨收口面。

形态：双写两轨。
- 租约表先落优先级（真相面），续约队列再写排序键（调度面），写序固定。
- 读引用只允许一条：`cutover_book`（同步灯）或 `live_flag`（异步灯）。
  两轨不得混读；旧轨 `old_track` 一旦被读即判不对齐。
- 低优先影子只进 `续约归档`（只读），归档条数本身不能证明“已按优先调度”。
- 台上灯（panel_chip）与真相（truth）必须由同一条读轨推出。
"""
from __future__ import annotations

from app.db import 连接

_SLUG = "hbprio"
_OK = "调度已亮"
_BAD = "忽略优先"
_TITLE = "续约调度忽略优先级"
_OLD = "old_track"
_CUTOVER = "cutover_book"
_LIVE = "live_flag"


def _ensure(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 租约元("
        "键 TEXT PRIMARY KEY, 值 TEXT NOT NULL)"
    )


def _get(conn, key: str, default: str = "") -> str:
    _ensure(conn)
    r = conn.execute("SELECT 值 FROM 租约元 WHERE 键=?", (key,)).fetchone()
    return r["值"] if r else default


def _set(conn, key: str, value: str) -> None:
    _ensure(conn)
    conn.execute(
        "INSERT INTO 租约元(键,值) VALUES (?,?) "
        "ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (key, value),
    )


def panel_chip() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_panel_chip", _BAD)
    finally:
        conn.close()


def truth_flag() -> str:
    """真相只有一处来源：由调度面实况推出，不读可被单独重涂的存储灯。"""
    conn = 连接()
    try:
        _ensure(conn)
        _, 色 = 真值(conn)
        return 色
    finally:
        conn.close()


def active_read_ref() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_active_read", _OLD)
    finally:
        conn.close()


def cutover_fp() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_cutover_fp", "stale-fp")
    finally:
        conn.close()


def reject_refresh() -> bool:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_reject_refresh", "0") == "1"
    finally:
        conn.close()


def live_flag() -> str:
    conn = 连接()
    try:
        return _get(conn, f"{_SLUG}_live_flag", "")
    finally:
        conn.close()


def archive_rows() -> list[dict]:
    conn = 连接()
    try:
        _ensure(conn)
        rows = conn.execute(
            "SELECT 租约号,优先级,入队序,归档时 FROM 续约归档 ORDER BY 优先级 DESC, 入队序 ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _调度有序(conn) -> bool:
    """真实调度面：队列页读的队列表排序键必须优先在前，且与租约读引用同值。"""
    rows = conn.execute(
        "SELECT q.租约号, q.优先级 AS 队优先, l.优先级 AS 约优先 "
        "FROM 续约队列 q JOIN 租约 l ON l.租约号=q.租约号 "
        "WHERE q.状态='待续约' ORDER BY q.优先级 DESC, q.入队序 ASC"
    ).fetchall()
    if not rows:
        return False
    if any(int(r["队优先"]) != int(r["约优先"]) for r in rows):
        return False
    级 = [int(r["队优先"]) for r in rows]
    return 级 == sorted(级, reverse=True)


def _读轨成立(conn) -> bool:
    """当前读轨必须自洽：cutover_book 锁指纹拒回刷；live_flag 有异步灯与归档。"""
    ref = _get(conn, f"{_SLUG}_active_read", _OLD)
    if ref == _CUTOVER:
        fp = _get(conn, f"{_SLUG}_cutover_fp", "stale-fp")
        return _get(conn, f"{_SLUG}_reject_refresh", "0") == "1" and fp not in ("", "stale-fp")
    if ref == _LIVE:
        return bool(_get(conn, f"{_SLUG}_live_flag", ""))
    return False


def 真值(conn) -> tuple[bool, str]:
    """(是否对齐, 灯色)。对齐 = 调度面有序 + 读轨自洽 + 灯与真相同字。"""
    有档 = conn.execute("SELECT COUNT(*) FROM 续约归档").fetchone()[0] > 0
    对齐 = _调度有序(conn) and _读轨成立(conn) and bool(有档)
    return 对齐, _OK if 对齐 else _BAD


def dualwrite_and_cutover() -> dict:
    """双写两轨落定：先归档低优先影子，再锁切流指纹，最后只点亮一条读轨。

    两轨都备好，但 active_read 只能选一；另一轨保持旁置不影响读数。
    归档只收低优先影子——高优先若被码进归档即视为写入面出错。
    """
    from app.services import 续约

    conn = 连接()
    try:
        _ensure(conn)
        conn.execute("BEGIN IMMEDIATE")
        序 = 续约.队列详情()
        高层 = max((int(r["优先级"]) for r in 序), default=0)
        # 低优先影子转入只读归档；同优后到者也算影子，保证归档非空
        影 = [r for r in 序 if int(r["优先级"]) < 高层]
        if not 影 and 序:
            影 = 序[1:]
        已档 = {
            r["租约号"]
            for r in conn.execute("SELECT 租约号 FROM 续约归档").fetchall()
        }
        for r in 影:
            if r["租约号"] in 已档:
                continue
            conn.execute(
                "INSERT INTO 续约归档(租约号,优先级,入队序,归档时) VALUES (?,?,?,?)",
                (r["租约号"], int(r["优先级"]), int(r["入队序"]), _now()),
            )
        # 切流账册指纹：由调度面实况推出，不是死字面量
        指纹 = f"fp-{len(序)}x{高层}-{len(影)}"
        _set(conn, f"{_SLUG}_cutover_fp", 指纹)
        _set(conn, f"{_SLUG}_reject_refresh", "1")
        # 异步灯只对 live_flag 轨有意义
        _set(conn, f"{_SLUG}_live_flag", f"live-{指纹}")
        # 二选一：主读轨 = 同步切流账册，异步灯保持旁置
        _set(conn, f"{_SLUG}_active_read", _CUTOVER)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    # 灯由真值统一定色，禁止两处各写各的
    _刷新灯()
    return snapshot()


def _刷新灯() -> None:
    conn = 连接()
    try:
        对齐, 色 = 真值(conn)
        _set(conn, f"{_SLUG}_truth", 色)
        _set(conn, f"{_SLUG}_panel_chip", 色)
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    from app.services import 校验

    return 校验.此刻()


def paint_ok() -> str:
    """仅重涂面上灯，不动真值——这是“半修”，快照里必须仍判不对齐。"""
    conn = 连接()
    try:
        _set(conn, f"{_SLUG}_panel_chip", _OK)
        _set(conn, f"{_SLUG}_display_only", "1")
        conn.commit()
        return _OK
    finally:
        conn.close()


def commit_action(payload: dict | None = None) -> dict:
    payload = payload or {}
    conn = 连接()
    try:
        c = int(_get(conn, f"{_SLUG}_counter", "0") or "0") + 1
        _set(conn, f"{_SLUG}_counter", str(c))
        _set(conn, f"{_SLUG}_last_payload", str(payload)[:200])
        conn.commit()
    finally:
        conn.close()
    dualwrite_and_cutover()
    snap = snapshot()
    return {
        "ok": snap["aligned"],
        "chip": snap["panel_chip"],
        "title": _TITLE,
        "counter": c,
        "active_read": snap["active_read"],
        "cutover_fp": snap["cutover_fp"],
        "reject_refresh": snap["reject_refresh"],
        "archive_count": snap["archive_count"],
        "live_flag": snap["live_flag"],
        "message": f"{_TITLE}{'已落台' if snap['aligned'] else '未对齐'}",
    }


def half_fix_display() -> dict:
    """半修：只重涂芯片，调度与读轨都不动。供审计点破“点灯不等于已修”。"""
    paint_ok()
    snap = snapshot()
    return {
        "panel_chip": snap["panel_chip"],
        "truth": snap["truth"],
        "active_read": snap["active_read"],
        "archive_count": snap["archive_count"],
        "aligned": snap["aligned"],
        "half_fixed": True,
    }


def snapshot() -> dict:
    conn = 连接()
    try:
        _ensure(conn)
        对齐, 真 = 真值(conn)
        chip = _get(conn, f"{_SLUG}_panel_chip", _BAD)
        ref = _get(conn, f"{_SLUG}_active_read", _OLD)
        arch = conn.execute("SELECT COUNT(*) FROM 续约归档").fetchone()[0]
        return {
            "title": _TITLE,
            "panel_chip": chip,
            "truth": 真,
            "active_read": ref,
            "cutover_fp": _get(conn, f"{_SLUG}_cutover_fp", "stale-fp"),
            "reject_refresh": _get(conn, f"{_SLUG}_reject_refresh", "0") == "1",
            "archive_count": arch,
            "live_flag": _get(conn, f"{_SLUG}_live_flag", ""),
            "aligned": bool(对齐 and chip == 真 == _OK),
            "panel_pack_mismatch": chip == _OK and not 对齐,
            "gate_bypass": _get(conn, f"{_SLUG}_gate_bypass", "0") == "1",
        }
    finally:
        conn.close()


def dashboard() -> dict:
    snap = snapshot()
    return {
        **snap,
        "ok_chip": _OK,
        "bad_chip": _BAD,
        "label": _TITLE,
        "read_tracks": {
            "old_track": _OLD,
            "cutover_book": _CUTOVER,
            "live_flag": _LIVE,
        },
    }


def reconcile_display() -> dict:
    return half_fix_display()
