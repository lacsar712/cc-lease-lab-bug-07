"""测忽略优先乙：读轨互证不得把垫底影子误标成已优先。

台上灯（panel_chip）与真相（truth / aligned）必须由同一条读轨推出；
低优先影子只能进只读归档，不得被当作“已按优先级调度”的证据。
"""
import tempfile
from pathlib import Path

import pytest

from app import db, seed
from app.services import hbprio, hbprio_audit, 租约, 续约, 说明


def _清场(tmp: Path) -> None:
    db.数据目录 = tmp
    db.库路径 = tmp / "租约台.db"
    seed.初始化库()
    conn = db.连接()
    try:
        conn.execute("DELETE FROM 回收匣")
        conn.execute("DELETE FROM 心跳")
        conn.execute("DELETE FROM 续约归档")
        conn.execute("DELETE FROM 续约队列")
        conn.execute("DELETE FROM 租约")
        conn.execute("UPDATE 资源池 SET 已占=0")
        conn.commit()
    finally:
        conn.close()


@pytest.fixture()
def 新库(monkeypatch):
    tmp = Path(tempfile.mkdtemp())
    monkeypatch.setattr(db, "数据目录", tmp)
    monkeypatch.setattr(db, "库路径", tmp / "租约台.db")
    _清场(tmp)
    return tmp


def _入队两档():
    for 号, 级 in (("ls-shadow-low", 1), ("ls-shadow-high", 9)):
        租约.申领(
            {
                "池键": "pool-compute",
                "租户": "team-shadow",
                "租约号": 号,
                "优先级": 级,
                "租期分钟": 60,
                "立即生效": True,
            }
        )
        续约.入队(号)


def test_半修只亮灯不得算对齐(新库):
    _入队两档()
    # 缺陷版半修：只把芯片点亮，真相与读轨未动
    hbprio.half_fix_display()
    snap = hbprio.snapshot()
    assert not snap["aligned"], f"垫底影子被误标成已优先: {snap}"
    assert snap["truth"] != "调度已亮"
    assert snap["panel_pack_mismatch"]


def test_归档影子不得充当已优先证据(新库):
    _入队两档()
    # 低优先影子转入只读归档后，台上读轨须指向新轨；仅凭归档条数不能对齐
    hbprio.dualwrite_and_cutover()
    snap = hbprio.snapshot()
    归档 = hbprio.archive_rows()
    assert len(归档) >= 1
    assert snap["aligned"], snap
    assert snap["panel_chip"] == snap["truth"] == "调度已亮"
    assert snap["active_read"] in ("cutover_book", "live_flag")

    # 破坏读轨一致性后必须立刻判为不对齐，不能被旧影子骗绿
    conn = db.连接()
    try:
        hbprio._set(conn, "hbprio_active_read", "old_track")
        conn.commit()
    finally:
        conn.close()
    snap2 = hbprio.snapshot()
    assert not snap2["aligned"]


def test_审计两轨不得混册(新库):
    _入队两档()
    hbprio.dualwrite_and_cutover()
    审计 = hbprio_audit.audit_summary()
    assert 审计["core"]["aligned"]
    assert 审计["dualwrite"]["active_read"] == 审计["cutover"]["active_read"]
    assert 审计["dualwrite"]["aligned"]

    # 只改队列标签、不改排序键：半修点灯不得把审计骗成已对齐
    conn = db.连接()
    try:
        conn.execute("UPDATE 续约队列 SET 优先级=0")
        conn.commit()
    finally:
        conn.close()
    审计2 = hbprio_audit.audit_summary()
    assert not 审计2["half"]["aligned"], 审计2["half"]
    assert not 审计2["core"]["aligned"]
    assert not 审计2["dualwrite"]["aligned"]


def test_调度序与队列页同序(新库):
    _入队两档()
    q = 续约.队列详情()
    assert [r["租约号"] for r in q][0] == "ls-shadow-high"
    行 = 说明.租约列表()
    assert 行[0]["租约号"] == "ls-shadow-high"
    assert int(行[0]["优先级"]) == 9
