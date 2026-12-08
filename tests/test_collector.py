"""collector 模块单元测试：批量请求参数、响应解析与缓存（不访问网络）。"""

from __future__ import annotations

import asyncio

import pytest

from astrbot_plugin_vcpedia.collector import AssistCollector, video_target


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    def raise_for_status(self) -> None:
        return None

    async def json(self, content_type: str | None = None) -> dict:
        return self._payload


class _FakeSession:
    closed = False

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.fail = False

    def get(self, url: str, params: dict[str, str] | None = None) -> _FakeResponse:
        if self.fail:
            raise RuntimeError("network down")
        params = params or {}
        self.calls.append(dict(params))
        videos: dict[str, dict] = {}
        if "aid" in params:
            aid_items = {}
            for value in params["aid"].split("|"):
                aid_items[value] = {
                    "status": "ok",
                    "data": {"view": int(value) * 10, "title": f"av{value}"},
                }
            videos["aid"] = aid_items
        if "bvid" in params:
            bvid_items = {}
            for value in params["bvid"].split("|"):
                bvid_items[value[2:]] = {
                    "status": "ok",
                    "data": {"view": 777, "title": "BV"},
                }
            videos["bvid"] = bvid_items
        return _FakeResponse({"query": {"videos": videos}})


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("av123", ("aid", "123")),
        ("BV1xx411c7mD", ("bvid", "BV1xx411c7mD")),
        ("456", ("aid", "456")),
        ("", None),
    ],
)
def test_video_target(raw: str, expected: tuple[str, str] | None) -> None:
    assert video_target(raw) == expected


def test_fetch_views_parses_response() -> None:
    collector = AssistCollector()
    collector._session = _FakeSession()  # type: ignore[assignment]
    views = asyncio.run(collector.fetch_views(["av12", "av34", "BV1xx411c7mD"]))
    assert views == {"av12": 120, "av34": 340, "BV1xx411c7mD": 777}


def test_fetch_views_batches() -> None:
    collector = AssistCollector()
    session = _FakeSession()
    collector._session = session  # type: ignore[assignment]
    ids = [f"av{i}" for i in range(1, 26)]
    views = asyncio.run(collector.fetch_views(ids))
    assert len(views) == 25
    assert len(session.calls) == 2  # 20 + 5


def test_fetch_views_cache() -> None:
    collector = AssistCollector(cache_ttl=60)
    session = _FakeSession()
    collector._session = session  # type: ignore[assignment]
    asyncio.run(collector.fetch_views(["av1"]))
    asyncio.run(collector.fetch_views(["av1"]))
    assert len(session.calls) == 1


def test_fetch_views_failure_returns_empty() -> None:
    collector = AssistCollector()
    session = _FakeSession()
    session.fail = True
    collector._session = session  # type: ignore[assignment]
    assert asyncio.run(collector.fetch_views(["av1"])) == {}


def test_fetch_views_respects_cap() -> None:
    collector = AssistCollector()
    session = _FakeSession()
    collector._session = session  # type: ignore[assignment]
    ids = [f"av{i}" for i in range(1, 400)]
    views = asyncio.run(collector.fetch_views(ids))
    assert len(views) == 240  # MAX_VIDEOS_PER_REFRESH
    assert len(session.calls) == 12
