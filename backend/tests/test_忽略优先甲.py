"""测忽略优先甲：调度必须尊重优先级，高优先不得垫在续约队尾。

复现：先入队低优先，再入队高优先。缺陷版只按入队先后调度，
高优先会一直垫底；出队（续约）也必须按优先级重排。
"""
import tempfile
from pathlib import Path

import pytest

from app import db, seed
from app.services import 租约, 续约, 说明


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


def _申领(租约号: str, 优先级: int) -> None:
    租约.申领(
        {
            "池键": "pool-compute",
            "租户": "team-prio",
            "租约号": 租约号,
            "优先级": 优先级,
            "租期分钟": 60,
            "立即生效": True,
        }
    )


def test_高优先不得垫底_入队按优先级排序(新库):
    _申领("ls-pri-low", 1)
    _申领("ls-pri-high", 9)
    _申领("ls-pri-mid", 5)
    # 故意按“先低后高”的入队顺序补登，缺陷版会照抄入队先后
    续约.入队("ls-pri-low")
    续约.入队("ls-pri-high")
    续约.入队("ls-pri-mid")

    列表 = 续约.调度列表()
    号们 = [r["租约号"] for r in 列表]
    assert 号们[0] == "ls-pri-high", f"高优先仍垫底: {号们}"
    assert 号们.index("ls-pri-mid") < 号们.index("ls-pri-low")
    assert all(r["优先级"] == r["租约优先级"] for r in 列表)


def test_续约出队必须按优先级重排(新库):
    _申领("ls-pri-low", 1)
    _申领("ls-pri-high", 9)
    _申领("ls-pri-mid", 5)
    续约.入队("ls-pri-low")
    续约.入队("ls-pri-high")
    续约.入队("ls-pri-mid")

    出队序 = []
    while True:
        行 = 续约.出队()
        if not 行:
            break
        出队序.append(行["租约号"])
    assert 出队序[:3] == ["ls-pri-high", "ls-pri-mid", "ls-pri-low"], 出队序

    # 批量心跳同样要按优先级处理，而不是按租约号字母序
    结果 = 续约.批量心跳(["ls-pri-low", "ls-pri-mid", "ls-pri-high"])
    assert [r["租约号"] for r in 结果] == ["ls-pri-high", "ls-pri-mid", "ls-pri-low"], 结果


def test_租约行必须落优先级(新库):
    _申领("ls-pri-high", 9)
    row = 说明.租约一条("ls-pri-high")
    assert int(row["优先级"]) == 9
