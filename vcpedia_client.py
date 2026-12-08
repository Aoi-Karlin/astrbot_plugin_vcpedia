"""VCPedia（https://vcpedia.cn）MediaWiki Action API 异步客户端。

该模块只依赖 aiohttp，不依赖 AstrBot，方便独立测试与复用。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import aiohttp

DEFAULT_API_URL = "https://vcpedia.cn/api.php"
DEFAULT_USER_AGENT = (
    "AstrBotVCPediaTools/0.1 (https://vcpedia.cn; contact: example@example.com)"
)


class VCPediaError(Exception):
    """VCPedia API 请求失败或返回错误时抛出。"""


@dataclass
class PageData:
    """一个 VCPedia 条目的结构化数据。"""

    title: str
    pageid: int = 0
    fullurl: str = ""
    length: int = 0
    wikitext: str = ""
    extract: str = ""
    thumbnail: str = ""
    categories: list[str] = field(default_factory=list)


@dataclass
class SearchHit:
    """搜索结果条目。"""

    title: str
    snippet: str = ""
    pageid: int = 0
    size: int = 0


@dataclass
class SearchResult:
    """一次搜索的完整结果。"""

    hits: list[SearchHit] = field(default_factory=list)
    total_hits: int = 0


class _TTLCache:
    """极简 TTL 缓存（进程内，字典按插入顺序淘汰）。"""

    def __init__(self, ttl: float = 600.0, max_entries: int = 256) -> None:
        self._ttl = ttl
        self._max_entries = max_entries
        self._data: dict[Any, tuple[float, Any]] = {}

    def get(self, key: Any) -> Any | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: Any, value: Any) -> None:
        if len(self._data) >= self._max_entries:
            oldest = next(iter(self._data), None)
            if oldest is not None:
                self._data.pop(oldest, None)
        self._data[key] = (time.monotonic() + self._ttl, value)

    def clear(self) -> None:
        self._data.clear()


class VCPediaClient:
    """封装 VCPedia 常用 MediaWiki Action API 调用。"""

    def __init__(
        self,
        api_url: str = DEFAULT_API_URL,
        *,
        timeout: float = 10.0,
        user_agent: str = DEFAULT_USER_AGENT,
        cache_ttl: float = 600.0,
    ) -> None:
        self._api_url = api_url.strip() or DEFAULT_API_URL
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._headers = {"User-Agent": user_agent}
        self._session: aiohttp.ClientSession | None = None
        self._cache = _TTLCache(ttl=cache_ttl)

    # -- 生命周期 ---------------------------------------------------------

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

    # -- 底层请求 ---------------------------------------------------------

    async def _request(self, params: dict[str, Any]) -> dict[str, Any]:
        params = {
            **params,
            "format": "json",
            "formatversion": "2",
            "utf8": "1",
        }
        try:
            async with self._get_session().get(self._api_url, params=params) as resp:
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except aiohttp.ClientError as exc:
            raise VCPediaError(f"请求 VCPedia 失败：{exc}") from exc
        except Exception as exc:  # noqa: BLE001 - 统一包装为可读错误
            raise VCPediaError(f"解析 VCPedia 响应失败：{exc}") from exc

        if not isinstance(data, dict):
            raise VCPediaError("VCPedia 返回了非 JSON 对象响应。")
        if "error" in data:
            error = data["error"]
            info = error.get("info") if isinstance(error, dict) else str(error)
            raise VCPediaError(f"VCPedia API 错误：{info}")
        return data

    @staticmethod
    def _first_page(data: dict[str, Any]) -> dict[str, Any] | None:
        pages = data.get("query", {}).get("pages")
        if isinstance(pages, list):
            return pages[0] if pages else None
        if isinstance(pages, dict):
            return next(iter(pages.values()), None)
        return None

    # -- 页面 -------------------------------------------------------------

    async def get_page(self, title: str) -> PageData | None:
        """获取条目 wikitext、分类、导言与缩略图。页面不存在时返回 None。"""
        title = (title or "").strip()
        if not title:
            return None
        cache_key = ("page", title.casefold())
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        data = await self._request(
            {
                "action": "query",
                "prop": "revisions|categories|info|extracts|pageimages",
                "titles": title,
                "redirects": "1",
                "rvprop": "content",
                "rvslots": "main",
                "inprop": "url",
                "exintro": "1",
                "explaintext": "1",
                "cllimit": "max",
                "piprop": "thumbnail",
                "pithumbsize": "480",
            }
        )
        raw = self._first_page(data)
        if raw is None or raw.get("missing"):
            self._cache.set(cache_key, None)
            return None

        wikitext = ""
        revisions = raw.get("revisions") or []
        if revisions:
            slots = revisions[0].get("slots", {})
            wikitext = slots.get("main", {}).get("content", "") or ""

        page = PageData(
            title=raw.get("title", title),
            pageid=int(raw.get("pageid", 0) or 0),
            fullurl=raw.get("fullurl", ""),
            length=int(raw.get("length", 0) or 0),
            wikitext=wikitext,
            extract=(raw.get("extract") or "").strip(),
            thumbnail=(raw.get("thumbnail") or {}).get("source", "") or "",
            categories=[
                item.get("title", "")
                for item in raw.get("categories", [])
                if item.get("title")
            ],
        )
        self._cache.set(cache_key, page)
        return page

    # -- 搜索 -------------------------------------------------------------

    async def search(
        self,
        query: str,
        limit: int = 5,
        *,
        incategories: tuple[str, ...] = (),
        random_sort: bool = False,
    ) -> SearchResult:
        """搜索条目。

        Args:
            query: 搜索关键词；``random_sort`` 为真时可留空。
            limit: 结果条数上限。
            incategories: 只在这些分类内搜索（CirrusSearch incategory）。
            random_sort: 随机排序（用于“随机条目”）。
        """
        query = (query or "").strip()
        if random_sort:
            if not incategories:
                raise VCPediaError("随机排序需要至少一个分类。")
            search_text = " OR ".join(
                f'incategory:"{category}"' for category in incategories
            )
        else:
            search_text = query
        if not search_text:
            return SearchResult()

        cache_key = (
            "search",
            search_text.casefold(),
            min(max(limit, 1), 50),
            random_sort,
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        params: dict[str, Any] = {
            "action": "query",
            "list": "search",
            "srsearch": search_text,
            "srlimit": min(max(limit, 1), 50),
            "srnamespace": "0",
            "srprop": "" if random_sort else "snippet|size",
        }
        if random_sort:
            params["srsort"] = "random"

        data = await self._request(params)
        raw_hits = data.get("query", {}).get("search", []) or []
        result = SearchResult(
            hits=[
                SearchHit(
                    title=item.get("title", ""),
                    snippet=item.get("snippet", "") or "",
                    pageid=int(item.get("pageid", 0) or 0),
                    size=int(item.get("size", 0) or 0),
                )
                for item in raw_hits
                if item.get("title")
            ],
            total_hits=int(
                data.get("query", {}).get("searchinfo", {}).get("totalhits", 0) or 0
            ),
        )
        self._cache.set(cache_key, result)
        return result

    # -- 分类 -------------------------------------------------------------

    async def category_members(self, category: str, limit: int = 50) -> list[str]:
        """列出分类下的条目（最多 500 条）。"""
        category = _normalize_category(category)
        cache_key = ("cat_members", category.casefold(), min(max(limit, 1), 500))
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        data = await self._request(
            {
                "action": "query",
                "list": "categorymembers",
                "cmtitle": category,
                "cmlimit": str(min(max(limit, 1), 500)),
                "cmnamespace": "0",
                "cmtype": "page",
            }
        )
        titles = [
            item.get("title", "")
            for item in data.get("query", {}).get("categorymembers", []) or []
            if item.get("title")
        ]
        self._cache.set(cache_key, titles)
        return titles

    async def category_sizes(self, categories: list[str]) -> dict[str, int]:
        """批量查询分类的条目数，返回 ``{分类简称: 条目数}``。"""
        wanted = [_normalize_category(category) for category in categories]
        wanted = [category for category in wanted if category]
        if not wanted:
            return {}

        sizes: dict[str, int] = {}
        uncached: list[str] = []
        for category in wanted:
            cached = self._cache.get(("cat_size", category.casefold()))
            if cached is None:
                uncached.append(category)
            else:
                sizes[_category_display_key(category)] = int(cached)

        for start in range(0, len(uncached), 50):
            batch = uncached[start : start + 50]
            data = await self._request(
                {
                    "action": "query",
                    "prop": "categoryinfo",
                    "titles": "|".join(batch),
                }
            )
            pages = data.get("query", {}).get("pages", []) or []
            found: set[str] = set()
            for page in pages:
                title = page.get("title", "")
                info = page.get("categoryinfo") or {}
                if not title or not info:
                    continue
                size = int(info.get("pages", 0) or 0)
                key = _category_display_key(title)
                sizes[key] = size
                self._cache.set(("cat_size", title.casefold()), size)
                found.add(title)
            for category in batch:
                if category not in found:
                    sizes.setdefault(_category_display_key(category), 0)
        return sizes

    # -- 随机 -------------------------------------------------------------

    async def random_title_in_category(self, category: str) -> str | None:
        """在指定分类里随机取一个条目标题。"""
        result = await self.search(
            "",
            1,
            incategories=(category,),
            random_sort=True,
        )
        return result.hits[0].title if result.hits else None


def _normalize_category(category: str) -> str:
    category = (category or "").strip()
    if not category:
        return ""
    if not category.lower().startswith(("category:", "分类:")):
        category = f"Category:{category}"
    return category


def _category_display_key(category: str) -> str:
    """``Category:洛天依歌曲`` -> ``洛天依歌曲``。"""
    return category.split(":", 1)[-1].strip()
