# -*- coding: utf-8 -*-
"""test_单环绿 —— 收口顺序第二棒：单环正例再绿。

消费料袋 ring_mutex_one/：
- 料单.json 的甲乙正例经拆开的建环入口走通；
- 互斥行样张.csv 三行非空、按节点号倒序、证号前缀「环斥」；
- 缓核对吐节点号/活环数/互斥有无/核对点四字段；
- 页上活环数与缓环仓行数同源（同一 SQL 账本，禁本地加减）；
- 环斥号点进缓核对四字段；互斥行按节点号过滤且可下载。
"""
import csv
import json

from app.modules import 双环互斥闸 as 闸

料袋 = 闸.料袋目录("ring_mutex_one")


def test_料袋与样张三行倒序非空():
    assert 料袋 is not None, "缺少料袋目录 ring_mutex_one/"
    料单 = json.loads((料袋 / "料单.json").read_text(encoding="utf-8"))
    assert 料单["料袋"] == "ring_mutex_one"

    with (料袋 / "互斥行样张.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 3, f"样张须三行，实际 {len(rows)}"
    必非空 = ["证号", "节点号", "环号", "票号", "入口", "态", "建时", "闭时"]
    for r in rows:
        for k in 必非空:
            assert str(r.get(k, "")).strip(), f"样张字段空：{k} / {r}"
        assert r["证号"].startswith("环斥")
    节点序 = [r["节点号"] for r in rows]
    assert 节点序 == sorted(节点序, reverse=True), f"样张须按节点号倒序：{节点序}"
    assert 节点序[0] == "节甲" and 节点序[-1] == "节乙"


def test_料单甲乙正例经拆开入口全绿(环客户端):
    assert 料袋 is not None
    料单 = json.loads((料袋 / "料单.json").read_text(encoding="utf-8"))
    环客户端.post("/api/互斥清台", json={})

    for 例 in 料单["正例"]:
        r = 环客户端.post(例["入口"], json={"票号": 例["票号"]})
        assert r.status_code == 200, r.text
        b = r.json()
        assert b["ok"] is True, b
        assert b["节点号"] == 例["节点号"]
        assert b["证号"].startswith(例["证号前缀"])

        k = 环客户端.get("/api/缓核对", params={"节点号": 例["节点号"]}).json()
        assert (k["节点号"], k["活环数"], k["互斥有无"], k["核对点"]) == (
            例["节点号"], 例["期望活环数"], 例["期望互斥有无"], 例["期望核对点"]
        )


def test_节甲单环四字段与缓环仓同源(环客户端):
    环客户端.post("/api/互斥清台", json={})
    r = 环客户端.post("/api/甲/建环", json={"票号": "one-甲-001"})
    b = r.json()
    assert b["ok"] is True
    证号 = b["证号"]

    k = 环客户端.get("/api/缓核对", params={"节点号": "节甲"}).json()
    for 字段 in ("节点号", "活环数", "互斥有无", "核对点"):
        assert 字段 in k, f"缓核对缺四字段之 {字段}"
    assert k["节点号"] == "节甲"
    assert k["活环数"] == 1
    assert k["互斥有无"] == "有"
    assert k["核对点"] == "通过"

    # 同源：活环数必须等于缓环仓列表里同节点、环斥键的行数（前端只许取数不许加减）
    仓行 = 环客户端.get("/api/列表/缓环仓").json()
    同源活环 = [
        x for x in 仓行 if x["节点号"] == "节甲" and x.get("建键") == 闸.键_正环
    ]
    assert len(同源活环) == k["活环数"] == 1
    assert 同源活环[0]["环号"] == b["环号"]

    # 边节点占用计数一次改齐
    节点行 = [x for x in 环客户端.get("/api/列表/边节点").json() if x["节点号"] == "节甲"][0]
    assert 节点行["活环数"] == 1
    assert 节点行["建环可"] == 1


def test_环斥号点进缓核对四字段(环客户端):
    环客户端.post("/api/互斥清台", json={})
    证号 = 环客户端.post("/api/甲/建环", json={"票号": "one-点进-001"}).json()["证号"]

    k = 环客户端.get(
        "/api/缓核对", params={"节点号": "节甲", "证号": 证号}
    ).json()
    assert k["点中证号"] == 证号
    assert k["点中"]["证号"] == 证号
    assert k["点中"]["节点号"] == "节甲"
    assert (k["活环数"], k["互斥有无"], k["核对点"]) == (1, "有", "通过")

    d = 环客户端.get(f"/api/互斥证/详情/{证号}").json()
    assert d["证号"] == 证号 and d["缓核对"]["核对点"] == "通过"


def test_互斥行按节点号过滤可下载且倒序(环客户端):
    环客户端.post("/api/互斥清台", json={})
    环客户端.post("/api/甲/建环", json={"票号": "one-下载-甲1"})
    环客户端.post("/api/甲/建环", json={"票号": "one-下载-甲2"})  # 必败，不增证
    环客户端.post("/api/乙/建环", json={"票号": "one-下载-乙1"})

    甲 = 环客户端.get("/api/互斥证", params={"节点号": "节甲"}).json()
    乙 = 环客户端.get("/api/互斥证", params={"节点号": "节乙"}).json()
    全 = 环客户端.get("/api/互斥证").json()
    assert len(甲) == 1 and len(乙) == 1 and len(全) == 2
    assert all(x["节点号"] == "节甲" for x in 甲)
    assert [x["节点号"] for x in 全] == sorted([x["节点号"] for x in 全], reverse=True)

    r = 环客户端.get("/api/互斥证/下载", params={"节点号": "节甲"})
    assert r.status_code == 200
    cd = r.headers["content-disposition"]
    assert "attachment" in cd and "filename*=UTF-8''" in cd
    assert "%E8%8A%82%E7%94%B2" in cd  # 「节甲」的百分号编码
    text = r.content.decode("utf-8-sig")
    rows = list(csv.DictReader(text.splitlines()))
    assert len(rows) == 1 and rows[0]["节点号"] == "节甲"
    assert rows[0]["证号"].startswith("环斥")

    r全 = 环客户端.get("/api/互斥证/下载")
    rows全 = list(csv.DictReader(r全.content.decode("utf-8-sig").splitlines()))
    assert [x["节点号"] for x in rows全] == ["节甲", "节乙"]
