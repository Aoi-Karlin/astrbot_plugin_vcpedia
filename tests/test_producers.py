"""producers 模块测试：P主列表解析、荣誉统计、页面信息框与加载。"""

from __future__ import annotations

import json
from pathlib import Path

from astrbot_plugin_vcpedia import producers

PRODUCER_LIST_WIKITEXT = """
{{NoReferer}}
== 关于 ==
{{Producer_list_infobox
|名称 = ilem
|image = Ilem.jpg
|条目 = ilem
|模板 = ilem
|简介 = 2014年出道的[[VOCALOID]]原创音乐作者，代表作《[[普通DISCO]]》。
|bilibili_id = 3379951
|bili_alias = 教主、一列姆
|wyy_id = 11975111
}}
{{Producer_list_infobox
|名称 = JUSF周存
|条目 = [[JUSF周存]]
|简介 = 曲师，常用[[洛天依]]。
|bilibili_id =
|bili_alias = 存娘
}}
{{OtherTemplate|foo=bar}}
"""


def test_parse_producer_list() -> None:
    result = producers.parse_producer_list(PRODUCER_LIST_WIKITEXT)
    assert [item.name for item in result] == ["ilem", "JUSF周存"]
    ilem = result[0]
    assert ilem.article == "ilem"
    assert ilem.bilibili_id == "3379951"
    assert ilem.aliases == ["教主", "一列姆"]
    assert "2014年出道" in ilem.intro
    assert "[[" not in ilem.intro
    assert result[1].article == "JUSF周存"
    assert result[1].bilibili_id == ""


def test_normalize_and_aliases() -> None:
    assert producers.normalize_name("  ILEM ") == "ilem"
    assert producers.split_aliases("教主、一列姆,小公主 / liem") == [
        "教主",
        "一列姆",
        "小公主",
        "liem",
    ]
    assert producers.split_aliases("") == []


def test_extract_up_names() -> None:
    names = producers.extract_up_names("[[ilem]]、[[JUSF周存|存娘]]")
    assert "ilem" in names and "JUSF周存" in names
    assert producers.extract_up_names("") == []
    assert "纯白" in producers.extract_up_names("纯白")


def test_aggregate_honors() -> None:
    producers_list = producers.parse_producer_list(PRODUCER_LIST_WIKITEXT)
    honor_sets = {
        "殿堂": {
            "av1": {"title": "歌A", "engine": "VOCALOID", "up": "[[ilem]]"},
            "av2": {"title": "歌B", "engine": "VOCALOID", "up": "[[ilem]]"},
            "av3": {"title": "歌C", "engine": "ACE", "up": "[[ilem]]"},
            "av4": {"title": "别人的歌", "engine": "ACE", "up": "[[纯白]]"},
        },
        "传说": {
            "av2": {"title": "歌B", "engine": "VOCALOID", "up": "[[ilem]]"},
            "av3": {"title": "歌C", "engine": "ACE", "up": "[[ilem]]"},
        },
        "神话": {
            "av3": {"title": "歌C", "engine": "ACE", "up": "[[ilem]]"},
        },
    }
    producers.aggregate_honors(producers_list, honor_sets)
    ilem = producers_list[0]
    assert ilem.honors == {"殿堂": 3, "传说": 2, "神话": 1}
    assert [song["level"] for song in ilem.songs] == ["神话", "传说", "殿堂"]
    assert ilem.songs[0]["title"] == "歌C"
    assert len(ilem.songs) == 3
    # 列表里没有的 UP主（可能是歌手/社团）不会被当成 P主 收录
    assert all(item.name != "纯白" for item in producers_list)


def test_build_payload_and_load(tmp_path: Path) -> None:
    producers_list = producers.parse_producer_list(PRODUCER_LIST_WIKITEXT)
    honor_sets = {
        "殿堂": {"av1": {"title": "歌A", "up": "[[ilem]]"}},
        "传说": {},
        "神话": {},
    }
    payload = producers.build_payload(
        producers_list, honor_sets, generated_at="2026-11-25T00:00:00+08:00"
    )
    assert payload["count"] == 2
    path = tmp_path / "producers.json"
    producers.write_payload(payload, path)
    loaded = producers.load_producers(path)
    assert loaded is not None
    assert loaded.resolve("ilem") is not None
    assert loaded.resolve("一列姆") is not None
    assert loaded.resolve("教主") is not None
    assert loaded.resolve("不存在") is None
    assert loaded.producers[0].bilibili_url.startswith("https://space.bilibili.com/")
    # 别名/条目也能命中
    assert loaded.resolve("JUSF周存").article == "JUSF周存"
    assert loaded.resolve("P主:ilem") is not None


def test_load_missing_and_broken(tmp_path: Path) -> None:
    assert producers.load_producers(tmp_path / "nope.json") is None
    broken = tmp_path / "broken.json"
    broken.write_text("not json", encoding="utf-8")
    assert producers.load_producers(broken) is None


def test_parse_producer_page() -> None:
    wikitext = """
{{小写标题}}{{教主}}
{{Producer
|image = Ilem myface.jpg
|P主名字 = ilem
|艺名 = {{ruby|ilem|一列姆}}
|别号 = 教主、一列姆
|性别 = 男
|出身 = 黑龙江 齐齐哈尔
|真名 = 杨栝
|生日= 1993年9月10日
|状态 = 活跃
|活跃年份 = 2014年8月至今
|歌曲风格 = 曲风多样
|B站 = [https://space.bilibili.com/3379951 ilem]
}}
'''ilem'''是……
"""
    fields = producers.parse_producer_page(wikitext)
    assert fields["name"] == "ilem"
    assert fields["birthday"] == "1993年9月10日"
    assert fields["active_years"] == "2014年8月至今"
    links = producers.producer_links(fields)
    assert links["B站"] == "https://space.bilibili.com/3379951"
    assert producers.bilibili_id_from_fields(fields) == "3379951"
    assert producers.parse_producer_page("普通页面") == {}


def test_real_producers_file_loadable() -> None:
    """随插件发布的 producers.json 能正常读取（未生成时跳过）。"""
    path = Path(__file__).resolve().parents[1] / "data" / "producers.json"
    if not path.is_file():
        import pytest

        pytest.skip("producers.json 尚未生成")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["producers"]
