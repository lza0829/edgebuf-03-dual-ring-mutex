#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""甲乙建环对撞（edgebuf 03 双环互斥闸 · 现场对撞脚本）。

做什么：
  1. 清互斥场；
  2. 真双线程 + Barrier 对齐，同时走「节甲」建环入口抢同一节点 —— 只许一胜，
     败方回包固定错码「双环互斥」与固定互斥落败文案；
  3. 拆分开的「节乙」入口建邻节点环，验证邻节点票串不进节甲、甲停建前水位；
  4. 连点两次（同票幂等 / 顺序新票）单列说明，绝不冒充双线程对撞；
  5. 互斥行按节点号过滤下载（CSV）；
  6. 半截建环残环栽种 → 拉起清残 → 活环数回建前水位（禁假双真）。

连真实服务（Docker / 已起的 uvicorn）：
  python scripts/甲乙建环对撞.py --base http://127.0.0.1:12800
不通时本脚本会在进程内用 uvicorn 临时起服务（需装好 backend/requirements.txt）。

退出码：全部断言通过 0，否则 1。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

错码 = "双环互斥"
落败片段 = "互斥落败"


class 报告:
    def __init__(self):
        self.项: list[tuple[str, bool, str]] = []

    def 记(self, 名: str, ok: bool, 详情: str = "") -> bool:
        self.项.append((名, bool(ok), 详情))
        print(f"[{'✓ 红闸守住' if ok else '✗ 异常'}] {名}" + (f" —— {详情}" if 详情 else ""))
        return ok

    def 汇总(self) -> int:
        过 = sum(1 for _, ok, _ in self.项 if ok)
        print("\n================ 甲乙建环对撞报告 ================")
        for 名, ok, 详情 in self.项:
            print(f"  {'PASS' if ok else 'FAIL'}  {名}" + (f"｜{详情}" if 详情 and not ok else ""))
        print(f"合计 {过}/{len(self.项)} 通过")
        return 0 if 过 == len(self.项) else 1


def _url(base: str, path: str, params: dict | None = None) -> str:
    净 = urllib.parse.quote(path, safe="/")
    u = base.rstrip("/") + 净
    if params:
        u += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    return u


def 调用(base: str, path: str, method: str = "GET", body: dict | None = None,
        params: dict | None = None, timeout: float = 20.0):
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(_url(base, path, params), data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8")
            try:
                d = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                d = {"raw": raw}
            return r.status, d
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            d = {"raw": raw}
        return e.code, d


def 探活(base: str) -> bool:
    try:
        st, _ = 调用(base, "/api/情览", timeout=3)
        return st == 200
    except Exception:
        return False


def 起进程内服务():
    数据目录 = Path(tempfile.mkdtemp(prefix="edgebuf-对撞-"))
    os.environ["数据目录"] = str(数据目录)
    try:
        import uvicorn  # noqa: F401
        from app.main import app
    except Exception as e:  # 依赖缺失
        print(f"[启动失败] 进程内起服务需要 backend 依赖：{e}")
        print("请先：/workspace/.venv-edgebuf/bin/pip install -r backend/requirements.txt")
        print("或用 docker compose up 后加 --base http://127.0.0.1:12800 重跑。")
        return None, None, 数据目录

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, name="对撞脚本-内嵌服务", daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(150):
        if 探活(base):
            break
        if not t.is_alive():
            return None, None, 数据目录
        time.sleep(0.1)
    else:
        return None, None, 数据目录
    print(f"[内嵌服务] {base}（临时数据目录 {数据目录}）")
    return base, server, 数据目录


def 跑对撞(base: str, node: str, rep: 报告) -> None:
    ts = time.strftime("%Y%m%d%H%M%S")

    st, 情 = 调用(base, "/api/情览")
    rep.记("服务可达 /api/情览", st == 200, f"status={st}")

    # 0) 清互斥场，保证对撞从空场开始
    st, d = 调用(base, "/api/互斥清台", "POST", {"节点号": node})
    rep.记("互斥清台", st == 200 and d is not None, f"status={st}")

    # 1) 真双线程同时点同一节点的建环入口
    栏 = threading.Barrier(2, timeout=15)
    outcomes: list[tuple[str, int, dict]] = []
    锁 = threading.Lock()

    def 工人(路: str, 票: str):
        栏.wait()  # 两路对齐后再发，逼出真实竞态
        st, d = 调用(base, f"/api/建环/{node}", "POST", {"票号": 票})
        with 锁:
            outcomes.append((路, st, d if isinstance(d, dict) else {"raw": str(d)}))

    票一 = f"duizhuang-{node}-{ts}-路一"
    票二 = f"duizhuang-{node}-{ts}-路二"
    t1 = threading.Thread(target=工人, args=("路一", 票一), name="对撞-路一")
    t2 = threading.Thread(target=工人, args=("路二", 票二), name="对撞-路二")
    t0 = time.time()
    t1.start(); t2.start(); t1.join(25); t2.join(25)
    耗时 = time.time() - t0

    rep.记("真双线程并发返回两路结果", len(outcomes) == 2 and not t1.is_alive() and not t2.is_alive(),
          f"耗时 {耗时:.2f}s")

    胜 = [o for o in outcomes if o[2].get("ok") is True]
    败 = [o for o in outcomes if o[2].get("ok") is False or o[1] >= 400]
    rep.记("真双线程对撞只许一胜", len(胜) == 1,
          "；".join(f"{路}:ok={d.get('ok')},证={d.get('证号')}" for 路, _, d in outcomes))
    rep.记("败方恰为一路且回固定错码", len(败) == 1 and 败[0][2].get("错码") == 错码,
          f"败方回包={败[0][2] if 败 else '无'}")
    if 败:
        文案 = 败[0][2].get("文案", "")
        rep.记("败方回包固定互斥落败文案", 落败片段 in 文案 and 错码 in 文案, 文案)
        print(f"    败方文案：{文案}")
    if 胜:
        证号 = 胜[0][2].get("证号", "")
        rep.记("胜方环斥证号前缀「环斥」", str(证号).startswith("环斥"), 证号)

    # 2) 缓核对四字段 + 证账落库
    st, k = 调用(base, "/api/缓核对", params={"节点号": node})
    四字段 = all(键 in (k or {}) for 键 in ("节点号", "活环数", "互斥有无", "核对点"))
    rep.记("缓核对吐四字段(节点号/活环数/互斥有无/核对点)", st == 200 and 四字段,
          json.dumps(k, ensure_ascii=False) if k else f"status={st}")
    rep.记("对撞后节甲核对通过且活环数=1/互斥有",
           k and k.get("核对点") == "通过" and k.get("活环数") == 1 and k.get("互斥有无") == "有",
           f"节点号={k.get('节点号')} 活环数={k.get('活环数')} 互斥有无={k.get('互斥有无')} 核对点={k.get('核对点')}")

    st, 证行 = 调用(base, "/api/互斥证", params={"节点号": node})
    活证 = [r for r in (证行 or []) if r.get("态") == "活"]
    rep.记("互斥证表同轮改齐：同节点仅一张活环斥证", st == 200 and len(活证) == 1,
          f"活证={[r.get('证号') for r in 活证]}")

    # 3) 邻节点节乙入口拆开建环，票不串、甲水位不动
    甲水位前 = (k or {}).get("活环数")
    st, y = 调用(base, "/api/乙/建环", "POST", {"票号": f"duizhuang-节乙-{ts}"})
    rep.记("节乙独立入口建环成功", st == 200 and y and y.get("ok") is True and y.get("节点号") == "节乙",
           f"status={st} body={y}")
    st, kj = 调用(base, "/api/缓核对", params={"节点号": node})
    st, ky = 调用(base, "/api/缓核对", params={"节点号": "节乙"})
    rep.记("邻节点票串切开：节甲停建前水位",
           kj and kj.get("活环数") == 甲水位前 == 1,
           f"甲前={甲水位前} 甲后={kj.get('活环数') if kj else None}")
    rep.记("节乙自有一只活环", ky and ky.get("活环数") == 1 and ky.get("互斥有无") == "有" and ky.get("核对点") == "通过",
           f"乙={ky}")
    st, 甲行 = 调用(base, "/api/互斥证", params={"节点号": node})
    st, 乙行 = 调用(base, "/api/互斥证", params={"节点号": "节乙"})
    rep.记("互斥行按节点号过滤纯净",
           甲行 and all(r["节点号"] == node for r in 甲行)
           and 乙行 and all(r["节点号"] == "节乙" for r in 乙行),
           f"甲{len(甲行 or [])}行/乙{len(乙行 or [])}行")

    # 4) 连点两次：同票幂等；顺序新票落败——这不是双线程对撞
    if 胜:
        胜票 = 胜[0][2].get("票号")
        胜证 = 胜[0][2].get("证号")
        st, again = 调用(base, f"/api/建环/{node}", "POST", {"票号": 胜票})
        rep.记("连点同票幂等返回原环斥证（不冒充新线程）",
               again and again.get("ok") is True and again.get("证号") == 胜证 and again.get("幂等") is True,
               f"同票重发={again}")
    st, 连点 = 调用(base, f"/api/建环/{node}", "POST", {"票号": f"liandian-{ts}-新票"})
    rep.记("顺序连点新票被同一互斥闸拒绝（单列，不算对撞）",
           连点 and 连点.get("ok") is False and 连点.get("错码") == 错码,
           f"回包={连点}")

    # 5) 互斥行按节点号过滤下载 CSV
    st, raw = 调用(base, "/api/互斥证/下载", params={"节点号": node})
    # 下载接口直接回 CSV 文本：调用() 已尝试 JSON 解析失败则放 raw
    csv文本 = raw.get("raw") if isinstance(raw, dict) else None
    if csv文本 is None:
        # 兜底：直接取原始文本
        try:
            with urllib.request.urlopen(_url(base, "/api/互斥证/下载", {"节点号": node}), timeout=10) as r:
                csv文本 = r.read().decode("utf-8-sig")
        except Exception as e:
            csv文本 = ""
            print(f"    下载读取失败：{e}")
    rows = list(csv.DictReader(io.StringIO(csv文本.lstrip("﻿")))) if csv文本 else []
    rep.记("互斥行按节点号过滤可下载(CSV)", st == 200 and len(rows) >= 1
           and all(r.get("节点号") == node for r in rows),
           f"CSV {len(rows)} 行；表头={list(rows[0].keys()) if rows else '无'}")

    # 全量下载须按节点号倒序
    try:
        with urllib.request.urlopen(_url(base, "/api/互斥证/下载"), timeout=10) as r:
            全csv = r.read().decode("utf-8-sig")
        全rows = list(csv.DictReader(io.StringIO(全csv.lstrip("﻿"))))
        序 = [r["节点号"] for r in 全rows]
        rep.记("全量互斥行按节点号倒序", 序 == sorted(序, reverse=True), f"顺序={序}")
    except Exception as e:
        rep.记("全量互斥行按节点号倒序", False, str(e))

    # 6) 半截建环：栽残 → 拉起清残 → 活环数回建前水位
    st, 栽 = 调用(base, "/api/互斥闸/栽残", "POST", {"节点号": node})
    栽红 = 栽 and 栽.get("核对", {}).get("核对点") == "红"
    rep.记("半截残环栽种后缓核对即红（残留双绿被认出）", st == 200 and 栽红,
           f"栽残核对={栽.get('核对') if 栽 else None}")
    st, 清 = 调用(base, "/api/互斥闸/拉起清残", "POST", {"节点号": node})
    rep.记("拉起清残清掉一枚半截残环并入清残账", st == 200 and 清 and 清.get("清残数") == 1,
           f"清残={清}")
    st, k2 = 调用(base, "/api/缓核对", params={"节点号": node})
    rep.记("半截清理后活环数回建前水位=1 且核对通过（禁假双真）",
           k2 and k2.get("核对点") == "通过" and k2.get("活环数") == 1
           and k2.get("半截残留") is False and k2.get("互斥证数") == 1,
           f"清后={k2}")


def main() -> int:
    ap = argparse.ArgumentParser(description="甲乙建环对撞：真双线程同节点互斥 + 邻节点票串切开")
    ap.add_argument("--base", default=os.environ.get("EDGEBUF_BASE", "http://127.0.0.1:12800"))
    ap.add_argument("--node", default="节甲")
    ap.add_argument("--no-boot", action="store_true", help="连不上 base 时不进程内起服务")
    args = ap.parse_args()

    rep = 报告()
    base, server, 数据目录 = args.base, None, None
    if not 探活(base):
        print(f"[探测] {base} 不可达。")
        if args.no_boot:
            print("请先启动服务：docker compose up --build  或  uvicorn app.main:app --port 12800")
            return 3
        base, server, 数据目录 = 起进程内服务()
        if base is None:
            return 3
    else:
        print(f"[连接] 使用在跑服务 {base}")

    try:
        跑对撞(base, args.node, rep)
    finally:
        if server is not None:
            server.should_exit = True
            time.sleep(0.5)
            print(f"[内嵌服务已停] 临时数据目录：{数据目录}")
    return rep.汇总()


if __name__ == "__main__":
    raise SystemExit(main())
