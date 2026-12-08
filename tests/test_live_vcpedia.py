"""在线集成测试：直接请求 VCPedia / bilibili。

默认跳过，运行方式：
    VCPEDIA_LIVE=1 python -m pytest tests/test_live_vcpedia.py -v
"""

from __future__ import annotations

import asyncio
import os

import pytest

from astrbot_plugin_vcpedia import cards
from astrbot_plugin_vcpedia.bilibili import BilibiliClient
from astrbot_plugin_vcpedia.vcpedia_client import VCPediaClient

pytestmark = pytest.mark.skipif(
    os.environ.get("VCPEDIA_LIVE") != "1",
    reason="需要在线访问 VCPedia，设置 VCPEDIA_LIVE=1 后启用",
)


def test_live_page_and_song_card() -> None:
    async def run() -> str:
        client = VCPediaClient()
        try:
            page = await client.get_page("千年食谱颂")
            assert page is not None
            assert page.wikitext
            return cards.format_song_card(page)
        finally:
            await client.close()

    text = asyncio.run(run())
    assert "《千年食谱颂》" in text
    assert "洛天依" in text


def test_live_character_card() -> None:
    async def run() -> str:
        client = VCPediaClient()
        try:
            page = await client.get_page("洛天依")
            assert page is not None
            return cards.format_character_card(page)
        finally:
            await client.close()

    text = asyncio.run(run())
    assert "🎤 洛天依" in text
    assert "7月12日" in text


def test_live_search_and_random() -> None:
    async def run() -> tuple[str, str | None]:
        client = VCPediaClient()
        try:
            result = await client.search("普通DISCO", limit=3)
            random_title = await client.random_title_in_category("VOCALOID中文殿堂曲")
        finally:
            await client.close()
        return result.hits[0].title if result.hits else "", random_title

    first, random_title = asyncio.run(run())
    assert first
    assert random_title


def test_live_bilibili_stats() -> None:
    async def run() -> object:
        client = BilibiliClient()
        try:
            return await client.video_stats("av308040")
        finally:
            await client.close()

    stats = asyncio.run(run())
    if stats is None:
        pytest.skip("当前网络访问 bilibili 失败，跳过实时播放量测试")
    assert stats.view > 0
    assert stats.bvid.startswith("BV")


def test_live_assist_collector() -> None:
    """助攻榜使用的 VCPedia B 站数据收集器可用。"""
    from astrbot_plugin_vcpedia.collector import AssistCollector

    async def run() -> dict[str, int]:
        collector = AssistCollector()
        try:
            return await collector.fetch_views(["av308040"])
        finally:
            await collector.close()

    views = asyncio.run(run())
    if not views:
        pytest.skip("当前网络访问 VCPedia 收集器失败，跳过助攻榜实时数据测试")
    assert views["av308040"] > 0


def test_live_producer_card() -> None:
    """真实 VCPedia P主 页面 + 本地数据能生成 P主 资料卡。"""
    import json
    from pathlib import Path

    from astrbot_plugin_vcpedia import producers

    plugin_dir = Path(__file__).resolve().parents[1]
    schema = json.loads((plugin_dir / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = {key: node.get("default") for key, node in schema.items()}

    from astrbot_plugin_vcpedia.main import VCPediaPlugin

    async def run() -> str:
        plugin = VCPediaPlugin(None, defaults)
        try:
            return await plugin._producer_card("ilem")
        finally:
            await plugin.terminate()

    text = asyncio.run(run())
    assert "P主 · ilem" in text
    assert "B站" in text
    assert "vcpedia.cn" in text or "百科" in text
    data = producers.load_producers(plugin_dir / "data" / "producers.json")
    assert data is not None
    assert data.resolve("ilem") is not None


def test_live_weekly_render() -> None:
    """eVocalRank 周刊数据可读取并渲染成图片。"""
    from pathlib import Path

    from astrbot_plugin_vcpedia import weekly

    async def run() -> tuple[weekly.WeeklyIssue, str]:
        client = weekly.WeeklyClient()
        try:
            issue = await client.get_issue()
            path = await asyncio.to_thread(
                weekly.render_weekly_image,
                issue,
                top_n=3,
                covers={},
            )
            return issue, path
        finally:
            await client.close()

    try:
        issue, path = asyncio.run(run())
    except weekly.WeeklyError as exc:
        pytest.skip(f"当前网络访问 eVocalRank 失败：{exc}")
    assert issue.ranknum > 0
    assert issue.entries
    image_path = Path(path)
    try:
        assert image_path.is_file()
        assert image_path.stat().st_size > 5000
    finally:
        image_path.unlink(missing_ok=True)
