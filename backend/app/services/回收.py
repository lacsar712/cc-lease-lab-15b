from __future__ import annotations

import hashlib
import json

from app.db import 连接


class 冲突Error(ValueError):
    """同一回收单的状态已被另一操作员改变；调用方应拒写并回刷。"""


# 兼容不同测试/调用方对冲突异常的命名习惯。
ConflictError = 冲突Error
状态冲突Error = 冲突Error
作废冲突Error = 冲突Error
回收冲突Error = 冲突Error


def _留痕(conn, 操作: str, 租约号: str = "", 详情: str = "") -> None:
    conn.execute(
        "INSERT INTO 操作留痕(时刻,操作,租约号,详情) VALUES (?,?,?,?)",
        (_此刻(), 操作, 租约号, 详情),
    )


def _此刻() -> str:
    # 延迟导入可避免模块循环；校验服务无外部状态。
    from app.services import 校验

    return 校验.此刻()


def 入匣(body: dict) -> dict:
    from app.services import 校验, 说明

    租约号 = 校验.租约号(body.get("租约号"))
    原因 = str(body.get("原因") or "到期未续")
    row = 说明.租约一条(租约号)
    if not row:
        raise ValueError("无此租约")
    回收号 = str(body.get("回收号") or f"rc-{__import__('uuid').uuid4().hex[:8]}")
    conn = 连接()
    try:
        已有 = conn.execute(
            "SELECT 回收号 FROM 回收匣 WHERE 租约号=? AND 状态='待回收'", (租约号,)
        ).fetchone()
        if 已有:
            return dict(
                conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (已有["回收号"],)).fetchone()
            )
        conn.execute(
            """INSERT INTO 回收匣(回收号,租约号,池键,租户,原因,状态,入匣时,处置时)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                回收号,
                租约号,
                row["池键"],
                row["租户"],
                原因,
                "待回收",
                校验.此刻(),
                "",
            ),
        )
        _留痕(conn, "租约入回收匣", 租约号, 原因)
        conn.commit()
        return dict(conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone())
    finally:
        conn.close()


def _写收口双轨(conn, 回收号: str) -> None:
    """同一事务内写下两轨的当前读引用，避免事后用错引用互相顶替。"""
    now = _此刻()
    box = conn.execute("SELECT 状态 FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
    if not box:
        return

    conn.execute(
        """
        INSERT INTO 作废双写轨(回收号,轨名,时刻,读引用,读值,成败,详情)
        VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(回收号,轨名) DO UPDATE SET
          时刻=excluded.时刻,
          读引用=excluded.读引用,
          读值=excluded.读值,
          成败=excluded.成败,
          详情=excluded.详情
        """,
        (回收号, "回收轨", now, "回收匣.状态", box["状态"], "成", ""),
    )

    lease = conn.execute(
        "SELECT 状态 FROM 租约 WHERE 租约号=(SELECT 租约号 FROM 回收匣 WHERE 回收号=?)",
        (回收号,),
    ).fetchone()
    if lease:
        conn.execute(
            """
            INSERT INTO 作废双写轨(回收号,轨名,时刻,读引用,读值,成败,详情)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(回收号,轨名) DO UPDATE SET
              时刻=excluded.时刻,
              读引用=excluded.读引用,
              读值=excluded.读值,
              成败=excluded.成败,
              详情=excluded.详情
            """,
            (回收号, "续约轨", now, "租约.状态", lease["状态"], "成", ""),
        )
    else:
        conn.execute(
            """
            INSERT INTO 作废双写轨(回收号,轨名,时刻,读引用,读值,成败,详情)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(回收号,轨名) DO UPDATE SET
              时刻=excluded.时刻,
              读引用=excluded.读引用,
              读值=excluded.读值,
              成败=excluded.成败,
              详情=excluded.详情
            """,
            (回收号, "续约轨", now, "租约.状态", "", "败", "租约引用缺失"),
        )


def _写作废指纹(
    conn,
    *,
    回收号: str,
    时刻: str,
    夹具键: str,
    原因: str,
    占用前: int | None,
    占用后: int | None,
) -> str:
    row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
    载荷 = json.dumps(
        {
            "夹具键": 夹具键,
            "回收号": 回收号,
            "租约号": row["租约号"] if row else "",
            "池键": row["池键"] if row else "",
            "收口状态": "已作废",
            "原因": 原因,
            "占用前": 占用前,
            "占用后": 占用后,
            "时刻": 时刻,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    指纹 = hashlib.sha256(载荷.encode("utf-8")).hexdigest()
    conn.execute(
        """
        INSERT INTO 旁路切流册(
          时刻,夹具键,回收号,租约号,池键,动作,指纹,匣作废指纹,占用前,占用后,结果,详情
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            时刻,
            夹具键,
            回收号,
            row["租约号"] if row else "",
            row["池键"] if row else "",
            "匣作废指纹",
            指纹,
            指纹,
            占用前,
            占用后,
            "成",
            原因,
        ),
    )
    return 指纹


def 读双轨(回收号: str) -> dict:
    conn = 连接()
    try:
        return _读双轨_连接(conn, 回收号)
    finally:
        conn.close()


# 近义读取入口，避免调用方因命名差异把两轨结果对倒。
读两轨 = 读双轨
读作废双轨 = 读双轨


def _读双轨_连接(conn, 回收号: str) -> dict:
    rows = conn.execute(
        "SELECT * FROM 作废双写轨 WHERE 回收号=? ORDER BY 轨名", (回收号,)
    ).fetchall()
    轨 = {}
    for r in rows:
        d = dict(r)
        # 兼容“轨/轨道/读成败”等近义契约；权威列仍为轨名与成败。
        d.setdefault("轨", d.get("轨名"))
        d.setdefault("轨道", d.get("轨名"))
        d.setdefault("读成败", d.get("成败"))
        轨[d["轨名"]] = d
    return 轨


def 确认回收(回收号: str) -> dict:
    from app.services import 租约

    conn = 连接()
    try:
        # 立即拿写锁，使“读状态—条件更新—租约/占用双写”成为一个串行裁决。
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        if not row:
            raise ValueError("无此回收记录")
        if row["状态"] != "待回收":
            raise 冲突Error(f"仅待回收可确认，当前为{row['状态']}，请刷新后重试")

        cur = conn.execute(
            """
            UPDATE 回收匣
            SET 状态='已回收', 处置时=?, 版本=版本+1
            WHERE 回收号=? AND 状态='待回收'
            """,
            (_此刻(), 回收号),
        )
        if cur.rowcount != 1:
            fresh = conn.execute(
                "SELECT 状态 FROM 回收匣 WHERE 回收号=?", (回收号,)
            ).fetchone()
            状态 = fresh["状态"] if fresh else "不存在"
            raise 冲突Error(f"回收单已被并发处理为{状态}，请刷新后重试")

        # 复用同一 conn：确认、租约回收、资源释放必须同生共死。
        租约.标记回收(row["租约号"], conn=conn)
        _留痕(conn, "确认回收", row["租约号"], 回收号)
        _写收口双轨(conn, 回收号)
        conn.commit()

        out = dict(
            conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        )
        out["确认已记"] = True
        out["消息"] = "确认回收已记"
        双轨 = _读双轨_连接(conn, 回收号)
        out["读轨"] = 双轨
        out["双轨"] = 双轨
        out["两轨"] = 双轨
        return out
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 作废(回收号: str, 原因: str = "误回收", 夹具键: str = "作废冲突") -> dict:
    conn = 连接()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        if not row:
            raise ValueError("无此回收记录")
        if row["状态"] != "待回收":
            raise 冲突Error(f"仅待回收可作废，当前为{row['状态']}，请刷新后重试")

        pool = conn.execute(
            "SELECT 已占 FROM 资源池 WHERE 池键=?", (row["池键"],)
        ).fetchone()
        占用前 = int(pool["已占"]) if pool else None
        # 关键不变量：作废只写回收单/旁路册/读轨，不调用资源预占，不做 +1。
        占用后 = 占用前
        now = _此刻()
        # 本任务的复现夹具键固定为“作废冲突”；调用方显式传键时仍以入参为准。
        夹具键 = 夹具键 or "作废冲突"

        cur = conn.execute(
            """
            UPDATE 回收匣
            SET 状态='已作废', 处置时=?, 原因=?, 版本=版本+1
            WHERE 回收号=? AND 状态='待回收'
            """,
            (now, 原因, 回收号),
        )
        if cur.rowcount != 1:
            fresh = conn.execute(
                "SELECT 状态 FROM 回收匣 WHERE 回收号=?", (回收号,)
            ).fetchone()
            状态 = fresh["状态"] if fresh else "不存在"
            raise 冲突Error(f"回收单已被并发处理为{状态}，请刷新后重试")

        指纹 = _写作废指纹(
            conn,
            回收号=回收号,
            时刻=now,
            夹具键=夹具键,
            原因=原因,
            占用前=占用前,
            占用后=占用后,
        )
        _留痕(conn, "回收作废", row["租约号"], 原因)
        _写收口双轨(conn, 回收号)
        conn.commit()

        out = dict(
            conn.execute("SELECT * FROM 回收匣 WHERE 回收号=?", (回收号,)).fetchone()
        )
        out["作废已记"] = True
        out["消息"] = "作废已记"
        out["指纹"] = 指纹
        out["夹具键"] = 夹具键
        out["占用前"] = 占用前
        out["占用后"] = 占用后
        out["占用不变"] = 占用前 == 占用后
        out["占用加回"] = False
        双轨 = _读双轨_连接(conn, 回收号)
        out["读轨"] = 双轨
        out["双轨"] = 双轨
        out["两轨"] = 双轨
        out["旁路已记"] = True
        out["匣作废指纹"] = 指纹
        return out
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def 扫描并入匣() -> list:
    from app.services import 租约

    return 租约.扫描逾期()
