from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.db import 连接
from app.modules import 边缓栈, 双环互斥闸 as 互斥闸

api = APIRouter()


class 灌入体(BaseModel):
    条数: int = Field(default=3, ge=1, le=16)
    环号: str = "环-节甲"


class 水位体(BaseModel):
    环号: str = "环-节甲"
    到序: int | None = None


class 溢策体(BaseModel):
    策略: str
    环号: str = "环-节甲"


class 窗体(BaseModel):
    环号: str = "环-节甲"
    窗号: str = ""


class 建环体(BaseModel):
    票号: str | None = None
    环号: str | None = None
    容量: int = Field(default=8, ge=1, le=64)


class 建环请求体(建环体):
    节点号: str = "节甲"


class 节点体(BaseModel):
    节点号: str | None = None


class 对撞体(BaseModel):
    节点号: str = "节甲"
    票号甲: str | None = None
    票号乙: str | None = None


def _run(fn, *a, **k):
    c = 连接()
    try:
        return fn(c, *a, **k)
    except 边缓栈.边缓异常 as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    finally:
        c.close()


def _建环回包(节点号: str, body: 建环体 | None, 入口: str) -> dict:
    """建环路由：败方按底座『压满溢弃』同款约定回 200 + ok:false + 固定错码文案。"""
    c = 连接()
    try:
        return 互斥闸.建环(
            c,
            节点号,
            票号=body.票号 if body else None,
            环号=body.环号 if body else None,
            容量=body.容量 if body else 8,
            入口=入口,
        )
    except 互斥闸.互斥落败 as e:
        return {
            "ok": False,
            "胜": False,
            "错码": e.错码,
            "文案": e.文案,
            "detail": e.文案,
            "节点号": e.节点号,
            "活证号": e.活证号,
        }
    except 互斥闸.互斥闸异常 as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    finally:
        c.close()


@api.get("/api/情览")
def 情览():
    return _run(边缓栈.情览)


@api.post("/api/清场归零")
def 清场归零():
    c = 连接()
    try:
        r = 边缓栈.清场归零(c)
        # 主链清场后，互斥场一并改齐：建互斥表/迁移、预置可建环、清空环斥场。
        互斥闸.初始化(c)
        互斥闸.清台(c)
        return r
    except 边缓栈.边缓异常 as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    finally:
        c.close()


@api.post("/api/灌一撮帧")
def 灌一撮帧(body: 灌入体):
    return _run(边缓栈.灌一撮帧, body.条数, body.环号)


@api.post("/api/钉确认水位")
def 钉确认水位(body: 水位体):
    return _run(边缓栈.钉确认水位, body.环号, body.到序)


@api.post("/api/改溢策")
def 改溢策(body: 溢策体):
    return _run(边缓栈.改溢策, body.策略, body.环号)


@api.post("/api/压满溢弃")
def 压满溢弃(body: 窗体):
    return _run(边缓栈.压满溢弃, body.环号)


@api.post("/api/开补传窗")
def 开补传窗(body: 窗体):
    return _run(边缓栈.开补传窗, body.环号)


@api.post("/api/冲补一截")
def 冲补一截(body: 窗体):
    return _run(边缓栈.冲补一截, body.窗号, body.环号)


@api.post("/api/半截清缓")
def 半截清缓(body: 窗体):
    return _run(边缓栈.半截清缓, body.环号)


@api.get("/api/缓核对")
def 缓核对(节点号: str | None = None, 证号: str | None = None, 环号: str | None = None):
    if 节点号:
        # 双环互斥闸四字段视图：节点号 / 活环数 / 互斥有无 / 核对点。
        return _run(互斥闸.缓核对节点, 节点号, 证号)
    return _run(边缓栈.缓核对, 环号 or "环-节甲")


@api.get("/api/列表/{name}")
def 列表(name: str):
    return _run(边缓栈.列表, name)


# —— 双环互斥闸：甲乙建环入口拆开 ——


@api.post("/api/建环/{node}")
def 建环节点(node: str, body: 建环体 | None = None):
    return _建环回包(node, body, f"/api/建环/{node}")


@api.post("/api/甲/建环")
def 建环甲(body: 建环体 | None = None):
    return _建环回包("节甲", body, "/api/甲/建环")


@api.post("/api/乙/建环")
def 建环乙(body: 建环体 | None = None):
    return _建环回包("节乙", body, "/api/乙/建环")


@api.post("/api/建环")
def 建环通用(body: 建环请求体):
    return _建环回包(body.节点号, body, "/api/建环")


@api.post("/api/互斥清台")
def 互斥清台(body: 节点体 | None = None):
    return _run(互斥闸.清台, body.节点号 if body else None)


@api.get("/api/互斥证")
def 互斥证列表(节点号: str | None = None):
    return _run(互斥闸.列表互斥证, 节点号)


@api.get("/api/互斥证/下载")
def 互斥证下载(节点号: str | None = None):
    c = 连接()
    try:
        文件名, 文本 = 互斥闸.导出互斥证CSV(c, 节点号)
    finally:
        c.close()
    return Response(
        content=文本,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(文件名)}"},
    )


@api.get("/api/互斥证/详情/{cert}")
def 互斥证详情(cert: str):
    return _run(互斥闸.证详情, cert)


@api.post("/api/双环对撞")
def 双环对撞(body: 对撞体 | None = None):
    b = body or 对撞体()
    return 互斥闸.对撞现场(
        连接, 节点号=b.节点号, 票号甲=b.票号甲, 票号乙=b.票号乙
    )


@api.post("/api/甲乙对撞")
def 甲乙对撞(body: 对撞体 | None = None):
    return 双环对撞(body)


@api.post("/api/互斥闸/栽残")
def 栽半截残环(body: 节点体 | None = None):
    节点 = body.节点号 if body and body.节点号 else "节甲"
    return _run(互斥闸.栽半截残环, 节点)


@api.post("/api/互斥闸/拉起清残")
def 拉起清残(body: 节点体 | None = None):
    return _run(互斥闸.拉起清残, body.节点号 if body else None)
