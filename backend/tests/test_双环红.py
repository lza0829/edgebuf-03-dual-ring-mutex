# -*- coding: utf-8 -*-
"""test_双环红 —— 收口顺序第一棒：双环对撞先红。

铁律：
- 真双线程（threading.Barrier 对齐）抢同一节点建环，只许一胜；
- 败方回包固定错码「双环互斥」与固定互斥落败文案；
- 双环同成又无互斥证，缓核对当场红；
- 连点两次（同票幂等 / 顺序新票）不得冒充双线程对撞；
- 邻节点（节乙）建环票串不进节甲，甲停建前水位。
"""
from app.db import 连接
from app.modules import 双环互斥闸 as 闸


def test_真双线程同节点对撞只许一胜(环库):
    rep = 闸.对撞现场(连接, 节点号="节甲", 票号甲="红-甲-路一", 票号乙="红-甲-路二")
    结果 = rep["线程结果"]

    assert len(结果) == 2, rep
    assert all("胜" in r for r in 结果), rep
    胜 = [r for r in 结果 if r["胜"]]
    败 = [r for r in 结果 if not r["胜"]]
    assert len(胜) == 1, f"真双线程对撞必须只许一胜：{rep}"
    assert len(败) == 1, f"必须有且仅有一个败方：{rep}"

    败方 = 败[0]
    assert 败方["错码"] == "双环互斥" == 闸.错码
    assert 败方["文案"] == 闸.落败文案
    assert "互斥落败" in 败方["文案"] and "双环互斥" in 败方["文案"]
    assert 胜[0]["证号"].startswith("环斥")

    c = 连接()
    try:
        活证 = c.execute(
            "SELECT * FROM 环斥证 WHERE 节点号='节甲' AND 态='活'"
        ).fetchall()
        环行 = c.execute(
            "SELECT * FROM 缓环仓 WHERE 节点号='节甲' AND 建键=?", (闸.键_正环,)
        ).fetchall()
        节点 = c.execute("SELECT * FROM 边节点 WHERE 节点号='节甲'").fetchone()
        残数 = c.execute(
            "SELECT COUNT(*) FROM 缓环仓 WHERE 节点号='节甲' AND 建键=?", (闸.键_半截,)
        ).fetchone()[0]
        总证 = c.execute(
            "SELECT COUNT(*) FROM 环斥证 WHERE 节点号='节甲'"
        ).fetchone()[0]
        核 = 闸.缓核对节点(c, "节甲")
    finally:
        c.close()

    assert len(活证) == 1
    assert len(环行) == 1
    assert 活证[0]["环号"] == 环行[0]["环号"]
    assert 节点["活环数"] == 1  # 边节点占用计数与仓同源改齐
    assert 残数 == 0            # 败方事务回滚，不留半截
    assert 总证 == 1            # 败方证插入被部分唯一索引驳回回滚
    assert 核["核对点"] == "通过"
    assert (核["节点号"], 核["活环数"], 核["互斥有无"]) == ("节甲", 1, "有")


def test_双环同成又无互斥证_核对即红(环库, 环客户端):
    c = 连接()
    try:
        ts = 闸.现在()
        for 环号 in ("环-节甲-双绿一", "环-节甲-双绿二"):
            c.execute(
                "INSERT INTO 缓环仓(环号,节点号,容量,已用,头序,尾序,建时,建键) "
                "VALUES(?,?,8,0,0,0,?,?)",
                (环号, "节甲", ts, 闸.键_正环),
            )
        c.execute("UPDATE 边节点 SET 活环数=2 WHERE 节点号='节甲'")
        c.commit()
    finally:
        c.close()

    r = 环客户端.get("/api/缓核对", params={"节点号": "节甲"})
    assert r.status_code == 200
    k = r.json()
    assert k["节点号"] == "节甲"
    assert k["核对点"] == "红"
    assert k["灯"] == "红"
    assert k["错码"] == "双环互斥"
    assert k["互斥有无"] == "无"
    assert k["活环数"] == 2
    assert "双环同成无互斥证" in k["红因"]
    assert "有环无证" in k["红因"]

    # 互斥证列表为空（互斥流水翻空）
    rows = 环客户端.get("/api/互斥证", params={"节点号": "节甲"}).json()
    assert rows == []


def test_连点两次同票幂等_顺序新票落败_不冒充双线程(环客户端):
    # 第一次点击甲入口
    r1 = 环客户端.post("/api/甲/建环", json={"票号": "连点-同票-1"})
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["ok"] is True
    assert b1["证号"].startswith("环斥")

    # 连点第二次且票号相同（前端防重复提交携带同一票）→ 幂等返回原证，不造第二环
    r2 = 环客户端.post("/api/甲/建环", json={"票号": "连点-同票-1"})
    b2 = r2.json()
    assert b2["ok"] is True
    assert b2["幂等"] is True
    assert b2["证号"] == b1["证号"]
    rows = 环客户端.get("/api/互斥证", params={"节点号": "节甲"}).json()
    assert len(rows) == 1

    # 换一张新票的顺序再点：已有活环 → 固定落败文案。
    # 注意：这是顺序请求，只证明单闸拒绝，绝不是上面的真双线程对撞证据。
    r3 = 环客户端.post("/api/甲/建环", json={"票号": "连点-新票-2"})
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["ok"] is False
    assert b3["错码"] == "双环互斥"
    assert b3["文案"] == 闸.落败文案
    assert "互斥落败" in b3["文案"]
    rows = 环客户端.get("/api/互斥证", params={"节点号": "节甲"}).json()
    assert len(rows) == 1


def test_邻节点建环票串不进_甲停建前水位(环库, 环客户端):
    rep = 闸.对撞现场(连接, "节甲", 票号甲="邻串-甲-1", 票号乙="邻串-甲-2")
    assert rep["胜方"] is not None
    assert rep["败方"]["错码"] == "双环互斥"
    甲水位 = 环客户端.get("/api/缓核对", params={"节点号": "节甲"}).json()["活环数"]
    assert 甲水位 == 1

    # 拆开的乙入口建邻节点环
    r = 环客户端.post("/api/乙/建环", json={"票号": "邻串-乙-1"})
    assert r.status_code == 200
    b = r.json()
    assert b["ok"] is True
    assert b["节点号"] == "节乙"
    assert b["证号"].startswith("环斥")

    kj = 环客户端.get("/api/缓核对", params={"节点号": "节甲"}).json()
    ky = 环客户端.get("/api/缓核对", params={"节点号": "节乙"}).json()
    assert kj["活环数"] == 甲水位 == 1  # 邻节点建环不抬甲水位
    assert kj["互斥有无"] == "有" and kj["核对点"] == "通过"
    assert ky["活环数"] == 1 and ky["互斥有无"] == "有" and ky["核对点"] == "通过"

    甲行 = 环客户端.get("/api/互斥证", params={"节点号": "节甲"}).json()
    乙行 = 环客户端.get("/api/互斥证", params={"节点号": "节乙"}).json()
    assert len(甲行) == 1 and all(x["节点号"] == "节甲" for x in 甲行)
    assert len(乙行) == 1 and all(x["节点号"] == "节乙" for x in 乙行)
    assert 甲行[0]["证号"] != 乙行[0]["证号"]

    # 按节点号过滤的下载：甲 CSV 只有节甲行
    resp = 环客户端.get("/api/互斥证/下载", params={"节点号": "节甲"})
    assert resp.status_code == 200
    assert "attachment" in resp.headers["content-disposition"]
    text = resp.content.decode("utf-8-sig")
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    assert lines[0].split(",")[0] == "证号"
    assert len(lines) == 2
    for ln in lines[1:]:
        assert "节甲" in ln and "节乙" not in ln


def test_建环路径别名按节点号拆开(环客户端):
    r = 环客户端.post("/api/建环/节甲", json={"票号": "别名-甲-1"})
    assert r.status_code == 200
    b = r.json()
    assert b["ok"] is True and b["节点号"] == "节甲"
    assert b["证号"].startswith("环斥")
    # 同节点再走路径别名 → 固定落败
    r2 = 环客户端.post("/api/建环/节甲", json={"票号": "别名-甲-2"})
    b2 = r2.json()
    assert b2["ok"] is False and b2["错码"] == "双环互斥"
    assert b2["文案"] == 闸.落败文案
    # 邻节点路径别名互不串
    r3 = 环客户端.post("/api/建环/节乙", json={"票号": "别名-乙-1"})
    b3 = r3.json()
    assert b3["ok"] is True and b3["节点号"] == "节乙"


def test_对撞路由返回一胜一败报告(环客户端):
    r = 环客户端.post("/api/双环对撞", json={"节点号": "节甲"})
    assert r.status_code == 200
    rep = r.json()
    assert rep["并发模型"] == "真双线程+Barrier"
    assert rep["胜方"] is not None
    assert rep["败方"] is not None
    assert rep["败方"]["错码"] == "双环互斥"
    assert rep["败方"]["文案"] == 闸.落败文案
    assert rep["核对"]["核对点"] == "通过"
    assert rep["核对"]["活环数"] == 1
