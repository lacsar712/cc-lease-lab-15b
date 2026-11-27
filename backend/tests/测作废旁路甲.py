"""失败测甲（作废旁路）：作废不得把已释占用加回去。

夹具键：作废冲突
真相形态：租约已回收、池占用已释放，但回收匣里仍有一笔待回收单。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db, seed  # noqa: E402
from app.services import 回收, 资源, 租约  # noqa: E402

夹具键 = "作废冲突"
池键 = "pool-void-conflict-a"
回收号 = "rc-void-conflict-a"
租约号 = "ls-void-conflict-a"


@pytest.fixture()
def 冲突库(tmp_path, monkeypatch):
    db_path = tmp_path / "作废冲突甲.db"
    db.数据目录 = tmp_path
    db.库路径 = db_path
    seed.初始化库()

    资源.登记({"池键": 池键, "名称": "作废冲突甲池", "容量": 10})
    租约.申领(
        {
            "池键": 池键,
            "租户": "operator-a",
            "租约号": 租约号,
            "租期分钟": 30,
            "立即生效": True,
        }
    )
    # 复现扫描入匣时已经释放占用的真相；作废只能保持 0，不能补回 1。
    资源.释放一格(池键)
    conn = db.连接()
    try:
        conn.execute("UPDATE 租约 SET 状态='已回收' WHERE 租约号=?", (租约号,))
        conn.commit()
    finally:
        conn.close()
    回收.入匣({"租约号": 租约号, "回收号": 回收号, "原因": 夹具键})

    def 禁止加回(*args, **kwargs):
        raise AssertionError("作废路径不得调用资源预占/加回占用")

    monkeypatch.setattr(资源, "预占一格", 禁止加回)
    return {"db": db_path, "回收号": 回收号, "租约号": 租约号, "池键": 池键}


def test_甲_作废后已释占用不得加回_并写旁路指纹(冲突库):
    before = 资源.一条(池键)["已占"]
    assert before == 0

    out = 回收.作废(回收号, "甲口复现：作废冲突")

    after = 资源.一条(池键)["已占"]
    assert after == before == 0, "作废不得把已释占用悄悄加回去"
    assert out["状态"] == "已作废"
    assert out.get("作废已记") is True or "作废已记" in str(out.get("消息", ""))

    conn = db.连接()
    try:
        finger = conn.execute(
            """
            SELECT * FROM 旁路切流册
            WHERE 回收号=? AND 动作='匣作废指纹'
            ORDER BY 册号 DESC LIMIT 1
            """,
            (回收号,),
        ).fetchone()
        assert finger is not None, "作废瞬间必须把匣作废指纹写入旁路切流册"
        assert finger["夹具键"] == 夹具键
        assert finger["占用前"] == before
        assert finger["占用后"] == after
        assert finger["指纹"] and len(finger["指纹"]) == 64
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-vv"]))
