"""失败测乙（作废旁路）：互证不得把作废影子误标成仍待回收。

作废后的现行互证必须读当前回收匣状态；两轨分别引用回收匣与租约，
不能把“回收轨已作废”和“续约/租约轨自有真相”对倒。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db, seed  # noqa: E402
from app.services import 互证, 回收, 资源, 租约  # noqa: E402

夹具键 = "作废冲突"
池键 = "pool-void-conflict-b"
回收号 = "rc-void-conflict-b"
租约号 = "ls-void-conflict-b"


@pytest.fixture()
def 作废库(tmp_path):
    db.数据目录 = tmp_path
    db.库路径 = tmp_path / "作废冲突乙.db"
    seed.初始化库()
    资源.登记({"池键": 池键, "名称": "作废冲突乙池", "容量": 8})
    租约.申领(
        {
            "池键": 池键,
            "租户": "operator-b",
            "租约号": 租约号,
            "租期分钟": 45,
            "立即生效": False,
        }
    )
    # 本形态是“从未释”：待生效租约仍占一格，作废回收单不等于释放占用。
    回收.入匣({"租约号": 租约号, "回收号": 回收号, "原因": 夹具键})
    回收.作废(回收号, "乙口复现：互证影子")
    return {"回收号": 回收号, "租约号": 租约号, "池键": 池键}


def test_乙_互证现行面不把作废单计作待回收(作废库):
    rep = 互证.跑一次()

    assert "待回收单号" in rep, "互证报告必须给出待回收单号引用"
    assert "已作废单号" in rep, "互证报告必须给出现行已作废单号引用"
    assert 回收号 not in rep["待回收单号"]
    assert 回收号 in rep["已作废单号"]
    assert rep["待回收数"] == len(rep["待回收单号"])

    conn = db.连接()
    try:
        rows = {
            r["轨名"]: dict(r)
            for r in conn.execute(
                "SELECT * FROM 作废双写轨 WHERE 回收号=?", (回收号,)
            ).fetchall()
        }
    finally:
        conn.close()

    assert {"回收轨", "续约轨"} <= set(rows)
    回收轨 = rows["回收轨"]
    续约轨 = rows["续约轨"]
    assert 回收轨["读引用"] == "回收匣.状态"
    assert 回收轨["读值"] == "已作废"
    assert 续约轨["读引用"] == "租约.状态"
    assert 续约轨["读值"] == "待生效"
    assert 回收轨["读引用"] != 续约轨["读引用"], "两轨读引用必须不同"
    assert 回收轨["读值"] != 续约轨["读值"], "两轨结果禁止对倒"
    assert 回收轨["成败"] == "成"
    assert 续约轨["成败"] == "成"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-vv"]))
