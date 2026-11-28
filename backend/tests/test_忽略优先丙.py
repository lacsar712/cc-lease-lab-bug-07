"""测忽略优先丙：高低同时入队的争用，排序键不得互盖。

缺陷版调度只按入队先后，双写两路（租约表与队列表）同时写时后写者
覆盖先写者的排序键，且静默返回成功。此测要求：
- 双写序固定（租约表先落优先级，再写队列表的优先级键）
- 两表读引用各自独立，混读即判失败
- 并发/交替入队不丢优先级、不互盖
"""
import tempfile
import threading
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


def _申领(号, 级):
    租约.申领(
        {
            "池键": "pool-compute",
            "租户": "team-race",
            "租约号": 号,
            "优先级": 级,
            "租期分钟": 60,
            "立即生效": True,
        }
    )


def test_高低交替入队不得互盖(新库):
    _申领("ls-race-h1", 9)
    _申领("ls-race-l1", 1)
    _申领("ls-race-h2", 8)
    _申领("ls-race-l2", 2)
    # 高低交替入队：缺陷版后写者用入队序当排序键，把高优先盖成低优先
    续约.入队("ls-race-l1")
    续约.入队("ls-race-h1")
    续约.入队("ls-race-l2")
    续约.入队("ls-race-h2")

    序 = [r["租约号"] for r in 续约.调度列表()]
    assert 序 == ["ls-race-h1", "ls-race-h2", "ls-race-l2", "ls-race-l1"], 序
    for r in 续约.调度列表():
        assert r["优先级"] == r["租约优先级"], f"排序键互盖: {r}"


def test_双写两表优先级一致且引用独立(新库):
    _申领("ls-race-h1", 9)
    _申领("ls-race-l1", 1)
    续约.入队("ls-race-h1")
    续约.入队("ls-race-l1")
    q = {r["租约号"]: r for r in 续约.队列详情()}
    for 号, 行 in q.items():
        assert 行["优先级"] == 说明.租约一条(号)["优先级"]

    # 队列表里的排序键与租约表写入顺序固定：改租约表后队列不得自行漂移
    租约.改优先级("ls-race-l1", 10)
    q2 = {r["租约号"]: r for r in 续约.队列详情()}
    assert q2["ls-race-l1"]["优先级"] == 10
    assert 续约.调度列表()[0]["租约号"] == "ls-race-l1"


def test_并发入队三红不互盖(新库):
    ids = []
    for i in range(6):
        号 = f"ls-race-c{i}"
        _申领(号, 10 - i)
        ids.append(号)

    错 = []

    def 农(号):
        try:
            续约.入队(号)
        except Exception as e:  # noqa: BLE001
            错.append((号, e))

    ts = [threading.Thread(target=农, args=(x,)) for x in ids]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not 错, 错

    行们 = 续约.队列详情()
    assert len(行们) == len(ids)
    for r in 行们:
        assert r["优先级"] == r["租约优先级"], r
    级们 = [r["优先级"] for r in 行们]
    assert 级们 == sorted(级们, reverse=True)
