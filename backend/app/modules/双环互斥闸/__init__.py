"""双环互斥闸（edgebuf 03）。

钉法只许一条线：**环斥证专账流水当家**——
``环斥证`` 表上对 ``(节点号) WHERE 态='活'`` 建部分唯一索引，
真双线程抢同节点建环时由 SQLite 唯一约束当场裁决，只许一胜。

同一次建环事务里一次改齐三处：

1. ``环斥证`` 写环斥证（证号前缀 ``环斥``）——互斥专账；
2. ``缓环仓`` 写活环行（``建键='环斥'``，与正常单环/半截残环分键）——活环数同源账本；
3. ``边节点.活环数`` 写节点占用计数——占用位镜像。

缓核对按「证账 / 缓环仓 / 边节点占用」三方对账：
双活证、有环无证（互斥流水翻空）、有证无环、半截残留、占用计数不符，
一律核对点转红，错码固定为 ``双环互斥``。

范围只在**同一节点的双环**；跨节点串缓、邻环借容不在本闸料词内。
"""
from __future__ import annotations

import csv
import io
import sqlite3
import threading
import uuid
from pathlib import Path

from app.modules.边缓栈 import 边缓异常, 现在, 新号

# —— 固定料词（败方回包/测试/脚本共用，不许各处另造文案）——
错码 = "双环互斥"
证号前缀 = "环斥"
落败文案 = "互斥落败：同一节点同一时刻只许一只活环，环斥证已占，双环互斥。"

# 缓环仓.建键 分键：主链=底座预置环；环斥=本闸正常单环；半截=半截建环残留
键_主链 = "主链"
键_正环 = "环斥"
键_半截 = "半截"

互斥列 = ["证号", "节点号", "环号", "票号", "入口", "态", "建时", "闭时"]


class 互斥闸异常(边缓异常):
    """双环互斥闸业务异常，带固定错码。"""

    def __init__(self, 消息: str, 错码值: str = 错码):
        super().__init__(消息)
        self.错码 = 错码值
        self.文案 = 消息


class 互斥落败(互斥闸异常):
    """同节点已有活环，本次建环败于互斥。回包文案固定。"""

    def __init__(self, 节点号: str, 活证: sqlite3.Row | dict | None = None):
        self.节点号 = 节点号
        self.活证号 = 活证["证号"] if 活证 is not None else ""
        super().__init__(落败文案, 错码)


def 料袋目录(名: str) -> Path | None:
    """定位随仓料袋（ring_mutex_one / ring_mutex_torn）。

    从本文件向上逐级找，再看当前工作目录，兼容 backend/tests、scripts、仓库根等启动位置。
    """
    候选 = [*Path(__file__).resolve().parents, Path.cwd()]
    for 基 in 候选:
        p = 基 / 名
        if p.is_dir():
            return p
    return None


def 初始化(c) -> None:
    """建互斥证表/清残账，给边节点与缓环仓补列，预置甲乙可建环，并拉起清残。"""
    from app.modules import 边缓栈

    边缓栈.初始化(c)
    c.executescript(
        """
CREATE TABLE IF NOT EXISTS 环斥证 (
  证号 TEXT PRIMARY KEY,
  节点号 TEXT NOT NULL,
  环号 TEXT NOT NULL,
  票号 TEXT NOT NULL,
  入口 TEXT NOT NULL DEFAULT '',
  态 TEXT NOT NULL DEFAULT '活',
  建时 TEXT NOT NULL,
  闭时 TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS 环斥证_节点活_uniq
  ON 环斥证(节点号) WHERE 态='活';
CREATE INDEX IF NOT EXISTS 环斥证_节点建时 ON 环斥证(节点号, 建时);
CREATE TABLE IF NOT EXISTS 环斥清残账 (
  残号 TEXT PRIMARY KEY,
  节点号 TEXT NOT NULL,
  环号 TEXT NOT NULL,
  键 TEXT NOT NULL,
  因 TEXT NOT NULL,
  清时 TEXT NOT NULL
);
"""
    )
    节点列 = {r["name"] for r in c.execute("PRAGMA table_info(边节点)").fetchall()}
    if "活环数" not in 节点列:
        c.execute("ALTER TABLE 边节点 ADD COLUMN 活环数 INTEGER NOT NULL DEFAULT 0")
    if "建环可" not in 节点列:
        c.execute("ALTER TABLE 边节点 ADD COLUMN 建环可 INTEGER NOT NULL DEFAULT 0")
    环列 = {r["name"] for r in c.execute("PRAGMA table_info(缓环仓)").fetchall()}
    if "建键" not in 环列:
        c.execute(f"ALTER TABLE 缓环仓 ADD COLUMN 建键 TEXT NOT NULL DEFAULT '{键_主链}'")

    ts = 现在()
    # 节甲预置可建环（工单点名）；节乙是拆开的邻节点入口，同样在册可建，票不串。
    for 节, 名 in (("节甲", "边缘柜甲"), ("节乙", "边缘柜乙")):
        c.execute(
            "INSERT INTO 边节点(节点号,名,态,入册时,活环数,建环可) "
            "VALUES(?,?,?,? ,0,1) "
            "ON CONFLICT(节点号) DO UPDATE SET 建环可=1",
            (节, 名, "在线", ts),
        )
    c.commit()
    # 拉起即清：上次崩溃留下的半截建环残留不许双绿挂着。
    拉起清残(c)


def _列(row, 名: str, 默认=None):
    try:
        return row[名]
    except (IndexError, KeyError):
        return 默认


def _证果(c, 证: sqlite3.Row, 幂等: bool = False) -> dict:
    return {
        "ok": True,
        "胜": True,
        "证号": 证["证号"],
        "节点号": 证["节点号"],
        "环号": 证["环号"],
        "票号": 证["票号"],
        "入口": 证["入口"],
        "建时": 证["建时"],
        "幂等": 幂等,
        "核对": 缓核对节点(c, 证["节点号"]),
    }


def 建环(
    c,
    节点号: str,
    票号: str | None = None,
    环号: str | None = None,
    容量: int = 8,
    入口: str = "",
) -> dict:
    """同一节点建一只活环；同节点已有活环则败并闭本次尝试。

    真并发下的最终裁决在 ``环斥证_节点活_uniq`` 部分唯一索引。
    同票号重试按幂等返回原证——连点同一票不得冒充第二条线程。
    """
    节 = c.execute("SELECT * FROM 边节点 WHERE 节点号=?", (节点号,)).fetchone()
    if 节 is None:
        raise 互斥闸异常(f"节点未入册：{节点号}", "节点未入册")
    if not _列(节, "建环可", 0):
        raise 互斥闸异常(f"节点未预置可建环：{节点号}", "未预置可建环")

    票号 = 票号 or 新号("票")
    入口 = 入口 or f"{节点号}建环入口"

    旧票 = c.execute("SELECT * FROM 环斥证 WHERE 票号=?", (票号,)).fetchone()
    if 旧票 is not None:
        return _证果(c, 旧票, 幂等=True)

    # 快路径：减少无谓竞态；硬保证仍靠唯一索引。
    活 = c.execute(
        "SELECT * FROM 环斥证 WHERE 节点号=? AND 态='活'", (节点号,)
    ).fetchone()
    if 活 is not None:
        raise 互斥落败(节点号, 活)

    环号 = 环号 or f"环-{节点号}-{uuid.uuid4().hex[:8]}"
    证号 = 新号(证号前缀)
    ts = 现在()
    try:
        # 1) 专账流水当家：环斥证
        c.execute(
            "INSERT INTO 环斥证(证号,节点号,环号,票号,入口,态,建时,闭时) "
            "VALUES(?,?,?,?,?,'活',?,NULL)",
            (证号, 节点号, 环号, 票号, 入口, ts),
        )
        # 2) 缓环仓同轮写活环（分键=环斥，区别于主链环与半截残环）
        c.execute(
            "INSERT INTO 缓环仓(环号,节点号,容量,已用,头序,尾序,建时,建键) "
            "VALUES(?,?,?,0,0,0,?,?)",
            (环号, 节点号, max(1, min(int(容量), 64)), ts, 键_正环),
        )
        # 3) 边节点占用计数一次改齐：以缓环仓该键行数为水位
        c.execute(
            "UPDATE 边节点 SET 活环数="
            "(SELECT COUNT(*) FROM 缓环仓 WHERE 节点号=? AND 建键=?) "
            "WHERE 节点号=?",
            (节点号, 键_正环, 节点号),
        )
        c.commit()
    except sqlite3.IntegrityError as e:
        c.rollback()
        活 = c.execute(
            "SELECT * FROM 环斥证 WHERE 节点号=? AND 态='活'", (节点号,)
        ).fetchone()
        if 活 is not None:
            raise 互斥落败(节点号, 活) from e
        raise 互斥闸异常(f"建环冲突：{e}", 错码) from e

    return _证果(c, c.execute("SELECT * FROM 环斥证 WHERE 证号=?", (证号,)).fetchone())


def 清台(c, 节点号: str | None = None) -> dict:
    """清掉互斥场（环斥证/清残账/环斥与半截键环行/占用计数），主链预置环保留。"""
    if 节点号:
        c.execute("DELETE FROM 环斥证 WHERE 节点号=?", (节点号,))
        c.execute("DELETE FROM 环斥清残账 WHERE 节点号=?", (节点号,))
        c.execute(
            f"DELETE FROM 缓环仓 WHERE 节点号=? AND 建键<>?",
            (节点号, 键_主链),
        )
        c.execute("UPDATE 边节点 SET 活环数=0 WHERE 节点号=?", (节点号,))
    else:
        c.execute("DELETE FROM 环斥证")
        c.execute("DELETE FROM 环斥清残账")
        c.execute(f"DELETE FROM 缓环仓 WHERE 建键<>?", (键_主链,))
        c.execute("UPDATE 边节点 SET 活环数=0")
    c.commit()
    return {"清台": True, "节点号": 节点号 or "全部", "核对": 缓核对节点(c, 节点号) if 节点号 else _全节点核对(c)}


def _全节点核对(c) -> list[dict]:
    return [
        缓核对节点(c, r["节点号"])
        for r in c.execute("SELECT 节点号 FROM 边节点 ORDER BY 节点号").fetchall()
    ]


def 缓核对节点(c, 节点号: str, 证号: str | None = None) -> dict:
    """缓核对四字段：节点号、活环数、互斥有无、核对点（附三方对账明细）。"""
    节 = c.execute("SELECT * FROM 边节点 WHERE 节点号=?", (节点号,)).fetchone()
    if 节 is None:
        raise 互斥闸异常(f"节点未入册：{节点号}", "节点未入册")

    活证 = c.execute(
        "SELECT * FROM 环斥证 WHERE 节点号=? AND 态='活' ORDER BY 建时, 证号",
        (节点号,),
    ).fetchall()
    正环 = c.execute(
        "SELECT * FROM 缓环仓 WHERE 节点号=? AND 建键=? ORDER BY 建时, 环号",
        (节点号, 键_正环),
    ).fetchall()
    残环 = c.execute(
        "SELECT * FROM 缓环仓 WHERE 节点号=? AND 建键=? ORDER BY 建时, 环号",
        (节点号, 键_半截),
    ).fetchall()

    证环号 = {r["环号"] for r in 活证}
    仓环号 = {r["环号"] for r in 正环}
    孤儿环 = [r["环号"] for r in 正环 if r["环号"] not in 证环号]      # 有环无证：流水翻空
    孤证 = [r["证号"] for r in 活证 if r["环号"] not in 仓环号]        # 有证无环
    双活证 = len(活证) > 1
    双环无据 = len(正环) > 1 and len(活证) == 0
    半截 = [r["环号"] for r in 残环]
    占用 = _列(节, "活环数", 0) or 0
    占用不符 = 占用 != len(正环)

    红因: list[str] = []
    if 双活证:
        红因.append("双活证")
    if 孤儿环:
        红因.append("有环无证")
    if 孤证:
        红因.append("有证无环")
    if 双环无据:
        红因.append("双环同成无互斥证")
    if 半截:
        红因.append("半截建环残留")
    if 占用不符:
        红因.append("占用计数不符")
    红 = bool(红因)

    out: dict = {
        # —— 工单点名的四字段，顺序固定 ——
        "节点号": 节点号,
        "活环数": len(正环),
        "互斥有无": "有" if 活证 else "无",
        "核对点": "红" if 红 else "通过",
        # —— 明细（环斥号点进本页时一并吐出）——
        "灯": "红" if 红 else "绿",
        "错码": 错码 if 红 else None,
        "红因": 红因,
        "互斥证数": len(活证),
        "证号": 活证[0]["证号"] if 活证 else None,
        "缓环仓行数": c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 节点号=?", (节点号,)
        ).fetchone()[0],
        "半截残留": bool(半截),
        "半截环号": 半截,
        "占用计数": 占用,
        "占用对齐": not 占用不符,
        "双活证": 双活证,
        "孤儿环": 孤儿环,
        "孤证": 孤证,
    }
    if 证号:
        点 = c.execute("SELECT * FROM 环斥证 WHERE 证号=?", (证号,)).fetchone()
        out["点中证号"] = 证号
        out["点中"] = dict(点) if 点 is not None and 点["节点号"] == 节点号 else None
    return out


def 拉起清残(c, 节点号: str | None = None) -> dict:
    """拉起巡检：把半截建环残留移入清残账并从缓环仓清除，占用计数按仓重算。

    只清 ``建键='半截'`` 的残环；绝不给残环补造环斥证（禁假双真）。
    """
    残 = c.execute(
        "SELECT * FROM 缓环仓 WHERE 建键=? ORDER BY 建时, 环号", (键_半截,)
    ).fetchall()
    if 节点号:
        残 = [r for r in 残 if r["节点号"] == 节点号]
    ts = 现在()
    清残 = []
    for r in 残:
        残号 = 新号("环残清")
        c.execute(
            "INSERT INTO 环斥清残账(残号,节点号,环号,键,因,清时) VALUES(?,?,?,?,?,?)",
            (残号, r["节点号"], r["环号"], 键_半截,
             "半截建环残留：缓环仓环行已写而环斥证未成，拉起巡检清残，不补证", ts),
        )
        c.execute("DELETE FROM 缓环仓 WHERE 环号=?", (r["环号"],))
        清残.append({"残号": 残号, "节点号": r["节点号"], "环号": r["环号"]})

    for 节 in c.execute("SELECT 节点号 FROM 边节点").fetchall():
        n = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 节点号=? AND 建键=?",
            (节["节点号"], 键_正环),
        ).fetchone()[0]
        c.execute("UPDATE 边节点 SET 活环数=? WHERE 节点号=?", (n, 节["节点号"]))
    c.commit()
    return {
        "清残数": len(清残),
        "清残": 清残,
        "核对": _全节点核对(c),
    }


def 栽半截残环(c, 节点号: str = "节甲", 环号: str | None = None, 虚占: int | None = None) -> dict:
    """料袋/现场用：按 ring_mutex_torn 料单栽一枚半截建环残留（环行在、证账空）。"""
    节 = c.execute("SELECT * FROM 边节点 WHERE 节点号=?", (节点号,)).fetchone()
    if 节 is None:
        raise 互斥闸异常(f"节点未入册：{节点号}", "节点未入册")
    环号 = 环号 or f"环-{节点号}-半截-{uuid.uuid4().hex[:6]}"
    ts = 现在()
    c.execute(
        "INSERT INTO 缓环仓(环号,节点号,容量,已用,头序,尾序,建时,建键) "
        "VALUES(?,?,8,0,0,0,?,?)",
        (环号, 节点号, ts, 键_半截),
    )
    if 虚占 is None:
        # 模拟占用位也被写过：计数按全部仓行虚高（含残环）
        c.execute(
            "UPDATE 边节点 SET 活环数=(SELECT COUNT(*) FROM 缓环仓 WHERE 节点号=?) "
            "WHERE 节点号=?",
            (节点号, 节点号),
        )
    else:
        c.execute("UPDATE 边节点 SET 活环数=? WHERE 节点号=?", (int(虚占), 节点号))
    c.commit()
    return {"栽残": True, "节点号": 节点号, "环号": 环号, "核对": 缓核对节点(c, 节点号)}


def 列表互斥证(c, 节点号: str | None = None) -> list[dict]:
    """互斥行；可按节点号过滤；默认按节点号倒序（SQLite BINARY 序，节甲>节乙）。"""
    if 节点号:
        rows = c.execute(
            "SELECT * FROM 环斥证 WHERE 节点号=? "
            "ORDER BY 节点号 DESC, 建时 DESC, 证号 DESC",
            (节点号,),
        ).fetchall()
    else:
        rows = c.execute(
            "SELECT * FROM 环斥证 ORDER BY 节点号 DESC, 建时 DESC, 证号 DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def 证详情(c, 证号: str) -> dict:
    证 = c.execute("SELECT * FROM 环斥证 WHERE 证号=?", (证号,)).fetchone()
    if 证 is None:
        raise 互斥闸异常(f"环斥证不存在：{证号}", "无证")
    d = dict(证)
    d["缓核对"] = 缓核对节点(c, 证["节点号"], 证号)
    return d


def 导出互斥证CSV(c, 节点号: str | None = None) -> tuple[str, str]:
    """生成可下载 CSV（UTF-8 BOM，Excel 直开）。返回 (文件名, 文本)。"""
    rows = 列表互斥证(c, 节点号)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(互斥列)
    for r in rows:
        w.writerow([r.get(k) if r.get(k) is not None else "" for k in 互斥列])
    名 = f"环斥证_{节点号 or '全部'}.csv"
    return 名, "﻿" + buf.getvalue()


def 对撞现场(连接工厂, 节点号: str = "节甲", 票号甲: str | None = None, 票号乙: str | None = None) -> dict:
    """真双线程抢同节点建环：Barrier 对齐后两路并发，只许一胜。

    连接工厂 = app.db.连接（每线程独立 sqlite 连接，真实锁竞争）。
    邻节点（节乙）建环由调用方另走 /api/乙/建环，不在此同节点对撞内。
    """
    c0 = 连接工厂()
    try:
        初始化(c0)
        清台(c0, 节点号)
    finally:
        c0.close()

    票甲 = 票号甲 or f"对撞-{节点号}-{uuid.uuid4().hex[:8]}-路一"
    票乙 = 票号乙 or f"对撞-{节点号}-{uuid.uuid4().hex[:8]}-路二"
    栏 = threading.Barrier(2, timeout=15)
    结果: list[dict] = []
    锁 = threading.Lock()

    def 工人(路: str, 票: str) -> None:
        cc = 连接工厂()
        try:
            栏.wait()
            try:
                r = 建环(cc, 节点号, 票号=票, 入口=f"{节点号}建环入口·{路}")
                with 锁:
                    结果.append({
                        "路": 路, "票号": 票, "胜": True,
                        "证号": r["证号"], "环号": r["环号"], "幂等": r["幂等"],
                    })
            except 互斥落败 as e:
                with 锁:
                    结果.append({
                        "路": 路, "票号": 票, "胜": False,
                        "错码": e.错码, "文案": e.文案, "活证号": e.活证号,
                    })
            except Exception as e:  # 任何意外都如实带回，不许伪装成胜
                with 锁:
                    结果.append({
                        "路": 路, "票号": 票, "胜": False,
                        "错码": "异常", "文案": f"{type(e).__name__}: {e}",
                    })
        finally:
            cc.close()

    t1 = threading.Thread(target=工人, args=("路一", 票甲), name=f"对撞-{节点号}-路一")
    t2 = threading.Thread(target=工人, args=("路二", 票乙), name=f"对撞-{节点号}-路二")
    t1.start()
    t2.start()
    t1.join(25)
    t2.join(25)

    c = 连接工厂()
    try:
        核对 = 缓核对节点(c, 节点号)
        互斥行 = 列表互斥证(c, 节点号)
    finally:
        c.close()

    胜方 = next((r for r in 结果 if r.get("胜")), None)
    败方 = next((r for r in 结果 if not r.get("胜")), None)
    return {
        "节点号": 节点号,
        "并发模型": "真双线程+Barrier",
        "线程结果": 结果,
        "胜方": 胜方,
        "败方": 败方,
        "核对": 核对,
        "互斥行": 互斥行,
    }
