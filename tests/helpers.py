"""测试辅助：加载 API fixture 并还原成 PageData。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from astrbot_plugin_vcpedia.vcpedia_client import PageData, VCPediaClient

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def fixture_page_payload(name: str) -> dict:
    payload = load_fixture(name)
    pages = payload["query"]["pages"]
    if isinstance(pages, list):
        return pages[0]
    return next(iter(pages.values()))


def page_from_fixture(name: str) -> PageData:
    """用真实的 VCPediaClient 解析逻辑，从 fixture JSON 还原 PageData。"""
    payload = load_fixture(name)
    raw = fixture_page_payload(name)
    client = VCPediaClient()

    async def fake_request(params: dict) -> dict:
        return payload

    client._request = fake_request  # type: ignore[method-assign]
    try:
        page = asyncio.run(client.get_page(raw["title"]))
    finally:
        asyncio.run(client.close())
    assert page is not None
    return page


def song_page() -> PageData:
    """千年食谱颂：有标准 {{VOCALOID_Songbox}} 信息框。"""
    return page_from_fixture("page_qiannian.json")


def legacy_song_page() -> PageData:
    """普通DISCO：老式手写表格信息框，无 Songbox 模板。"""
    return page_from_fixture("page_putong.json")


def character_page() -> PageData:
    """洛天依：标准 {{人物信息}} 信息框。"""
    return page_from_fixture("page_luotianyi.json")


def character_page_yuezhengling() -> PageData:
    """乐正绫：另有「声源」字段。"""
    return page_from_fixture("page_yuezhengling.json")
