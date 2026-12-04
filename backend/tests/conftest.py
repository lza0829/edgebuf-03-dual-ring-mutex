"""双环互斥闸三棒测试的共享夹具。

每个用例拿到独立临时库（monkeypatch app.db.库路径），
因此三個命名测试文件可各自单独运行，也可同进程整跑而不串库。
"""
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@pytest.fixture()
def 环库(tmp_path, monkeypatch):
    import app.db as dbmod
    库 = tmp_path / "边缓.db"
    monkeypatch.setattr(dbmod, "库路径", 库)
    import os
    os.environ["数据目录"] = str(tmp_path)
    from app.modules import 双环互斥闸 as 闸

    c = dbmod.连接()
    try:
        闸.初始化(c)
    finally:
        c.close()
    return 库


@pytest.fixture()
def 环客户端(环库):
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as client:
        yield client
