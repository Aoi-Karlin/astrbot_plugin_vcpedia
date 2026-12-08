"""vcpedia_client 单元测试（不访问网络）。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

import helpers
from astrbot_plugin_vcpedia.vcpedia_client import (
    VCPediaClient,
    VCPediaError,
    _normalize_category,
)


def _make_client(payload: dict, calls: list[dict] | None = None) -> VCPediaClient:
    client = VCPediaClient()

    async def fake_request(params: dict[str, Any]) -> dict:
        if calls is not None:
            calls.append(params)
        return payload

    client._request = fake_request  # type: ignore[method-assign]
    return client


def test_get_page_parses_fixture() -> None:
    payload = helpers.load_fixture("page_qiannian.json")
    client = _make_client(payload)
    page = asyncio.run(client.get_page("千年食谱颂"))
    asyncio.run(client.close())

    assert page is not None
    assert page.title == "千年食谱颂"
    assert page.pageid > 0
    assert "{{VOCALOID_Songbox" in page.wikitext
    assert "Category:VOCALOID中文殿堂曲" in page.categories
    assert page.fullurl.startswith("https://vcpedia.cn/")
    assert page.thumbnail.startswith("https://")


def test_get_page_missing_returns_none() -> None:
    payload = {
        "query": {
            "pages": [{"title": "不存在的条目", "missing": True, "ns": 0, "pageid": 0}]
        }
    }
    client = _make_client(payload)
    assert asyncio.run(client.get_page("不存在的条目")) is None
    asyncio.run(client.close())


def test_get_page_is_cached() -> None:
    payload = helpers.load_fixture("page_qiannian.json")
    calls: list[dict] = []
    client = _make_client(payload, calls)
    asyncio.run(client.get_page("千年食谱颂"))
    asyncio.run(client.get_page("千年食谱颂"))
    asyncio.run(client.close())
    assert len(calls) == 1


def test_search_parses_fixture() -> None:
    payload = helpers.load_fixture("search_luotianyi.json")
    client = _make_client(payload)
    result = asyncio.run(client.search("洛天依", limit=3))
    asyncio.run(client.close())
    assert result.total_hits > 0
    assert result.hits
    assert result.hits[0].title == "洛天依"
    assert "<span" in result.hits[0].snippet  # 原始高亮标签，由 cards 负责清理


def test_search_random_sort_params() -> None:
    payload = {
        "query": {
            "search": [{"title": "某曲", "pageid": 1}],
            "searchinfo": {"totalhits": 1},
        }
    }
    calls: list[dict] = []
    client = _make_client(payload, calls)
    result = asyncio.run(
        client.search(
            "",
            1,
            incategories=("VOCALOID中文殿堂曲", "ACE中文殿堂曲"),
            random_sort=True,
        )
    )
    asyncio.run(client.close())
    assert result.hits[0].title == "某曲"
    params = calls[0]
    assert params["srsort"] == "random"
    assert 'incategory:"VOCALOID中文殿堂曲"' in params["srsearch"]
    assert " OR " in params["srsearch"]


def test_search_random_requires_category() -> None:
    client = _make_client({})
    with pytest.raises(VCPediaError):
        asyncio.run(client.search("", 1, random_sort=True))
    asyncio.run(client.close())


def test_category_sizes() -> None:
    payload = helpers.load_fixture("categoryinfo.json")
    client = _make_client(payload)
    sizes = asyncio.run(
        client.category_sizes(
            [
                "Category:VOCALOID中文殿堂曲",
                "Category:VOCALOID中文传说曲",
                "Category:VOCALOID中文神话曲",
                "Category:洛天依歌曲",
                "Category:这个分类不存在",
            ]
        )
    )
    asyncio.run(client.close())
    assert sizes["VOCALOID中文殿堂曲"] == 1970
    assert sizes["VOCALOID中文传说曲"] == 233
    assert sizes["VOCALOID中文神话曲"] == 9
    assert sizes["洛天依歌曲"] == 4356
    assert sizes.get("这个分类不存在", 0) == 0


def test_category_members_params() -> None:
    payload = {
        "query": {"categorymembers": [{"title": "普通DISCO"}, {"title": "达拉崩吧"}]}
    }
    calls: list[dict] = []
    client = _make_client(payload, calls)
    titles = asyncio.run(
        client.category_members("Category:VOCALOID中文殿堂曲", limit=2)
    )
    asyncio.run(client.close())
    assert titles == ["普通DISCO", "达拉崩吧"]
    assert calls[0]["cmtitle"] == "Category:VOCALOID中文殿堂曲"
    assert calls[0]["cmlimit"] == "2"


def test_random_title_in_category() -> None:
    payload = {
        "query": {
            "search": [{"title": "世末歌者", "pageid": 3}],
            "searchinfo": {"totalhits": 1970},
        }
    }
    client = _make_client(payload)
    title = asyncio.run(client.random_title_in_category("VOCALOID中文殿堂曲"))
    asyncio.run(client.close())
    assert title == "世末歌者"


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

    def __init__(self, payload: dict | Exception) -> None:
        self._payload = payload

    def get(self, url: str, params: dict | None = None) -> _FakeResponse:
        if isinstance(self._payload, Exception):
            raise self._payload
        return _FakeResponse(self._payload)


def test_api_error_raises() -> None:
    payload = {"error": {"code": "badvalue", "info": "参数错误"}}
    client = VCPediaClient()
    client._session = _FakeSession(payload)  # type: ignore[assignment]
    with pytest.raises(VCPediaError):
        asyncio.run(client._request({"action": "query"}))


def test_request_wraps_client_error() -> None:
    import aiohttp

    client = VCPediaClient()
    client._session = _FakeSession(aiohttp.ClientError("网络不通"))  # type: ignore[assignment]
    with pytest.raises(VCPediaError):
        asyncio.run(client._request({"action": "query"}))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("洛天依歌曲", "Category:洛天依歌曲"),
        ("Category:洛天依歌曲", "Category:洛天依歌曲"),
        ("分类:洛天依歌曲", "分类:洛天依歌曲"),
        ("", ""),
    ],
)
def test_normalize_category(raw: str, expected: str) -> None:
    assert _normalize_category(raw) == expected
