"""wiki_parser 单元测试。"""

from __future__ import annotations

import pytest

import helpers
from astrbot_plugin_vcpedia import wiki_parser as wp


def test_strip_wikitext_basic() -> None:
    text = "'''粗体'''与[[洛天依|天依]]、[[言和]]，{{黑幕|隐藏内容}}<ref>引用</ref>"
    assert wp.strip_wikitext(text) == "粗体与天依、言和，隐藏内容"


def test_strip_wikitext_removes_tables_files_categories() -> None:
    text = (
        '{| class="wikitable"\n|-\n| 表格内容\n|}\n'
        "[[File:封面.png|thumb|说明]]\n"
        "[[Category:洛天依歌曲]]\n"
        "正文"
    )
    assert wp.strip_wikitext(text) == "正文"


def test_strip_wikitext_external_links() -> None:
    text = "参见[https://www.bilibili.com/video/av1 bilibili]与[https://example.com]"
    assert wp.strip_wikitext(text) == "参见bilibili与"


def test_find_template_nested() -> None:
    wikitext = "前缀{{人物信息|生日=7月12日|别号={{黑幕|阿8}}|身高=156}}后缀"
    body = wp.find_template(wikitext, "人物信息")
    assert body is not None
    assert "{{黑幕|阿8}}" in body
    params = wp.parse_template_params(body)
    assert params["生日"] == "7月12日"
    assert params["身高"] == "156"


def test_parse_template_params_positional() -> None:
    params = wp.parse_template_params("生日祝福|7月12日|描述=歌姬|color=#66CCFF")
    assert params["1"] == "7月12日"
    assert params["描述"] == "歌姬"
    assert params["color"] == "#66CCFF"


def test_parse_songbox() -> None:
    wikitext = helpers.song_page().wikitext
    box = wp.parse_songbox(wikitext)
    assert box["歌曲名称"].startswith("千年食谱颂")
    assert "洛天依" in box["演唱"]
    assert box["bb_id"] == "av308040"
    assert box["nnd_id"] == "sm18334517"


def test_parse_songbox_missing_for_legacy_page() -> None:
    assert wp.parse_songbox(helpers.legacy_song_page().wikitext) == {}


def test_parse_character_infobox() -> None:
    info = wp.parse_character_infobox(helpers.character_page().wikitext)
    assert info["本名"] == "洛 天依"
    assert info["生日"] == "7月12日"
    assert info["所属团体"] == "Vsinger（原VOCALOID-CHINA）"
    assert "山新" in info["多位声源"]


def test_parse_character_infobox_voice_source() -> None:
    info = wp.parse_character_infobox(helpers.character_page_yuezhengling().wikitext)
    assert info["生日"] == "4月12日"
    assert info["声源"] == "[[祈Inory]]"
    assert wp.parse_birthday(info["生日"]) == (4, 12)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("7月12日", (7, 12)),
        ("2007年8月31日", (8, 31)),
        ("12月1号", (12, 1)),
        ("生日未定", None),
        ("13月1日", None),
        ("", None),
    ],
)
def test_parse_birthday(raw: str, expected: tuple[int, int] | None) -> None:
    assert wp.parse_birthday(raw) == expected


def test_category_helpers() -> None:
    page = helpers.legacy_song_page()
    assert wp.song_singers(page.categories) == ["洛天依", "言和"]
    honors = wp.honor_categories(page.categories)
    assert honors == [
        "VOCALOID中文神话曲",
        "VOCALOID中文传说曲",
        "VOCALOID中文殿堂曲",
    ]
    assert wp.publish_dates_from_categories(page.categories) == [(3, 21)]
    assert wp.publish_years_from_categories(page.categories) == []


def test_multiple_publish_dates() -> None:
    page = helpers.song_page()
    dates = wp.publish_dates_from_categories(page.categories)
    assert (7, 13) in dates and (1, 2) in dates
    years = wp.publish_years_from_categories(page.categories)
    assert 2012 in years and 2026 in years


def test_engine_names_and_sort() -> None:
    page = helpers.character_page()
    engines = wp.engine_names(page.categories)
    assert "VOCALOID" in engines and "ACE Studio" in engines
    assert wp.sort_engines(engines) == ["VOCALOID", "ACE Studio", "X Studio"]


def test_extract_section_and_lead() -> None:
    song = helpers.song_page()
    section = wp.extract_section(song.wikitext, "简介")
    assert "H.K.君" in section
    character = helpers.character_page()
    lead = wp.extract_lead(character.wikitext)
    assert "Vsinger" in lead


def test_inline_plain() -> None:
    raw = "[[天依蓝]]（{{color|#66CCFF|66CCFF}}）"
    assert wp.inline_plain(raw) == "天依蓝（66CCFF）"


def test_normalize_title_input() -> None:
    assert wp.normalize_title_input("《千年食谱颂》") == "千年食谱颂"
    assert wp.normalize_title_input("  「 普通DISCO 」 ") == "普通DISCO"
    assert wp.display_title("标本(墨清弦)") == "标本"


def test_page_predicates() -> None:
    song = helpers.song_page()
    assert wp.looks_like_song(song.wikitext, song.categories)
    assert not wp.looks_like_character(song.wikitext, song.categories)
    character = helpers.character_page()
    assert wp.looks_like_character(character.wikitext, character.categories)
    assert not wp.looks_like_song(character.wikitext, character.categories)
    legacy = helpers.legacy_song_page()
    assert wp.looks_like_song(legacy.wikitext, legacy.categories)


def test_is_disambiguation() -> None:
    assert wp.is_disambiguation(["Category:消歧义页", "Category:其他"])
    assert not wp.is_disambiguation(["Category:洛天依歌曲"])
