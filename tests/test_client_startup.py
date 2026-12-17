import asyncio
import os

os.environ.setdefault("DATABASE", "mongodb://localhost:27017/track,mongodb://localhost:27017/store")
os.environ.setdefault("API_ID", "1")
os.environ.setdefault("API_HASH", "x")
os.environ.setdefault("BOT_TOKEN", "1:x")

import pytest
from pyrogram import errors as pe

from Backend.pyrofork import clients as c


class _Storage:
    async def dc_id(self):
        return 4


class _Client:
    def __init__(self, cid):
        self.cid = cid
        self.storage = _Storage()

    async def stop(self):
        pass


@pytest.fixture
def setup(monkeypatch):
    calls = {}

    async def fake_connect(cid, tok):
        calls[cid] = calls.get(cid, 0) + 1
        if cid == 2:
            raise pe.RpcCallFail()
        if cid == 3 and calls[cid] == 1:
            raise pe.RpcCallFail()
        if cid == 4:
            raise pe.AccessTokenInvalid()
        if cid == 5:
            raise pe.FloodWait(value=3600)
        return _Client(cid)

    monkeypatch.setattr(c, "_connect_client", fake_connect)
    monkeypatch.setattr(c, "START_RETRY_DELAY", 0)
    monkeypatch.setattr(c, "StreamBot", _Client(0))
    for registry in (c.multi_clients, c.client_tokens, c.work_loads, c.client_dc_map):
        registry.clear()
    yield calls
    for registry in (c.multi_clients, c.client_tokens, c.work_loads, c.client_dc_map):
        registry.clear()


def test_initialize_skips_failed_clients(setup, monkeypatch):
    monkeypatch.setattr(c.TokenParser, "parse_from_settings", staticmethod(lambda: {i: f"t{i}" for i in range(1, 6)}))
    asyncio.run(c.initialize_clients())
    assert sorted(c.multi_clients) == [0, 1, 3]
    assert sorted(c.client_tokens) == [1, 3]
    assert setup == {1: 1, 2: 2, 3: 2, 4: 1, 5: 1}


def test_reload_skips_failed_clients_and_counts(setup, monkeypatch):
    monkeypatch.setattr(c.TokenParser, "parse_from_settings", staticmethod(lambda: {1: "t1", 2: "t2"}))
    result = asyncio.run(c.reload_multi_token_clients())
    assert result["started"] == 1
    assert result["failed"] == 1
    assert sorted(c.multi_clients) == [1]
    assert sorted(c.client_tokens) == [1]


def test_retry_delay_rules():
    assert c._retry_delay(pe.RpcCallFail()) == c.START_RETRY_DELAY
    assert c._retry_delay(pe.FloodWait(value=5)) == 6
    assert c._retry_delay(pe.FloodWait(value=3600)) is None
    assert c._retry_delay(pe.AccessTokenInvalid()) is None
    assert c._retry_delay(OSError()) == c.START_RETRY_DELAY
