"""bilibili 视频号解析测试（不访问网络）。"""

from __future__ import annotations

import asyncio

from astrbot_plugin_vcpedia.bilibili import (
    BilibiliClient,
    extract_video_id,
    normalize_video_id,
)


def test_extract_video_id() -> None:
    assert extract_video_id("av170971") == "av170971"
    assert extract_video_id("BV1Jx411F7tf") == "BV1Jx411F7tf"
    assert extract_video_id("https://www.bilibili.com/video/av2129461/") == "av2129461"
    assert (
        extract_video_id("https://www.bilibili.com/video/BV1KD421A7uS")
        == "BV1KD421A7uS"
    )
    assert extract_video_id("") is None
    assert extract_video_id("没有视频号") is None


def test_normalize_video_id() -> None:
    assert normalize_video_id("av170971") == ("aid", "170971")
    assert normalize_video_id("BV1Jx411F7tf") == ("bvid", "BV1Jx411F7tf")
    assert normalize_video_id("https://www.bilibili.com/video/av2129461/") == (
        "aid",
        "2129461",
    )
    assert normalize_video_id("无") is None


def test_invalid_id_makes_no_request() -> None:
    client = BilibiliClient()
    assert asyncio.run(client.video_stats("不是视频号")) is None
    assert asyncio.run(client.close()) is None
