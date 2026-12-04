# -*- coding: utf-8 -*-
"""test_半截建环禁双真 —— 收口顺序第三棒：半截建环禁双真，另文件单独绿。

消费料袋 ring_mutex_torn/：
- 先立一只正常单环（建键=环斥）作为建前水位；
- 按料单栽种半截残环（建键=半截：缓环仓环行在、环斥证空、占用计数虚高）；
- 清前缓核对必须红；
- 拉起清残（HTTP 接口 + 启动 seed 两条路径）后残环真删入账，
  活环数回建前水位，占用计数按仓重算，且绝不给残环补证（禁假双真）；
- 正常单环与半截残环分键，互不冒充。
"""
import json

from app.db import 连接
from app.modules import 双环互斥闸 as 闸

料袋 = 闸.料袋目录("ring_mutex_torn")


def test_torn料袋齐备可加载():
    assert 料袋 is not None, "缺少料袋目录 ring_mutex_torn/"
    单 = json.loads((料袋 / "料单.json").read_text(encoding="utf-8"))
    assert 单["料袋"] == "ring_mutex_torn"
    assert (料袋 / "残料.sql").exists()
    assert 单["期望"]["禁伪造证"] is True


def test_半截残留拉起清残_活环数回水位且不造证(环库, 环客户端):
    assert 料袋 is not None
    单 = json.loads((料袋 / "料单.json").read_text(encoding="utf-8"))
    正 = 单["建前正常环"]
    残 = 单["残环"]

    # 建前：一只正常单环，水位 = 1
    r = 环客户端.post(
        "/api/甲/建环",
        json={"票号": 正["票号"], "环号": 正["环号"]},
    )
    assert r.status_code == 200 and r.json()["ok"] is True
    c = 连接()
    try:
        水位 = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 节点号='节甲'"
        ).fetchone()[0]
        assert 水位 == 1
        正键 = c.execute(
            "SELECT 建键 FROM 缓环仓 WHERE 环号=?", (正["环号"],)
        ).fetchone()[0]
        assert 正键 == 闸.键_正环  # 正常单环分键
        # 按料单栽半截残环：环行已写、证账未写、占用虚高
        c.execute(
            "INSERT INTO 缓环仓(环号,节点号,容量,已用,头序,尾序,建时,建键) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (残["环号"], 残["节点号"], 残["容量"], 残["已用"],
             残["头序"], 残["尾序"], 闸.现在(), 残["建键"]),
        )
        c.execute(
            "UPDATE 边节点 SET 活环数=? WHERE 节点号='节甲'", (单["虚占计数"],)
        )
        c.commit()
    finally:
        c.close()

    # 清前：四字段视图转红，认得半截
    k0 = 环客户端.get("/api/缓核对", params={"节点号": "节甲"}).json()
    assert k0["核对点"] == 单["期望"]["清前核对点"] == "红"
    assert k0["错码"] == 单["期望"]["清前错码"] == "双环互斥"
    for 因 in 单["期望"]["清前红因必含"]:
        assert 因 in k0["红因"], k0["红因"]
    assert k0["半截残留"] is True
    assert 残["环号"] in k0["半截环号"]
    assert k0["活环数"] == 1  # 残环键=半截，不计入活环

    # 拉起清残
    rc = 环客户端.post("/api/互斥闸/拉起清残", json={})
    assert rc.status_code == 200
    body = rc.json()
    assert body["清残数"] == 1
    assert body["清残"][0]["环号"] == 残["环号"]
    assert body["清残"][0]["节点号"] == "节甲"

    # 清后：回建前水位、核对通过
    k1 = 环客户端.get("/api/缓核对", params={"节点号": "节甲"}).json()
    assert k1["核对点"] == "通过"
    assert k1["活环数"] == 单["期望"]["清理后活环数"] == 1
    assert k1["互斥有无"] == "有"
    assert k1["半截残留"] is False

    c = 连接()
    try:
        仓行 = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 节点号='节甲'"
        ).fetchone()[0]
        残行 = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 环号=?", (残["环号"],)
        ).fetchone()[0]
        账行 = c.execute("SELECT COUNT(*) FROM 环斥清残账").fetchone()[0]
        活证 = c.execute(
            "SELECT COUNT(*) FROM 环斥证 WHERE 节点号='节甲' AND 态='活'"
        ).fetchone()[0]
        节点占 = c.execute(
            "SELECT 活环数 FROM 边节点 WHERE 节点号='节甲'"
        ).fetchone()[0]
        残证 = c.execute(
            "SELECT COUNT(*) FROM 环斥证 WHERE 环号=?", (残["环号"],)
        ).fetchone()[0]
        幸存正环 = c.execute(
            "SELECT 建键 FROM 缓环仓 WHERE 环号=?", (正["环号"],)
        ).fetchone()
        清残账行 = c.execute(
            "SELECT 键, 因 FROM 环斥清残账 WHERE 环号=?", (残["环号"],)
        ).fetchone()
    finally:
        c.close()

    assert 仓行 == 水位 == 1
    assert 残行 == 0                      # 残环真删，不是改个态挂着
    assert 账行 == 1                      # 清残入专账，旁听可查
    assert 活证 == 1                      # 正常单环的环斥证仍在
    assert 节点占 == 1                    # 占用计数按缓环仓重算回水位
    assert 残证 == 0                      # 禁假双真：绝不补造环斥证
    assert 幸存正环 is not None and 幸存正环["建键"] == 闸.键_正环
    assert 清残账行 is not None and 清残账行["键"] == 闸.键_半截


def test_启动拉起时自动清半截残留(环库):
    """模拟上次进程崩溃留下残环：再次初始化库（拉起）即清。"""
    c = 连接()
    try:
        闸.建环(c, "节甲", 票号="torn-启动-正", 环号="环-节甲-启动正常")
        c.execute(
            "INSERT INTO 缓环仓(环号,节点号,容量,已用,头序,尾序,建时,建键) "
            "VALUES('环-节甲-启动残','节甲',8,0,0,0,?,?)",
            (闸.现在(), 闸.键_半截),
        )
        c.execute("UPDATE 边节点 SET 活环数=2 WHERE 节点号='节甲'")
        c.commit()
    finally:
        c.close()

    from app import seed
    seed.初始化库()  # 拉起：内部调用 双环互斥闸.初始化 → 拉起清残

    c = 连接()
    try:
        残行 = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 环号='环-节甲-启动残'"
        ).fetchone()[0]
        仓行 = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 节点号='节甲'"
        ).fetchone()[0]
        占 = c.execute("SELECT 活环数 FROM 边节点 WHERE 节点号='节甲'").fetchone()[0]
        核 = 闸.缓核对节点(c, "节甲")
    finally:
        c.close()
    assert 残行 == 0
    assert 仓行 == 1
    assert 占 == 1
    assert 核["核对点"] == "通过"


def test_清残幂等_无残时不增账(环客户端):
    环客户端.post("/api/互斥清台", json={})
    r1 = 环客户端.post("/api/互斥闸/拉起清残", json={})
    assert r1.json()["清残数"] == 0
    r2 = 环客户端.post("/api/互斥闸/拉起清残", json={})
    assert r2.json()["清残数"] == 0
