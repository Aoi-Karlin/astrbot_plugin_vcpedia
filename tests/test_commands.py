"""指令注册与参数解析测试：确保中文指令组、别名与贪婪参数可用。"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("astrbot")

import astrbot_plugin_vcpedia.main  # noqa: E402,F401  (导入以注册 handler)
from astrbot.core.star.filter.command import CommandFilter  # noqa: E402
from astrbot.core.star.filter.command_group import CommandGroupFilter  # noqa: E402
from astrbot.core.star.filter.regex import RegexFilter  # noqa: E402
from astrbot.core.star.star_handler import star_handlers_registry  # noqa: E402

MODULE = "astrbot_plugin_vcpedia.main"


class FakeEvent:
    """只实现 CommandFilter 用到的几个接口。"""

    def __init__(self, message_str: str) -> None:
        self.message_str = message_str
        self.is_at_or_wake_command = True
        self.extras: dict[str, Any] = {}

    def get_message_str(self) -> str:
        return self.message_str

    def set_extra(self, key: str, value: Any) -> None:
        self.extras[key] = value

    def get_extra(self, key: str, default: Any = None) -> Any:
        return self.extras.get(key, default)


def _handler(name: str):
    for handler in star_handlers_registry.get_handlers_by_module_name(MODULE):
        if handler.handler_name == name:
            return handler
    raise AssertionError(f"没有找到 handler: {name}")


def _command_filter(handler) -> CommandFilter:
    for event_filter in handler.event_filters:
        if isinstance(event_filter, CommandFilter):
            return event_filter
    raise AssertionError("handler 没有 CommandFilter")


def _parse(handler_name: str, message: str) -> dict[str, Any]:
    command_filter = _command_filter(_handler(handler_name))
    event = FakeEvent(message)
    assert command_filter.filter(event, {}) is True
    return event.extras["parsed_params"]


def test_command_tree_names() -> None:
    command_filter = _command_filter(_handler("cmd_song"))
    names = command_filter.get_complete_command_names()
    assert "v家 歌曲" in names
    assert "v家 song" in names
    assert "v家 歌" in names
    assert "vc 歌曲" in names


def test_greedy_title_param() -> None:
    params = _parse("cmd_song", "v家 歌曲 普通 DISCO")
    assert params["title"] == "普通 DISCO"


def test_empty_title_param() -> None:
    params = _parse("cmd_song", "v家 歌曲")
    assert params["title"] == ""


def test_alias_command() -> None:
    params = _parse("cmd_song", "vc 歌 千年食谱颂")
    assert params["title"] == "千年食谱颂"


def test_optional_level_param() -> None:
    assert _parse("cmd_honor", "v家 荣誉")["level"] == ""
    assert _parse("cmd_honor", "v家 荣誉 神话")["level"] == "神话"


def test_assist_command() -> None:
    assert _parse("cmd_assist", "v家 助攻")["level"] == ""
    assert _parse("cmd_assist", "v家 助攻 传说")["level"] == "传说"
    assert _parse("cmd_assist", "vc assist 神话")["level"] == "神话"


def test_assist_command_registered() -> None:
    command_filter = _command_filter(_handler("cmd_assist"))
    names = command_filter.get_complete_command_names()
    assert "v家 助攻" in names
    assert "v家 assist" in names


def test_weekly_command() -> None:
    assert _parse("cmd_weekly", "v家 周刊")["issue"] == ""
    assert _parse("cmd_weekly", "v家 周刊 746")["issue"] == "746"
    assert _parse("cmd_weekly", "v家 周刊 上期")["issue"] == "上期"


def test_weekly_command_registered() -> None:
    command_filter = _command_filter(_handler("cmd_weekly"))
    names = command_filter.get_complete_command_names()
    assert "v家 周刊" in names
    assert "v家 weekly" in names


def test_character_greedy_param() -> None:
    params = _parse("cmd_character", "v家 歌手 乐正 绫")
    assert params["name"] == "乐正 绫"


def test_producer_command() -> None:
    assert _parse("cmd_producer", "v家 P主 ilem")["name"] == "ilem"
    assert _parse("cmd_producer", "vc producer 纯白")["name"] == "纯白"
    command_filter = _command_filter(_handler("cmd_producer"))
    names = command_filter.get_complete_command_names()
    assert "v家 P主" in names
    assert "v家 producer" in names


def _regex_filter(handler) -> RegexFilter:
    for event_filter in handler.event_filters:
        if isinstance(event_filter, RegexFilter):
            return event_filter
    raise AssertionError("handler 没有 RegexFilter")


def test_unknown_vc_command_filter() -> None:
    regex_filter = _regex_filter(_handler("cmd_unknown_vc"))
    # 不存在的子指令 → 应命中兜底
    assert regex_filter.filter(FakeEvent("vc 不存在"), {}) is True
    assert regex_filter.filter(FakeEvent("v家 乱写一下"), {}) is True
    assert regex_filter.filter(FakeEvent("vc 助手"), {}) is True
    # 正常指令（含参数）不应命中
    for message in (
        "vc 歌曲 千年食谱颂",
        "v家 歌手 洛天依",
        "v家 P主 ilem",
        "vc producer 纯白",
        "v家 助攻 传说",
        "vc 周刊 746",
        "v家 帮助",
        "vc 荣誉 神话",
    ):
        assert regex_filter.filter(FakeEvent(message), {}) is False, message
    # 普通聊天（不是 vc 开头）不命中
    assert regex_filter.filter(FakeEvent("vc圈今天好热闹"), {}) is False
    assert regex_filter.filter(FakeEvent("随便聊聊"), {}) is False


def test_unknown_vc_handler_is_registered() -> None:
    handler = _handler("cmd_unknown_vc")
    assert handler.handler_name == "cmd_unknown_vc"


def test_group_alone_lists_commands() -> None:
    handler = _handler("vc_group")
    group_filter = next(
        event_filter
        for event_filter in handler.event_filters
        if isinstance(event_filter, CommandGroupFilter)
    )
    with pytest.raises(ValueError) as exc_info:
        group_filter.filter(FakeEvent("v家"), {})
    message = str(exc_info.value)
    assert "歌曲" in message
    assert "今日" in message
