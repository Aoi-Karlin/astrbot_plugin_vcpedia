"""哔哩哔哩视频数据（可选增强功能）。

歌曲条目里通常记录了 bilibili 视频 ID（``av170971`` / ``BV1Jx411F7tf``），
通过公开的 web 接口可以拿到实时播放量、点赞数，用作歌曲卡的补充信息。
接口失败时静默降级，不影响主功能。
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

import aiohttp

_VIEW_API = "https://api.bilibili.com/x/web-interface/view"
_VIDEO_ID_RE = re.compile(r"(BV[0-9A-Za-z]{10}|av\d+)", re.I)
_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


@dataclass
class VideoStats:
    """视频实时数据。"""

    bvid: str = ""
    aid: int = 0
    title: str = ""
    view: int = 0
    like: int = 0
    danmaku: int = 0


def extract_video_id(text: str | None) -> str | None:
    """从 ``av170971`` / ``BV1xx...`` / 任意包含视频号的文本中取出视频号。"""
    if not text:
        return None
    match = _VIDEO_ID_RE.search(text)
    return match.group(1) if match else None


def normalize_video_id(video_id: str) -> tuple[str, str] | None:
    """把视频号规范成 ``("bvid", "BV...")`` 或 ``("aid", "170971")``。"""
    cleaned = (video_id or "").strip()
    match = _VIDEO_ID_RE.search(cleaned)
    if not match:
        return None
    value = match.group(1)
    if value.lower().startswith("bv"):
        return "bvid", "BV" + value[2:]
    return "aid", value[2:]


class BilibiliClient:
    """极简 bilibili 视频数据客户端（带 TTL 缓存）。"""

    def __init__(
        self,
        *,
        timeout: float = 5.0,
        cache_ttl: float = 300.0,
    ) -> None:
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, VideoStats | None]] = {}
        self._session: aiohttp.ClientSession | None = None
        self._headers = {
            "User-Agent": _BROWSER_UA,
            "Referer": "https://www.bilibili.com/",
        }

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                headers=self._headers,
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def video_stats(self, video_id: str) -> VideoStats | None:
        """查询视频实时数据；失败或视频不存在时返回 None。"""
        normalized = normalize_video_id(video_id)
        if normalized is None:
            return None
        kind, value = normalized

        cached = self._cache.get(value)
        if cached is not None and time.monotonic() < cached[0]:
            return cached[1]

        params = {kind: value}
        stats: VideoStats | None = None
        try:
            async with self._get_session().get(_VIEW_API, params=params) as resp:
                resp.raise_for_status()
                payload = await resp.json(content_type=None)
            if isinstance(payload, dict) and payload.get("code") == 0:
                data = payload.get("data") or {}
                stat = data.get("stat") or {}
                stats = VideoStats(
                    bvid=data.get("bvid", "") or "",
                    aid=int(data.get("aid", 0) or 0),
                    title=data.get("title", "") or "",
                    view=int(stat.get("view", 0) or 0),
                    like=int(stat.get("like", 0) or 0),
                    danmaku=int(stat.get("danmaku", 0) or 0),
                )
        except Exception:  # noqa: BLE001 - 增强功能，失败静默降级
            stats = None

        self._cache[value] = (time.monotonic() + self._cache_ttl, stats)
        return stats
