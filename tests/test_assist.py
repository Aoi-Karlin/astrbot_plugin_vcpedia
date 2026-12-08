"""assist 模块单元测试：等级规范化、视频号解析、快照读取与排版。"""

from __future__ import annotations

from pathlib import Path

import pytest

from astrbot_plugin_vcpedia import assist

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "assist.json"


@pytest.fixture
def data() -> assist.AssistData:
    loaded = assist.load_assist_data(FIXTURE)
    assert loaded is not None
    return loaded


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", "殿堂"),
        (None, "殿堂"),
        ("殿堂", "殿堂"),
        ("传说曲", "传说"),
        ("神话助攻", "神话"),
        ("legend", "传说"),
        ("殿堂 / 传说 / 神话", "殿堂"),
        ("随便聊聊", None),
    ],
)
def test_normalize_level(raw: str | None, expected: str | None) -> None:
    assert assist.normalize_level(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("av123", ("aid", "123")),
        ("BV1xx411c7mD", ("bvid", "BV1xx411c7mD")),
        ("123456", ("aid", "123456")),
        ("https://www.bilibili.com/video/av99", ("aid", "99")),
        ("没有视频号", None),
    ],
)
def test_video_target(raw: str, expected: tuple[str, str] | None) -> None:
    assert assist.video_target(raw) == expected


def test_video_url() -> None:
    assert assist.video_url("av123") == "https://www.bilibili.com/video/av123"
    assert (
        assist.video_url("BV1xx411c7mD")
        == "https://www.bilibili.com/video/BV1xx411c7mD"
    )
    assert assist.video_url("") == ""


def test_load_assist_data(data: assist.AssistData) -> None:
    assert set(data.levels) == {"殿堂", "传说", "神话"}
    hall = data.levels["殿堂"]
    assert hall.threshold == 100_000
    assert hall.lower == 80_000
    assert len(hall.entries) == 3
    assert len(hall.candidates) == 4
    # url 缺失时自动补全
    assert hall.entries[1].url == "https://www.bilibili.com/video/BV1xx411c7mD"


def test_band_and_hot_entries(data: assist.AssistData) -> None:
    hall = data.levels["殿堂"]
    band = assist.band_entries(hall)
    assert [entry.title for entry in band] == ["测试曲A", "测试曲B"]
    assert [entry.title for entry in assist.hot_entries(hall)] == [
        "测试曲A",
        "测试曲B",
    ]

    # 没有 candidates（旧快照）时退回 entries
    legacy = assist.AssistLevel(
        level="殿堂",
        threshold=100_000,
        lower=80_000,
        entries=hall.entries,
    )
    assert [entry.title for entry in assist.band_entries(legacy)] == [
        "测试曲A",
        "测试曲B",
    ]
    assert assist.hot_entries(legacy) == []


def test_load_assist_data_missing(tmp_path: Path) -> None:
    assert assist.load_assist_data(tmp_path / "nope.json") is None
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert assist.load_assist_data(broken) is None


def test_format_assist_hall(data: assist.AssistData) -> None:
    text = assist.format_assist(data, "殿堂")
    assert text.startswith("🎯 殿堂助攻榜（8万–10万")
    assert "1. 《测试曲A》 9.9万（还差 1,235）" in text
    assert "2. 《测试曲B》 8.1万（还差 1.9万）｜VOCALOID" in text
    assert "已经达成" not in text
    assert "https://www.bilibili.com/video/av1" in text
    assert "https://www.bilibili.com/video/BV1xx411c7mD" in text
    assert "实时刷新" in text
    assert "发送「助攻 殿堂 / 传说 / 神话」查看其他等级" in text


def test_format_assist_snapshot_hint(data: assist.AssistData) -> None:
    text = assist.format_assist(data, "殿堂", refreshed=False)
    assert "快照数据" in text


def test_format_assist_filters_reached_song(data: assist.AssistData) -> None:
    entries = list(data.levels["殿堂"].entries)
    text = assist.format_assist(
        data, "殿堂", entries=entries, updated_views={"av1": 100_001}
    )
    assert "测试曲A" not in text
    assert "测试曲B" in text


def test_format_assist_myth(data: assist.AssistData) -> None:
    text = assist.format_assist(data, "神话")
    assert "神话助攻榜（800万–1000万" in text
    assert "《神话测试曲》 912.3万（还差 87.7万）" in text


def test_format_assist_empty(data: assist.AssistData) -> None:
    text = assist.format_assist(data, "殿堂", entries=[])
    assert "暂时没有还在区间内的助攻曲" in text


def test_format_assist_stale_hint() -> None:
    data = assist.AssistData(
        generated_at="2020-01-01T00:00:00+08:00",
        margin_percent=20,
        levels={},
    )
    text = assist.format_assist(data, "殿堂", entries=[])
    assert "快照已超过 2 天" in text


def test_format_no_data() -> None:
    assert "build_assist.py" in assist.format_no_data()
