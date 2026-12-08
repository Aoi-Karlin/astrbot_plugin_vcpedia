"""weekly 模块单元测试：数据解析、请求缓存、文本摘要与图片渲染。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from PIL import Image

from astrbot_plugin_vcpedia import weekly

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "weekly_746.json"


def load_payload() -> dict:
    import json

    return json.loads(FIXTURE.read_text(encoding="utf-8"))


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

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls: list[str] = []

    def get(self, url: str) -> _FakeResponse:
        self.calls.append(url)
        return _FakeResponse(self.payload)

    async def close(self) -> None:
        return None


def test_parse_issue() -> None:
    issue = weekly.parse_issue(load_payload())
    assert issue.ranknum == 746
    assert issue.pubdate.startswith("2026-11-")
    assert len(issue.entries) == 7  # 5 main + 2 second
    assert issue.entries[0].rank == 1
    assert issue.entries[-1].rank == 32
    assert all(entry.title for entry in issue.entries)
    assert issue.super_hit


def test_parse_issue_invalid() -> None:
    with pytest.raises(weekly.WeeklyError):
        weekly.parse_issue({})


def test_format_summary() -> None:
    issue = weekly.parse_issue(load_payload())
    text = weekly.format_weekly_summary(issue, top_n=3)
    assert "周刊虚拟歌手中文曲排行榜 #746" in text
    assert "1. " in text
    assert "SUPER HIT" in text
    assert "https://www.evocalrank.com/normal/746" in text


def test_format_count() -> None:
    assert weekly._format_count(999) == "999"
    assert weekly._format_count(48_4760) == "48.5万"
    assert weekly._format_count(123_456_789) == "1.2亿"


def test_clean_title_removes_unsupported_symbols() -> None:
    cleaned = weekly._clean_title("【洛天依】🔥测试♿曲✨")
    assert "洛天依" in cleaned and "测试" in cleaned
    assert "🔥" not in cleaned and "♿" not in cleaned
    assert "  " not in cleaned


def test_weekly_client_cache_and_urls() -> None:
    payload = load_payload()
    client = weekly.WeeklyClient()
    session = _FakeSession(payload)
    client._session = session  # type: ignore[assignment]

    async def run() -> weekly.WeeklyIssue:
        first = await client.get_issue()
        second = await client.get_issue()  # 命中缓存
        fixed = await client.get_issue(745)
        return first if first.ranknum == second.ranknum else fixed

    issue = asyncio.run(run())
    asyncio.run(client.close())
    assert issue.ranknum == 746
    assert session.calls[0].endswith("/data/info/latest.json")
    assert session.calls[-1].endswith("/data/rank_data/745.json")
    assert len(session.calls) == 2


def test_render_weekly_image(tmp_path: Path) -> None:
    issue = weekly.parse_issue(load_payload())
    output = tmp_path / "weekly.jpg"
    path = weekly.render_weekly_image(
        issue,
        top_n=5,
        covers={},
        output_path=output,
    )
    assert Path(path).is_file()
    assert Path(path).stat().st_size > 5000
    with Image.open(path) as image:
        assert image.mode == "RGB"
        assert image.width == weekly.IMAGE_WIDTH
        assert image.height > 600


def test_render_weekly_image_without_output_path() -> None:
    issue = weekly.parse_issue(load_payload())
    path = weekly.render_weekly_image(issue, top_n=3, covers={})
    assert Path(path).is_file()
    Path(path).unlink(missing_ok=True)
