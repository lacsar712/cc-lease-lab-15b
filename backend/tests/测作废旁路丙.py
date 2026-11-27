"""争用失败测（作废旁路丙）：两名操作员同时作废与确认，不得互相覆盖。

复现夹具键仍是“作废冲突”。每一轮都使用“从未释”形态：
待回收单对应生效租约且占用仍在。这样谁获胜，谁就必须承担对应真相：
- 作废胜：单已作废、租约仍生效、占用不变；
- 确认胜：单已回收、租约已回收、占用恰好释放一次。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db, seed  # noqa: E402
from app.services import 回收, 资源, 租约  # noqa: E402

夹具键 = "作废冲突"
池键 = "pool-void-conflict-c"


@pytest.fixture(scope="module")
def 争用库(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("作废丙")
    db.数据目录 = tmp_path
    db.库路径 = tmp_path / "作废冲突丙.db"
    seed.初始化库()
    资源.登记({"池键": 池键, "名称": "作废冲突丙池", "容量": 1000})
    return db.库路径


def _一轮(轮号: int) -> dict:
    回收号 = f"rc-void-race-{轮号}"
    租约号 = f"ls-void-race-{轮号}"
    租约.申领(
        {
            "池键": 池键,
            "租户": f"race-{轮号}",
            "租约号": 租约号,
            "租期分钟": 60,
            "立即生效": True,
        }
    )
    回收.入匣({"租约号": 租约号, "回收号": 回收号, "原因": 夹具键})
    occ0 = 资源.一条(池键)["已占"]

    barrier = threading.Barrier(2)
    结果 = {"作废": None, "确认": None}
    错误: dict[str, Exception] = {}

    def run(动作: str):
        barrier.wait()
        try:
            if 动作 == "作废":
                结果[动作] = 回收.作废(回收号, f"争用作废 {轮号}")
            else:
                结果[动作] = 回收.确认回收(回收号)
        except Exception as exc:  # 测试要分类所有并发结果
            错误[动作] = exc

    t1 = threading.Thread(target=run, args=("作废",))
    t2 = threading.Thread(target=run, args=("确认",))
    t1.start()
    t2.start()
    t1.join(timeout=20)
    t2.join(timeout=20)
    assert not t1.is_alive() and not t2.is_alive(), "争用请求超时，可能发生锁死"

    conn = db.连接()
    try:
        box = dict(
            conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        )
        lease = dict(
            conn.execute("SELECT * FROM 租约 WHERE 租约号=?", (租约号,)).fetchone()
        )
    finally:
        conn.close()
    occ1 = 资源.一条(池键)["已占"]

    return {
        "轮号": 轮号,
        "回收号": 回收号,
        "租约号": 租约号,
        "occ0": occ0,
        "occ1": occ1,
        "box": box,
        "lease": lease,
        "结果": 结果,
        "错误": 错误,
    }


def test_丙_两路同时作废与确认_只允许一个胜者且状态不互盖(争用库):
    rounds = [_一轮(i) for i in range(4)]

    for r in rounds:
        errs = r["错误"]
        assert not any(type(e).__name__ == "OperationalError" for e in errs.values()), (
            "并发不得把 SQLite 锁错误泄漏给操作员: "
            + repr({k: str(v) for k, v in errs.items()})
        )

        success_actions = [a for a, v in r["结果"].items() if v is not None]
        assert len(success_actions) == 1, (
            f"第{r['轮号']}轮必须恰好一个操作成功，实际成功={success_actions}, "
            f"错误={ {k: repr(v) for k, v in errs.items()} }"
        )

        winner = success_actions[0]
        loser = "确认" if winner == "作废" else "作废"
        assert loser in errs, "败者必须收到冲突拒绝，不能静默覆盖胜者状态"
        assert isinstance(errs[loser], 回收.冲突Error), (
            f"败者应收到可回刷的冲突错误，实际: {type(errs[loser])!r}"
        )

        assert r["box"]["状态"] == ("已作废" if winner == "作废" else "已回收")
        assert r["结果"][winner]["状态"] == r["box"]["状态"], "胜者返回必须与库内最终状态一致"

        if winner == "作废":
            assert r["lease"]["状态"] == "生效中", "作废不得改动租约真相"
            assert r["occ1"] == r["occ0"], "作废获胜时占用必须不变"
        else:
            assert r["lease"]["状态"] == "已回收", "确认获胜时租约必须回收"
            assert r["occ1"] == r["occ0"] - 1, "确认获胜时占用必须恰好释放一次"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-vv", "-s"]))
