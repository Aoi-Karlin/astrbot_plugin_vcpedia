"""VCPedia 的 B 站数据收集器客户端（助攻榜实时刷新用）。

VCPedia 页面里的 ``{{BilibiliCount}}`` 由 ``moegirlpedia.annangela.cn`` 上的
Bilibili 数据收集器提供数据，支持一次查询多个视频号（用 ``|`` 分隔），
并带 6 小时缓存与请求频率限制。这里只做小批量读取（助攻榜前几十条），
失败时静默降级，由调用方回退到快照数据。
"""

from __future__ import annotations

import re
import time
from typing import Any

import aiohttp

DEFAULT_COLLECTOR_URL = "https://moegirlpedia.annangela.cn/bilibiliCollector/video"
_COLLECTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
_VIDEO_ID_RE = re.compile(r"(BV[0-9A-Za-z]{10}|av\d+|\d+)", re.IGNORECASE)
BATCH_SIZE = 20
# 单次刷新的上限：后台热刷新默认 200 个候选，留一点余量
MAX_VIDEOS_PER_REFRESH = 240


def video_target(video_id: str) -> tuple[str, str] | None:
    """把视频号规范成 ``("aid", 数字)`` 或 ``("bvid", "BV...")``。"""
    match = _VIDEO_ID_RE.search(video_id or "")
    if not match:
        return None
    value = match.group(0)
    if value.lower().startswith("bv"):
        return "bvid", "BV" + value[2:]
    if value.lower().startswith("av"):
        return "aid", value[2:]
    return "aid", value


class AssistCollector:
    """批量查询 B 站视频播放量（带进程内短期缓存）。"""

    def __init__(
        self,
        url: str = DEFAULT_COLLECTOR_URL,
        *,
        timeout: float = 10.0,
        cache_ttl: float = 300.0,
    ) -> None:
        self._url = (url or DEFAULT_COLLECTOR_URL).strip()
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, int]] = {}
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                headers={
                    "User-Agent": _COLLECTOR_UA,
                    "Referer": "https://vcpedia.cn/",
                    "Accept": "application/json",
                },
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def fetch_views(self, video_ids: list[str]) -> dict[str, int]:
        """查询播放量，返回 ``{原视频号: 播放量}``。失败时返回已取到的部分。"""
        now = time.monotonic()
        results: dict[str, int] = {}
        pending: dict[str, list[tuple[str, str, str]]] = {"aid": [], "bvid": []}
        for video_id in video_ids[:MAX_VIDEOS_PER_REFRESH]:
            target = video_target(video_id)
            if target is None:
                continue
            cached = self._cache.get(video_id)
            if cached is not None and cached[0] > now:
                results[video_id] = cached[1]
                continue
            kind, value = target
            pending[kind].append((video_id, kind, value))

        for kind, items in pending.items():
            for offset in range(0, len(items), BATCH_SIZE):
                batch = items[offset : offset + BATCH_SIZE]
                values = {value for _, _, value in batch}
                fetched = await self._fetch_batch(kind, sorted(values))
                expires = time.monotonic() + self._cache_ttl
                for video_id, _, value in batch:
                    view = fetched.get(value)
                    if view is None:
                        continue
                    results[video_id] = view
                    self._cache[video_id] = (expires, view)
        return results

    async def _fetch_batch(self, kind: str, values: list[str]) -> dict[str, int]:
        """请求收集器，返回 ``{视频号: 播放量}``。"""
        if not values:
            return {}
        params = {kind: "|".join(values)}
        try:
            async with self._get_session().get(self._url, params=params) as response:
                response.raise_for_status()
                payload: Any = await response.json(content_type=None)
        except Exception:  # noqa: BLE001 - 增强功能，失败静默降级
            return {}
        if not isinstance(payload, dict):
            return {}
        videos = payload.get("query", {}).get("videos", {}).get(kind, {}) or {}
        if not isinstance(videos, dict):
            return {}
        views: dict[str, int] = {}
        for key, item in videos.items():
            if not isinstance(item, dict):
                continue
            data = item.get("data") or {}
            view = data.get("view")
            if not isinstance(view, int):
                continue
            normalized = key if kind == "aid" else f"BV{key}"
            views[normalized] = view
        return views
