"""cards 排版单元测试。"""

from __future__ import annotations

from datetime import date

import helpers
from astrbot_plugin_vcpedia import cards
from astrbot_plugin_vcpedia.vcpedia_client import PageData, SearchHit, SearchResult


def test_producer_card_full() -> None:
    text = cards.format_producer_card(
        name="ilem",
        aliases=["教主", "一列姆"],
        bilibili_url="https://space.bilibili.com/3379951",
        honors={"殿堂": 12, "传说": 3, "神话": 1},
        songs=[
            {"title": "普通DISCO", "level": "神话"},
            {"title": "达拉崩吧", "level": "传说"},
        ],
        fields={
            "birthday": "1993年9月10日",
            "origin": "黑龙江 齐齐哈尔",
            "active_years": "2014年8月至今",
            "style": "曲风多样",
            "groups": "DC次元裂缝社",
        },
        summary="2014年出道的 V 家 P主。",
        page_url="https://vcpedia.cn/ilem",
    )
    assert text.startswith("🎼 P主 · ilem")
    assert "· 别称：教主、一列姆" in text
    assert "· 生日：1993年9月10日｜出身：黑龙江 齐齐哈尔" in text
    assert "· 活跃：2014年8月至今｜风格：曲风多样" in text
    assert "· 合作团体：DC次元裂缝社" in text
    assert "· 荣誉曲：殿堂 12 首（其中传说 3 / 神话 1）" in text
    assert "· 代表曲：《普通DISCO》（神话）、《达拉崩吧》（传说）" in text
    assert "· 百科：https://vcpedia.cn/ilem" in text
    assert "📖" in text


def test_producer_card_minimal() -> None:
    text = cards.format_producer_card(name="某P主", summary="")
    assert text == "🎼 P主 · 某P主"
    text = cards.format_producer_card(
        name="某P主",
        honors={"传说": 2},
        songs=[{"title": "某曲", "level": "传说"}],
    )
    assert "· 荣誉曲：传说 2 首" in text


def test_format_count() -> None:
    assert cards.format_count(999) == "999"
    assert cards.format_count(42_000) == "4.2万"
    assert cards.format_count(2_242_764) == "224.3万"
    assert cards.format_count(120_000_000) == "1.2亿"


def test_song_card_standard_page() -> None:
    page = helpers.song_page()
    text = cards.format_song_card(page, views=2_242_764, likes=42_000)
    assert text.startswith("🎵 《千年食谱颂》")
    assert "· 演唱：洛天依" in text
    assert "· UP主：平安夜的噩梦／H.K.君" in text
    assert "· 投稿：2012年7月13日" in text
    assert "荣誉：VOCALOID中文传说曲 / VOCALOID中文殿堂曲" in text
    assert "· 播放：224.3万（bilibili 实时）｜赞 4.2万" in text
    assert "https://www.bilibili.com/video/av308040" in text
    assert "https://www.nicovideo.jp/watch/sm18334517" in text
    assert "· 百科：https://vcpedia.cn/" in text
    assert "📖" in text
    assert "H.K.君" in text


def test_song_card_legacy_page() -> None:
    """普通DISCO 没有 Songbox，靠分类与正文回退展示。"""
    page = helpers.legacy_song_page()
    text = cards.format_song_card(page)
    assert text.startswith("🎵 《普通DISCO》")
    assert "· 演唱：洛天依、言和" in text
    assert "· 投稿：2015年3月21日" in text
    assert "VOCALOID中文神话曲 / VOCALOID中文传说曲 / VOCALOID中文殿堂曲" in text
    assert "https://www.bilibili.com/video/av2129461" in text
    assert "次观看" not in text
    assert "ilem" in text


def test_song_card_prefix_for_random() -> None:
    text = cards.format_song_card(helpers.song_page(), prefix="🎲 随机殿堂曲")
    assert text.startswith("🎲 随机殿堂曲 《千年食谱颂》")


def test_character_card() -> None:
    page = helpers.character_page()
    text = cards.format_character_card(page, song_count=4356, today=date(2026, 11, 25))
    assert text.startswith("🎤 洛天依")
    assert "· 所属：Vsinger（原VOCALOID-CHINA）" in text
    assert "· 引擎：VOCALOID / ACE Studio / X Studio" in text
    assert "· 别号：洛神、洛殿" in text
    assert "· 生日：7月12日（还有 229 天）" in text
    assert "· 身高：156cm｜年龄：15岁" in text
    assert "· 发色：灰｜瞳色：绿" in text
    assert "· 声源：山新、鹿乃（V4日语）" in text
    assert "· 代表色：天依蓝（66CCFF）" in text
    assert "· 收录歌曲：4356 首（VCPedia）" in text
    assert "📖" in text
    assert "Vsinger" in text


def test_character_card_birthday_today() -> None:
    page = helpers.character_page()
    text = cards.format_character_card(page, today=date(2026, 7, 12))
    assert "· 生日：7月12日（今天！）" in text


def test_character_card_voice_source_field() -> None:
    page = helpers.character_page_yuezhengling()
    text = cards.format_character_card(page, today=date(2026, 11, 25))
    assert text.startswith("🎤 乐正绫")
    assert "· 生日：4月12日（还有 138 天）" in text
    assert "· 声源：祈Inory" in text


def test_format_today() -> None:
    birthdays = [
        {"title": "洛天依", "kind": "character", "engines": ["ACE Studio", "VOCALOID"]},
        {"title": "山新", "kind": "related"},
    ]
    songs = [
        "千年食谱颂",
        "普通DISCO",
        "达拉崩吧",
        "勾指起誓",
        "世末歌者",
        "标本(墨清弦)",
    ]
    text = cards.format_today(date(2026, 7, 12), birthdays, songs, sample_size=5)
    assert text.startswith("📅 今日V家 · 7月12日 周日")
    assert "🎂 今日寿星" in text
    assert "· 洛天依（VOCALOID / ACE Studio）" in text
    assert "· 山新（V家相关人士）" in text
    assert "今日投稿的歌曲（收录 6 首，随机看看）" in text
    assert (
        len(
            [
                line
                for line in text.splitlines()
                if line.startswith("· ") and "（" not in line
            ]
        )
        >= 5
    )
    assert "Category:7%E6%9C%8812%E6%97%A5" in text
    # 同一天多次渲染结果一致
    assert (
        cards.format_today(date(2026, 7, 12), birthdays, songs, sample_size=5) == text
    )


def test_format_today_empty() -> None:
    text = cards.format_today(date(2026, 11, 25), [], [])
    assert "🎂 今天没有记录在案的虚拟歌手生日" in text
    assert "🎵 今天 VCPedia 还没有收录投稿曲目" in text


def test_format_honor_stats() -> None:
    stats = {
        "VOCALOID": {"殿堂曲": 1970, "传说曲": 233, "神话曲": 9},
        "ACE Studio": {"殿堂曲": 668},
    }
    text = cards.format_honor_stats(stats)
    assert "🏆 中文V家荣誉曲统计" in text
    assert "· VOCALOID：殿堂 1970｜传说 233｜神话 9" in text
    assert "· ACE Studio：殿堂 668" in text
    assert "殿堂曲 10万+ 播放" in text
    assert "荣誉 神话" in text


def test_format_honor_stats_empty() -> None:
    text = cards.format_honor_stats({})
    assert "暂时没有查询到荣誉曲数据" in text


def test_format_myth_list() -> None:
    myths = {
        "VOCALOID": ["达拉崩吧", "普通DISCO"],
        "Synthesizer V": ["苍蝇"],
    }
    text = cards.format_myth_list(myths)
    assert "🏆 中文V家神话曲（1000万+ 播放）" in text
    assert "【VOCALOID】2 首" in text
    assert "【Synthesizer V】1 首" in text
    assert "· 达拉崩吧" in text


def test_format_myth_list_empty() -> None:
    assert "暂时没有查询到数据" in cards.format_myth_list({})


def test_format_search_strips_highlight_tags() -> None:
    result = SearchResult(
        hits=[
            SearchHit(
                title="洛天依",
                snippet='洛天依是<span class="searchmatch">Vsinger</span>旗下虚拟歌手',
                pageid=2,
            )
        ],
        total_hits=7774,
    )
    text = cards.format_search("洛天依", result)
    assert "🔍 VCPedia 搜索「洛天依」（约 7774 个结果）" in text
    assert "1. 洛天依" in text
    assert "Vsinger" in text
    assert "<span" not in text
    assert "提示：" in text


def test_format_search_no_result() -> None:
    text = cards.format_search("不存在的东西", SearchResult())
    assert "没有找到" in text


def test_format_disambiguation() -> None:
    page = PageData(
        title="九九八十一",
        fullurl="https://vcpedia.cn/%E4%B9%9D%E4%B9%9D%E5%85%AB%E5%8D%81%E4%B8%80",
        extract="九九八十一可以是指：\n九九八十一(乐正绫)————乌龟Sui创作的VOCALOID歌曲",
    )
    text = cards.format_disambiguation(page)
    assert "消歧义页" in text
    assert "九九八十一(乐正绫)" in text
    assert "请换用更精确的名字重试" in text


def test_format_help() -> None:
    text = cards.format_help()
    for keyword in ("歌曲", "歌手", "今日", "荣誉", "助攻", "周刊", "随机", "搜索"):
        assert f"· {keyword}" in text
    assert "vcpedia.cn" in text
