from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app.db import 连接
from app.services import 校验, 说明


def _留痕(conn, 操作, 租约号, 详情=""):
    conn.execute(
        "INSERT INTO 操作留痕(时刻,操作,租约号,详情) VALUES (?,?,?,?)",
        (校验.此刻(), 操作, 租约号, 详情),
    )


def 入队(租约号: str) -> dict:
    """把租约写入待续约队列。排序键只认租约表里的优先级。"""
    租约号 = 校验.租约号(租约号)
    conn = 连接()
    try:
        conn.execute("BEGIN IMMEDIATE")
        行 = conn.execute("SELECT * FROM 租约 WHERE 租约号=?", (租约号,)).fetchone()
        if not 行:
            raise ValueError("无此租约")
        if 行["状态"] not in ("生效中", "已续约"):
            raise ValueError("仅生效租约可入续约队")
        优先级 = int(行["优先级"])
        已有 = conn.execute(
            "SELECT 1 FROM 续约队列 WHERE 租约号=?", (租约号,)
        ).fetchone()
        if 已有:
            # 重入队只抢排序键，不改入队序，避免先后互盖
            conn.execute(
                "UPDATE 续约队列 SET 优先级=?, 状态='待续约' WHERE 租约号=?",
                (优先级, 租约号),
            )
        else:
            下一序 = int(
                conn.execute("SELECT COALESCE(MAX(入队序),0)+1 FROM 续约队列").fetchone()[0]
            )
            conn.execute(
                """INSERT INTO 续约队列(租约号,优先级,入队序,状态,入队时)
                   VALUES (?,?,?,'待续约',?)""",
                (租约号, 优先级, 下一序, 校验.此刻()),
            )
        _留痕(conn, "入续约队", 租约号, f"优先级{优先级}")
        conn.commit()
        return 队列一条(conn, 租约号)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 队列一条(conn, 租约号: str) -> dict:
    r = conn.execute(
        """SELECT q.*, l.优先级 AS 租约优先级, l.池键, l.租户, l.状态 AS 租约状态
           FROM 续约队列 q JOIN 租约 l ON l.租约号=q.租约号 WHERE q.租约号=?""",
        (租约号,),
    ).fetchone()
    return dict(r) if r else {}


def _按优先序(conn, where: str = "", 参数: tuple = ()) -> list:
    """调度/队列页的读引用 = 队列表排序键（q.优先级 + 入队序）。

    租约台读的是租约表优先级（另一条读引用）。两轨由写序保证同值，
    对齐由 hbprio 比对两引用得出；任一轨被单独改写即判不对齐。
    """
    sql = (
        "SELECT q.*, l.优先级 AS 租约优先级, l.池键, l.租户, l.状态 AS 租约状态 "
        "FROM 续约队列 q JOIN 租约 l ON l.租约号=q.租约号 "
        f"{where} ORDER BY q.优先级 DESC, q.入队序 ASC, q.租约号 ASC"
    )
    return [dict(r) for r in conn.execute(sql, 参数).fetchall()]


def 调度列表() -> list:
    conn = 连接()
    try:
        return _按优先序(conn, "WHERE q.状态='待续约'")
    finally:
        conn.close()


def 队列详情() -> list:
    """队列页与调度序同源：同一 SQL 排序键。"""
    conn = 连接()
    try:
        return _按优先序(conn)
    finally:
        conn.close()


def 出队() -> dict | None:
    序号 = 连接()
    try:
        序号.execute("BEGIN IMMEDIATE")
        首 = _按优先序(序号, "WHERE q.状态='待续约'")
        if not 首:
            序号.commit()
            return None
        行 = 首[0]
        序号.execute("UPDATE 续约队列 SET 状态='已出队' WHERE 租约号=?", (行["租约号"],))
        _留痕(序号, "续约出队", 行["租约号"], f"优先级{行['优先级']}")
        序号.commit()
        return 行
    except Exception:
        序号.rollback()
        raise
    finally:
        序号.close()


def _默认延长分钟() -> int:
    规 = 说明.租账规()
    try:
        return max(5, int(规.get("默认租期分钟", "120")))
    except ValueError:
        return 120


def 发心跳(body: dict) -> dict:
    租约号 = 校验.租约号(body.get("租约号"))
    模拟失败 = bool(body.get("模拟失败"))
    conn = 连接()
    try:
        row = conn.execute("SELECT * FROM 租约 WHERE 租约号=?", (租约号,)).fetchone()
        if not row:
            raise ValueError("无此租约")
        if row["状态"] not in ("生效中", "已续约", "待生效"):
            raise ValueError("当前状态不可心跳")
        if row["状态"] == "待生效":
            raise ValueError("请先激活租约再发心跳")
        心跳号 = f"hb-{uuid.uuid4().hex[:8]}"
        结果 = "失败" if 模拟失败 else "成功"
        延迟 = int(body.get("延迟毫秒") or 35)
        说明文 = str(body.get("说明") or "页面手动心跳")
        conn.execute(
            """INSERT INTO 心跳(心跳号,租约号,时刻,结果,延迟毫秒,说明) VALUES (?,?,?,?,?,?)""",
            (心跳号, 租约号, 校验.此刻(), 结果, 延迟, 说明文),
        )
        回报 = {"心跳号": 心跳号, "租约号": 租约号, "结果": 结果}
        if 结果 == "成功":
            延长 = int(body.get("延长分钟") or _默认延长分钟() // 4)
            延长 = 校验.正整数("延长分钟", 延长, 下限=1, 上限=24 * 60)
            新到期 = datetime.now(timezone.utc) + timedelta(minutes=延长)
            iso = 新到期.strftime("%Y-%m-%dT%H:%M:%SZ")
            conn.execute(
                """UPDATE 租约 SET 状态='已续约', 到期时刻=?, 续约次数=续约次数+1, 更新时=?
                   WHERE 租约号=?""",
                (iso, 校验.此刻(), 租约号),
            )
            回报["新到期时刻"] = iso
            回报["状态"] = "已续约"
        else:
            回报["状态"] = row["状态"]
        _留痕(conn, "心跳续约", 租约号, 结果)
        conn.commit()
        return 回报
    finally:
        conn.close()


def 批量心跳(租约号列表: list[str]) -> list:
    """按优先级重排后再逐个心跳，不再使用字母序。"""
    号们 = sorted({str(x) for x in 租约号列表})
    conn = 连接()
    try:
        级 = {}
        if 号们:
            占位 = ",".join("?" for _ in 号们)
            for r in conn.execute(
                f"SELECT 租约号,优先级 FROM 租约 WHERE 租约号 IN ({占位})", 号们
            ).fetchall():
                级[str(r["租约号"])] = int(r["优先级"])
    finally:
        conn.close()
    号们.sort(key=lambda x: (-级.get(x, 0), x))
    out = []
    for lid in 号们:
        try:
            out.append(发心跳({"租约号": lid}))
        except ValueError as e:
            out.append({"租约号": lid, "错误": str(e)})
    return out


def 最近失败次数(租约号: str, 窗口: int = 5) -> int:
    conn = 连接()
    try:
        rows = conn.execute(
            "SELECT 结果 FROM 心跳 WHERE 租约号=? ORDER BY 时刻 DESC LIMIT ?",
            (租约号, 窗口),
        ).fetchall()
        return sum(1 for r in rows if r["结果"] != "成功")
    finally:
        conn.close()