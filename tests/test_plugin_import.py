"""插件加载相关测试：元数据、配置 Schema、LLM 工具注册、实例化。

需要能 import astrbot（在 AstrBot 的运行环境中跑测试即可）。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("astrbot")

from astrbot_plugin_vcpedia.main import VCPediaPlugin  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REQUIRED_METADATA = ("name", "desc", "version", "author")


def test_metadata_yaml() -> None:
    yaml = pytest.importorskip("yaml")
    metadata = yaml.safe_load(
        (PLUGIN_DIR / "metadata.yaml").read_text(encoding="utf-8")
    )
    for field in REQUIRED_METADATA:
        assert isinstance(metadata.get(field), str) and metadata[field].strip()
    assert metadata["name"] == "astrbot_plugin_vcpedia"


def test_conf_schema() -> None:
    schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
    assert {
        "api_url",
        "request_timeout",
        "user_agent",
        "bilibili_stats",
        "assist_top_n",
        "assist_refresh_views",
        "assist_auto_refresh",
        "assist_hot_refresh_count",
        "assist_rebuild_hours",
        "weekly_top_n",
        "weekly_with_covers",
    } <= set(schema)
    allowed_types = {
        "int",
        "float",
        "bool",
        "string",
        "text",
        "list",
        "file",
        "object",
        "template_list",
        "dict",
    }
    for key, node in schema.items():
        assert node.get("type") in allowed_types, key
        assert "description" in node, key
        assert "default" in node, key
    assert schema["api_url"]["default"] == "https://vcpedia.cn/api.php"


def test_llm_tools_registered() -> None:
    from astrbot.core.provider.register import llm_tools

    names = {tool.name for tool in llm_tools.func_list}
    expected = {
        "vcpedia_song_info",
        "vcpedia_character_info",
        "vcpedia_today",
        "vcpedia_honor_stats",
        "vcpedia_assist",
        "vcpedia_weekly",
        "vcpedia_producer",
        "vcpedia_random_song",
        "vcpedia_search",
    }
    assert expected <= names


def test_plugin_instantiation() -> None:
    schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = {key: node.get("default") for key, node in schema.items()}
    plugin = VCPediaPlugin(None, defaults)
    try:
        assert plugin._max_summary == 220
        assert plugin._assist_top_n == 10
        assert len(plugin._characters) > 0
        assert plugin._alias_index
        assert plugin._alias_key("洛 天依") == "洛天依"
        assert isinstance(plugin._today(), object)
        for method in (
            "cmd_song",
            "cmd_character",
            "cmd_today",
            "cmd_honor",
            "cmd_random",
            "cmd_search",
            "cmd_help",
        ):
            assert callable(getattr(plugin, method))
    finally:
        asyncio.run(plugin.terminate())


def test_dataset_drives_today_card() -> None:
    """本地生日数据能正确驱动「今日」卡片。"""
    from datetime import date

    from astrbot_plugin_vcpedia import cards

    schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = {key: node.get("default") for key, node in schema.items()}
    plugin = VCPediaPlugin(None, defaults)
    try:
        character = next(
            (
                item
                for item in plugin._characters
                if item.get("month") and item.get("day")
            ),
            None,
        )
        assert character is not None
        try:
            now = date(2026, int(character["month"]), int(character["day"]))
        except ValueError:
            pytest.skip("角色生日为 2 月 29 日，跳过当年检查")
        rendered = cards.format_today(now, [character], ["测试歌曲"])
        assert character["title"] in rendered
    finally:
        asyncio.run(plugin.terminate())


def test_assist_snapshot_loadable() -> None:
    """随插件发布的助攻榜快照能被正常读取。"""
    from astrbot_plugin_vcpedia import assist

    path = PLUGIN_DIR / "data" / "assist.json"
    if not path.is_file():
        pytest.skip("助攻榜快照未生成")
    data = assist.load_assist_data(path)
    assert data is not None
    assert data.levels
    for level, node in data.levels.items():
        assert node.threshold > node.lower > 0
        for entry in node.entries:
            assert entry.title
            assert entry.view < node.threshold


def test_assist_hot_refresh_updates_candidate_views() -> None:
    """后台刷新会用收集器返回的播放量更新候选。"""
    from astrbot_plugin_vcpedia import assist as assist_mod

    schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
    defaults = {key: node.get("default") for key, node in schema.items()}
    defaults["assist_auto_refresh"] = False  # 单元测试里不启动真实后台任务
    plugin = VCPediaPlugin(None, defaults)

    class FakeCollector:
        def __init__(self) -> None:
            self.calls: list[list[str]] = []

        async def fetch_views(self, ids: list[str]) -> dict[str, int]:
            self.calls.append(list(ids))
            return {video_id: 99_000 for video_id in ids}

        async def close(self) -> None:
            return None

    fake = FakeCollector()
    plugin._collector = fake  # type: ignore[assignment]
    level = assist_mod.AssistLevel(
        level="殿堂",
        threshold=100_000,
        lower=80_000,
        candidates=[
            assist_mod.AssistEntry(id="av1", title="A", view=95_000, url=""),
            assist_mod.AssistEntry(id="av2", title="B", view=92_000, url=""),
        ],
    )
    plugin._assist_data = assist_mod.AssistData(
        generated_at="2026-11-25T09:00:00+08:00",
        margin_percent=20,
        levels={"殿堂": level},
    )
    try:
        updated = asyncio.run(plugin._assist_hot_refresh())
        assert updated == 2
        assert fake.calls == [["av1", "av2"]]
        assert level.candidates[0].view == 99_000
    finally:
        asyncio.run(plugin.terminate())
