"""AstrBot 插件：VCPedia 中文V家百科助手。

为中文 V 家（VOCALOID / ACE Studio / Synthesizer V 等）主题的机器人提供：
- 歌曲资料卡（演唱、P主、投稿时间、殿堂/传说/神话荣誉、bilibili 播放）
- 虚拟歌手资料卡（生日倒计时、声源、代表色、收录歌曲数）
- 今日 V 家（今日寿星 + 今日投稿曲）
- 殿堂 / 传说 / 神话曲统计与神话曲名单
- P主 资料卡（B站主页、荣誉曲数量、代表作）
- 助攻榜（距 10万 / 100万 / 1000万 播放还差一点的曲子）
- 中V周刊榜单图片
- 随机殿堂曲 / 随机歌姬
- VCPedia 条目搜索

数据来自 VCPedia（https://vcpedia.cn）的 MediaWiki Action API，
助攻榜另使用 VCPedia 页面同款的 B 站数据收集器取实时播放量。
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from collections.abc import AsyncGenerator
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

try:  # AstrBot >= 4.4 的“贪婪参数”：把剩余文本整体作为一个参数
    from astrbot.core.star.filter.command import GreedyStr
except ImportError:  # pragma: no cover - 兼容旧版本，多词标题只能取第一个词

    class GreedyStr(str):  # type: ignore[no-redef]
        """旧版本 AstrBot 的降级占位类型。"""


from . import assist, assist_builder, cards, producers, weekly
from .bilibili import BilibiliClient, extract_video_id
from .collector import DEFAULT_COLLECTOR_URL, AssistCollector
from .vcpedia_client import (
    DEFAULT_API_URL,
    DEFAULT_USER_AGENT,
    PageData,
    VCPediaClient,
    VCPediaError,
)
from .wiki_parser import (
    ENGINE_DISPLAY,
    HONOR_ENGINES,
    HONOR_LEVELS,
    display_title,
    is_disambiguation,
    looks_like_character,
    normalize_title_input,
    parse_songbox,
)

PLUGIN_DIR = Path(__file__).resolve().parent
CHARACTER_DATA_FILE = PLUGIN_DIR / "data" / "characters.json"
ASSIST_DATA_FILE = PLUGIN_DIR / "data" / "assist.json"
PRODUCERS_DATA_FILE = PLUGIN_DIR / "data" / "producers.json"

# 北京时间（中国不使用夏令时，固定 +8 即可，避免 Windows 缺少 tzdata）
CHINA_TZ = timezone(timedelta(hours=8))

MYTH_LEVEL = "神话曲"
_BILIBILI_ID_IN_WIKITEXT_RE = re.compile(
    r"(?:bilibili\.com/video/|bb_id\s*=\s*)(av\d+|BV[0-9A-Za-z]{10})",
    re.IGNORECASE,
)
# v家 / vc 指令组已有的子指令与别名；用于识别“vc 开头但不存在的指令”
_VC_SUBCOMMAND_NAMES = (
    "歌曲",
    "song",
    "歌",
    "歌手",
    "singer",
    "角色",
    "P主",
    "p主",
    "producer",
    "创作者",
    "今日",
    "today",
    "荣誉",
    "honor",
    "殿堂",
    "助攻",
    "assist",
    "周刊",
    "weekly",
    "随机",
    "random",
    "搜索",
    "search",
    "帮助",
    "help",
)
_VC_UNKNOWN_COMMAND_RE = re.compile(
    r"^(?:vc|v家)(?=\s|$)"
    r"(?!\s*(?:"
    + "|".join(re.escape(name) for name in _VC_SUBCOMMAND_NAMES)
    + r")(?=\s|$))"
)


class VCPediaPlugin(Star):
    """VCPedia 中文V家百科助手插件。"""

    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config

        api_url = str(config.get("api_url", DEFAULT_API_URL) or DEFAULT_API_URL)
        site_url = str(config.get("site_url", "https://vcpedia.cn") or "").rstrip("/")
        self._site_url = site_url or "https://vcpedia.cn"
        self._max_summary = int(config.get("max_summary_length", 220) or 220)
        self._search_limit = int(config.get("search_limit", 5) or 5)
        self._today_sample = int(config.get("today_sample_size", 5) or 5)
        self._client = VCPediaClient(
            api_url,
            timeout=float(config.get("request_timeout", 10) or 10),
            user_agent=str(
                config.get("user_agent", DEFAULT_USER_AGENT) or DEFAULT_USER_AGENT
            ),
            cache_ttl=float(config.get("cache_ttl", 600) or 600),
        )
        self._bilibili: BilibiliClient | None = None
        if bool(config.get("bilibili_stats", True)):
            self._bilibili = BilibiliClient(
                timeout=float(config.get("bilibili_timeout", 5) or 5),
            )
        self._characters: list[dict] = []
        self._alias_index: dict[str, str] = {}
        self._load_characters()

        # P主 数据（VCPedia 创作者列表 + 荣誉曲统计）
        self._producer_data = producers.load_producers(PRODUCERS_DATA_FILE)
        if self._producer_data is None:
            logger.warning(
                "未找到 P主 数据 %s，可运行 scripts/build_assist.py --producers-only 生成。",
                PRODUCERS_DATA_FILE,
            )

        # 助攻榜：快照 + 可选的实时播放量刷新
        self._assist_data = assist.load_assist_data(ASSIST_DATA_FILE)
        if self._assist_data is None:
            logger.warning(
                "未找到助攻榜数据 %s，可运行 scripts/build_assist.py 生成。",
                ASSIST_DATA_FILE,
            )
        self._assist_top_n = int(config.get("assist_top_n", 10) or 10)
        self._assist_refresh_count = int(config.get("assist_refresh_count", 40) or 40)
        self._assist_cache_ttl = float(
            config.get("assist_refresh_interval", 300) or 300
        )
        self._assist_cache: dict[str, tuple[float, list[assist.AssistEntry], bool]] = {}
        self._collector: AssistCollector | None = None
        if bool(config.get("assist_refresh_views", True)):
            self._collector = AssistCollector(
                str(config.get("assist_collector_url", DEFAULT_COLLECTOR_URL)),
                timeout=float(config.get("assist_collector_timeout", 10) or 10),
            )

        # 助攻榜后台维护：定期刷新候选播放量 + 自动重建候选池
        self._assist_auto_refresh = bool(config.get("assist_auto_refresh", True))
        self._assist_hot_count = int(config.get("assist_hot_refresh_count", 200) or 200)
        self._assist_bg_interval = (
            max(float(config.get("assist_bg_interval_minutes", 30) or 30), 1) * 60
        )
        self._assist_rebuild_hours = max(
            float(config.get("assist_rebuild_hours", 24) or 24), 1
        )
        self._assist_rebuild_workers = int(config.get("assist_rebuild_workers", 3) or 3)
        self._assist_bg_task: asyncio.Task | None = None
        self._assist_last_hot_refresh = 0.0
        if self._assist_auto_refresh:
            self._ensure_assist_background_task()

        # 中V周刊（eVocalRank 数据 + Pillow 渲染图片）
        self._weekly = weekly.WeeklyClient(
            str(
                config.get("weekly_base_url", weekly.DEFAULT_BASE_URL)
                or weekly.DEFAULT_BASE_URL
            ),
            timeout=float(config.get("weekly_timeout", 15) or 15),
            cache_ttl=float(config.get("weekly_cache_ttl", 600) or 600),
        )
        self._weekly_top_n = int(config.get("weekly_top_n", 20) or 20)
        self._weekly_with_covers = bool(config.get("weekly_with_covers", True))

        logger.info(
            "VCPedia 插件已初始化：%s 个角色数据，助攻榜 %s，后台刷新 %s，接口 %s",
            len(self._characters),
            "已加载" if self._assist_data else "未生成",
            "开启" if self._assist_auto_refresh else "关闭",
            api_url,
        )

    # ------------------------------------------------------------------
    # 生命周期与数据
    # ------------------------------------------------------------------

    async def terminate(self) -> None:
        """插件卸载/停用时关闭 HTTP 会话并停止后台任务。"""
        await self._client.close()
        if self._bilibili is not None:
            await self._bilibili.close()
        if self._collector is not None:
            await self._collector.close()
        await self._weekly.close()
        if self._assist_bg_task is not None:
            self._assist_bg_task.cancel()
            try:
                await self._assist_bg_task
            except (asyncio.CancelledError, Exception):  # noqa: B014
                pass
            self._assist_bg_task = None

    def _load_characters(self) -> None:
        """加载本地角色/生日数据，并建立别名索引。"""
        try:
            payload = json.loads(CHARACTER_DATA_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            logger.warning(
                "未找到角色数据文件 %s，今日生日功能不可用。", CHARACTER_DATA_FILE
            )
            return
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("读取角色数据失败：%s", exc)
            return

        characters = payload.get("characters") or []
        if not isinstance(characters, list):
            logger.error("角色数据格式错误：characters 不是列表。")
            return
        self._characters = [item for item in characters if item.get("title")]
        for item in self._characters:
            title = str(item.get("title", "")).strip()
            names = [title, *[str(alias) for alias in item.get("aliases") or []]]
            for name in names:
                key = self._alias_key(name)
                if key and key not in self._alias_index:
                    self._alias_index[key] = title

    @staticmethod
    def _alias_key(name: str) -> str:
        return re.sub(r"[\s\u3000]+", "", (name or "")).casefold()

    @staticmethod
    def _today() -> date:
        return datetime.now(CHINA_TZ).date()

    # ------------------------------------------------------------------
    # 查询逻辑
    # ------------------------------------------------------------------

    async def _search_song_page(self, query: str) -> PageData | None:
        result = await self._client.search(query, limit=self._search_limit)
        for hit in result.hits[:5]:
            candidate = await self._client.get_page(hit.title)
            if (
                candidate is not None
                and not is_disambiguation(candidate.categories)
                and cards.looks_like_song_page(candidate)
            ):
                return candidate
        return None

    async def _resolve_song(self, raw: str) -> tuple[PageData | None, str | None]:
        """把用户输入解析成歌曲页面；失败时返回可读的提示文本。"""
        query = normalize_title_input(raw)
        if not query:
            return None, "请告诉我歌曲名，例如：「歌曲 千年食谱颂」"

        page = await self._client.get_page(query)
        if page is not None:
            if is_disambiguation(page.categories):
                return None, cards.format_disambiguation(page)
            if cards.looks_like_song_page(page):
                return page, None
            if looks_like_character(page.wikitext, page.categories):
                return None, (
                    f"「{page.title}」是虚拟歌手条目，"
                    f"试试「歌手 {display_title(page.title)}」"
                )

        found = await self._search_song_page(query)
        if found is not None:
            return found, None

        if page is not None:
            summary = (page.extract or "").strip()
            hint = f"「{page.title}」看起来不是歌曲条目。"
            if summary:
                hint += "\n" + summary[:120]
            if page.fullurl:
                hint += f"\n{page.fullurl}"
            return None, hint
        return (
            None,
            f"VCPedia 没有找到歌曲「{query}」。\n"
            "可以换个写法，或先用「搜索 <关键词>」找找看。",
        )

    async def _search_character_page(self, query: str) -> PageData | None:
        result = await self._client.search(query, limit=self._search_limit)
        for hit in result.hits[:5]:
            candidate = await self._client.get_page(hit.title)
            if candidate is not None and looks_like_character(
                candidate.wikitext, candidate.categories
            ):
                return candidate
        return None

    async def _resolve_character(self, raw: str) -> tuple[PageData | None, str | None]:
        """把用户输入解析成虚拟歌手/角色页面。"""
        query = normalize_title_input(raw)
        if not query:
            return None, "请告诉我名字，例如：「歌手 洛天依」"

        aliased = self._alias_index.get(self._alias_key(query))
        page = await self._client.get_page(aliased or query)
        if page is not None and not is_disambiguation(page.categories):
            if looks_like_character(page.wikitext, page.categories):
                return page, None
            if cards.looks_like_song_page(page):
                return None, (
                    f"「{page.title}」是歌曲条目，"
                    f"试试「歌曲 {display_title(page.title)}」"
                )

        found = await self._search_character_page(query)
        if found is not None:
            return found, None
        return (
            None,
            f"VCPedia 没有找到虚拟歌手「{query}」。\n"
            "可以换个名字，或用「搜索 <关键词>」找找看。",
        )

    async def _search_producer_page(self, query: str) -> PageData | None:
        result = await self._client.search(query, limit=self._search_limit)
        for hit in result.hits[:5]:
            candidate = await self._client.get_page(hit.title)
            if candidate is not None and producers.parse_producer_page(
                candidate.wikitext
            ):
                return candidate
        return None

    async def _resolve_producer(
        self, raw: str
    ) -> tuple[PageData | None, producers.Producer | None, str | None]:
        """解析 P主：先查本地数据，再退回 VCPedia 页面/搜索。"""
        query = normalize_title_input(raw)
        if not query:
            return None, None, "请告诉我 P主 名字，例如：「P主 ilem」"
        local = self._producer_data.resolve(query) if self._producer_data else None
        page: PageData | None = None
        if local is not None and local.article:
            page = await self._client.get_page(local.article)
        elif local is None:
            page = await self._client.get_page(query)
        if page is not None and is_disambiguation(page.categories):
            return None, local, cards.format_disambiguation(page)
        if page is not None and not producers.parse_producer_page(page.wikitext):
            page = None
        if page is None and local is None:
            page = await self._search_producer_page(query)
        if local is None and page is not None:
            local = producers.Producer(
                name=display_title(page.title),
                article=page.title,
            )
        if local is None and page is None:
            return (
                None,
                None,
                f"VCPedia 没有找到 P主「{query}」。\n"
                "可以换个名字，或用「搜索 <关键词>」找找看。",
            )
        return page, local, None

    async def _producer_card(self, raw: str) -> str:
        page, local, hint = await self._resolve_producer(raw)
        if hint:
            return hint
        assert local is not None
        fields = producers.parse_producer_page(page.wikitext) if page else {}
        links = producers.producer_links(fields)
        bilibili_url = local.bilibili_url or links.get("B站", "")
        name = fields.get("name") or local.name
        summary = ""
        page_url = ""
        if page is not None:
            summary = page.extract or ""
            page_url = page.fullurl
        if not summary:
            summary = local.intro
        return cards.format_producer_card(
            name=name,
            aliases=local.aliases,
            bilibili_url=bilibili_url,
            honors=local.honors,
            songs=local.songs,
            fields=fields,
            summary=summary,
            page_url=page_url,
            max_summary=self._max_summary,
        )

    @staticmethod
    def _video_id(page: PageData) -> str | None:
        box = parse_songbox(page.wikitext)
        video_id = extract_video_id(box.get("bb_id"))
        if video_id:
            return video_id
        match = _BILIBILI_ID_IN_WIKITEXT_RE.search(page.wikitext)
        return match.group(1) if match else None

    async def _bilibili_stats(self, page: PageData) -> tuple[int | None, int | None]:
        """查询歌曲在 bilibili 的实时播放/点赞数（失败时返回 (None, None)）。"""
        if self._bilibili is None:
            return None, None
        video_id = self._video_id(page)
        if not video_id:
            return None, None
        stats = await self._bilibili.video_stats(video_id)
        if stats is None:
            return None, None
        return stats.view, stats.like

    async def _song_card(
        self, page: PageData | None, *, random_pick: bool = False
    ) -> str:
        if page is None:
            return "没有找到相关歌曲。"
        views, likes = await self._bilibili_stats(page)
        prefix = "🎲 随机殿堂曲" if random_pick else "🎵"
        return cards.format_song_card(
            page,
            views=views,
            likes=likes,
            max_summary=self._max_summary,
            prefix=prefix,
        )

    async def _character_song_count(self, page: PageData) -> int:
        name = display_title(page.title)
        category = f"{name}歌曲"
        try:
            sizes = await self._client.category_sizes([f"Category:{category}"])
        except VCPediaError:
            return 0
        return int(sizes.get(category, 0) or 0)

    async def _character_card(self, page: PageData) -> str:
        count = await self._character_song_count(page)
        return cards.format_character_card(
            page,
            song_count=count or None,
            today=self._today(),
            max_summary=self._max_summary,
        )

    async def _honor_stats(self) -> dict[str, dict[str, int]]:
        categories = [
            f"Category:{engine}中文{level}"
            for engine in HONOR_ENGINES
            for level in HONOR_LEVELS
        ]
        sizes = await self._client.category_sizes(categories)
        stats: dict[str, dict[str, int]] = {}
        for engine in HONOR_ENGINES:
            levels: dict[str, int] = {}
            for level in HONOR_LEVELS:
                number = int(sizes.get(f"{engine}中文{level}", 0) or 0)
                if number:
                    levels[level] = number
            if levels:
                stats[ENGINE_DISPLAY.get(engine, engine)] = levels
        return stats

    async def _myth_list(self) -> dict[str, list[str]]:
        categories = {
            engine: f"Category:{engine}中文{MYTH_LEVEL}" for engine in HONOR_ENGINES
        }
        sizes = await self._client.category_sizes(list(categories.values()))
        candidates = [
            engine
            for engine in HONOR_ENGINES
            if int(sizes.get(f"{engine}中文{MYTH_LEVEL}", 0) or 0) > 0
        ]
        results = await asyncio.gather(
            *(
                self._client.category_members(categories[engine], limit=100)
                for engine in candidates
            ),
            return_exceptions=True,
        )
        myths: dict[str, list[str]] = {}
        for engine, titles in zip(candidates, results, strict=False):
            if isinstance(titles, BaseException) or not titles:
                continue
            myths[ENGINE_DISPLAY.get(engine, engine)] = sorted(titles)
        return myths

    async def _today_payload(self) -> tuple[list[dict], list[str]]:
        now = self._today()
        birthdays = [
            item
            for item in self._characters
            if item.get("month") == now.month and item.get("day") == now.day
        ]
        category = f"{now.month}月{now.day}日投稿的音乐作品"
        try:
            songs = await self._client.category_members(
                f"Category:{category}", limit=500
            )
        except VCPediaError as exc:
            logger.warning("查询今日投稿歌曲失败：%s", exc)
            songs = []
        return birthdays, songs

    async def _random_song(self) -> PageData | None:
        """随机殿堂曲：按各引擎的殿堂曲数量加权，再在对应分类内随机取一首。"""
        categories = [f"{engine}中文殿堂曲" for engine in HONOR_ENGINES]
        sizes = await self._client.category_sizes(
            [f"Category:{category}" for category in categories]
        )
        weighted = [
            (category, int(sizes.get(category, 0) or 0))
            for category in categories
            if int(sizes.get(category, 0) or 0) > 0
        ]
        if not weighted:
            return None
        category = random.choices(
            [item[0] for item in weighted],
            weights=[item[1] for item in weighted],
            k=1,
        )[0]
        title = await self._client.random_title_in_category(category)
        if not title:
            return None
        return await self._client.get_page(title)

    async def _random_character(self) -> PageData | None:
        if not self._characters:
            return None
        item = random.choice(self._characters)
        page = await self._client.get_page(str(item["title"]))
        return page

    # ------------------------------------------------------------------
    # 助攻榜
    # ------------------------------------------------------------------

    def _ensure_assist_background_task(self) -> None:
        """确保后台维护任务已启动（插件在事件循环中加载时才能创建任务）。"""
        if not self._assist_auto_refresh:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # 非事件循环环境（如单元测试），等第一次指令时再启动
        task = self._assist_bg_task
        if task is not None and not task.done() and task.get_loop() is loop:
            return
        if task is not None and not task.done():
            # 旧任务挂在别的 loop 上（例如插件在临时 loop 里加载过），取消掉重开
            task.cancel()
        self._assist_bg_task = loop.create_task(self._assist_background_loop())
        logger.info("助攻榜后台维护任务已启动。")

    async def _assist_background_loop(self) -> None:
        """后台维护助攻榜。

        - 每 ``assist_bg_interval_minutes`` 分钟刷新一批“接近门槛”候选的播放量；
        - 快照超过 ``assist_rebuild_hours`` 小时时，在后台线程重建候选池
          （从 VCPedia 荣誉分类/周刊重新发现候选，不阻塞聊天指令）。
        """
        start_delay = float(self.config.get("assist_bg_start_delay", 60) or 60)
        logger.info(
            "助攻榜后台维护开始运行（刷新间隔 %.0f 分钟，重建间隔 %.0f 小时）。",
            self._assist_bg_interval / 60,
            self._assist_rebuild_hours,
        )
        await asyncio.sleep(max(start_delay, 0))
        while True:
            try:
                await self._assist_hot_refresh()
                await self._assist_maybe_rebuild()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 后台任务不能崩
                logger.warning("助攻榜后台维护失败：%s", exc)
            await asyncio.sleep(self._assist_bg_interval)

    async def _assist_hot_refresh(self) -> int:
        """刷新“接近门槛”候选的播放量，返回更新条数。"""
        if self._assist_data is None or self._collector is None:
            return 0
        hot: list[assist.AssistEntry] = []
        for level in assist.LEVELS:
            node = self._assist_data.levels.get(level)
            if node is not None:
                hot.extend(assist.hot_entries(node))
        hot.sort(key=lambda entry: entry.view, reverse=True)
        batch = hot[: max(self._assist_hot_count, 1)]
        if not batch:
            return 0
        try:
            views = await self._collector.fetch_views([entry.id for entry in batch])
        except Exception as exc:  # noqa: BLE001
            logger.warning("助攻榜后台刷新播放量失败：%s", exc)
            return 0
        updated = 0
        for entry in batch:
            view = views.get(entry.id)
            if view is None:
                continue
            entry.view = view
            updated += 1
        if updated:
            self._assist_cache.clear()
            self._assist_last_hot_refresh = time.monotonic()
            logger.info("助攻榜后台刷新了 %s 个候选的播放量。", updated)
        return updated

    async def _assist_maybe_rebuild(self) -> None:
        """快照过期时在后台线程重建候选池。"""
        if self._assist_data is not None:
            try:
                moment = datetime.fromisoformat(self._assist_data.generated_at)
                age = (datetime.now(moment.tzinfo) - moment).total_seconds()
            except ValueError:
                age = float("inf")
            if age < self._assist_rebuild_hours * 3600:
                return
        margin = self._assist_data.margin_percent if self._assist_data else 20
        logger.info("助攻榜快照较旧，开始在后台重建候选池…")
        await asyncio.to_thread(
            assist_builder.build,
            margin,
            max(self._assist_top_n * 6, 60),
            16,
            False,
            self._assist_rebuild_workers,
            ASSIST_DATA_FILE,
        )
        fresh = assist.load_assist_data(ASSIST_DATA_FILE)
        if fresh is not None:
            self._assist_data = fresh
            self._assist_cache.clear()
        # 后台重建时也会顺带更新 P主 数据
        producer_data = producers.load_producers(PRODUCERS_DATA_FILE)
        if producer_data is not None:
            self._producer_data = producer_data
            logger.info("P主 数据已更新：%s 位", len(producer_data.producers))
        logger.info(
            "助攻榜候选池已更新：%s",
            ", ".join(
                f"{level} {len(node.candidates)}"
                for level, node in (fresh.levels.items() if fresh else [])
            )
            or "无数据",
        )

    async def _assist_entries(
        self, level: str
    ) -> tuple[list[assist.AssistEntry], bool]:
        """取某等级的助攻条目，并实时刷新展示条目的播放量。"""
        if self._assist_data is None:
            return [], False
        now = time.monotonic()
        cached = self._assist_cache.get(level)
        if cached is not None and cached[0] > now:
            return cached[1], cached[2]

        node = self._assist_data.levels.get(level)
        if node is None:
            return [], False
        limit = max(self._assist_refresh_count, self._assist_top_n)
        band = assist.band_entries(node)
        candidates = band[:limit]

        refreshed = False
        if self._collector is not None and candidates:
            try:
                views = await self._collector.fetch_views(
                    [item.id for item in candidates]
                )
            except Exception as exc:  # noqa: BLE001 - 刷新失败降级到快照
                logger.warning("助攻榜刷新播放量失败：%s", exc)
                views = {}
            if views:
                refreshed = True
                candidates = [
                    assist.AssistEntry(
                        id=item.id,
                        title=item.title,
                        view=views.get(item.id, item.view),
                        url=item.url,
                        engine=item.engine,
                    )
                    for item in candidates
                ]

        entries = [item for item in candidates if item.view < node.threshold]
        entries.sort(key=lambda item: item.view, reverse=True)
        if len(entries) < self._assist_top_n:
            # 实时刷新后有条目刚达成荣誉时，用区间内后面的候选补足展示条数
            seen = {item.id for item in entries}
            for item in band[limit:]:
                if item.id not in seen:
                    entries.append(item)
                if len(entries) >= self._assist_top_n:
                    break
        self._assist_cache[level] = (
            now + self._assist_cache_ttl,
            entries,
            refreshed,
        )
        return entries, refreshed

    async def _assist_text(self, level_input: str | None) -> str:
        self._ensure_assist_background_task()
        level = assist.normalize_level(level_input)
        if level is None:
            return "助攻榜分「殿堂 / 传说 / 神话」三级，例如：「助攻 传说」。"
        if self._assist_data is None:
            return assist.format_no_data()
        entries, refreshed = await self._assist_entries(level)
        return assist.format_assist(
            self._assist_data,
            level,
            entries=entries,
            top_n=self._assist_top_n,
            refreshed=refreshed,
        )

    # ------------------------------------------------------------------
    # 中V周刊
    # ------------------------------------------------------------------

    async def _get_weekly_issue(self, raw: str | None) -> weekly.WeeklyIssue:
        """解析期数参数：留空=最新，数字=指定期，「上期」=最新一期前一期。"""
        text = (raw or "").strip()
        if not text:
            return await self._weekly.get_issue()
        if text.isdigit():
            return await self._weekly.get_issue(int(text))
        if text in ("上期", "上一期", "上", "prev"):
            latest = await self._weekly.get_issue()
            if latest.ranknum <= 1:
                raise weekly.WeeklyError("已经是第 1 期，没有上一期了")
            return await self._weekly.get_issue(latest.ranknum - 1)
        raise weekly.WeeklyError(
            "期数格式不对，例如：「周刊」「周刊 746」「周刊 上期」"
        )

    async def _weekly_image(self, issue: weekly.WeeklyIssue) -> str:
        """渲染周刊图片，返回图片路径。"""
        entries = issue.entries[: self._weekly_top_n]
        covers: dict[str, bytes] = {}
        if self._weekly_with_covers:
            try:
                covers = await self._weekly.fetch_covers(entries)
            except Exception as exc:  # noqa: BLE001 - 封面失败不影响主图
                logger.warning("周刊封面下载失败：%s", exc)
                covers = {}
        return await asyncio.to_thread(
            weekly.render_weekly_image,
            issue,
            top_n=self._weekly_top_n,
            covers=covers,
        )

    async def _weekly_text(self, raw: str | None = None) -> str:
        """周刊文字摘要（LLM Tool 与图片失败时的降级）。"""
        issue = await self._get_weekly_issue(raw)
        return weekly.format_weekly_summary(issue, top_n=min(self._weekly_top_n, 10))

    # ------------------------------------------------------------------
    # LLM Tools
    # ------------------------------------------------------------------

    @filter.llm_tool(name="vcpedia_song_info")
    async def tool_song_info(self, event: AstrMessageEvent, title: str) -> str:
        """查询 VCPedia（中文V家百科）上的歌曲资料卡，包含演唱者、P主/UP主、投稿时间、殿堂/传说/神话荣誉、bilibili 链接与简介。用户询问某首中文V家歌曲的信息时优先使用。

        Args:
            title(string): 歌曲名称，例如「千年食谱颂」「普通DISCO」。
        """
        try:
            page, hint = await self._resolve_song(title)
            if page is None:
                return hint or f"没有找到歌曲「{title}」。"
            return await self._song_card(page)
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    @filter.llm_tool(name="vcpedia_character_info")
    async def tool_character_info(self, event: AstrMessageEvent, name: str) -> str:
        """查询 VCPedia（中文V家百科）上的虚拟歌手/角色资料，包含生日、所属企划、声源、代表色、引擎与简介。用户询问中文V家歌姬/虚拟歌手资料时使用。

        Args:
            name(string): 虚拟歌手或角色名，例如「洛天依」「乐正绫」「赤羽」。
        """
        try:
            page, hint = await self._resolve_character(name)
            if page is None:
                return hint or f"没有找到虚拟歌手「{name}」。"
            return await self._character_card(page)
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    @filter.llm_tool(name="vcpedia_producer")
    async def tool_producer(self, event: AstrMessageEvent, name: str) -> str:
        """查询 VCPedia（中文V家百科）上的 P主 / 创作者资料卡，包含 B 站主页、别称、活跃年份、歌曲风格、殿堂/传说/神话荣誉曲数量与代表作。用户询问某位 P主、UP主、词曲作者时使用。

        Args:
            name(string): P主 名字，例如「ilem」「JUSF周存」「纯白」。
        """
        try:
            return await self._producer_card(name)
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    @filter.llm_tool(name="vcpedia_today")
    async def tool_today(self, event: AstrMessageEvent) -> str:
        """查询今天的中文V家动态：今天生日的虚拟歌手，以及今天投稿的中文V家歌曲。用户询问“今天V家有什么”“今天是谁生日”时使用。"""
        try:
            birthdays, songs = await self._today_payload()
            return cards.format_today(
                self._today(),
                birthdays,
                songs,
                sample_size=self._today_sample,
                site_url=self._site_url,
            )
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    @filter.llm_tool(name="vcpedia_honor_stats")
    async def tool_honor_stats(self, event: AstrMessageEvent, level: str = "") -> str:
        """查询中文V家荣誉曲（殿堂曲/传说曲/神话曲）统计；level 填「神话」时返回神话曲完整名单。

        Args:
            level(string): 可选。填「神话」返回神话曲名单，留空或「统计」返回各引擎统计。
        """
        try:
            if "神话" in (level or ""):
                myths = await self._myth_list()
                return cards.format_myth_list(myths)
            stats = await self._honor_stats()
            return cards.format_honor_stats(stats)
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    @filter.llm_tool(name="vcpedia_random_song")
    async def tool_random_song(self, event: AstrMessageEvent) -> str:
        """随机推荐一首中文V家殿堂曲（播放量 10 万以上的知名曲目），返回歌曲资料卡。用户想随便听/看一首中文V家名曲时使用。"""
        try:
            page = await self._random_song()
            if page is None:
                return "暂时没有找到可推荐的殿堂曲。"
            return await self._song_card(page, random_pick=True)
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    @filter.llm_tool(name="vcpedia_assist")
    async def tool_assist(self, event: AstrMessageEvent, level: str = "") -> str:
        """查询中文V家的「助攻榜」：列出播放量还差一点就达成殿堂曲（10万）/传说曲（100万）/神话曲（1000万）的曲目，方便去补播放量助攻。用户询问“有哪些歌快殿堂/传说了”“有什么可以助攻的曲子”时使用。

        Args:
            level(string): 可选。殿堂 / 传说 / 神话，默认殿堂。
        """
        try:
            return await self._assist_text(level)
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia 助攻榜查询异常：%s", exc)
            return "查询助攻榜时出现未知错误，请稍后再试。"

    @filter.llm_tool(name="vcpedia_weekly")
    async def tool_weekly(self, event: AstrMessageEvent, issue: str = "") -> str:
        """查询中V周刊（周刊虚拟歌手中文曲排行榜）的榜单摘要，包含期数、发布时间、统计区间与排名靠前的曲目。用户询问“中V周刊/周刊排行榜/最近一期周刊”时使用。

        Args:
            issue(string): 可选。期数如「746」；留空为最新一期，「上期」为上一期。
        """
        try:
            return await self._weekly_text(issue)
        except weekly.WeeklyError as exc:
            return f"查询周刊失败：{exc}"
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia 周刊查询异常：%s", exc)
            return "查询周刊时出现未知错误，请稍后再试。"

    @filter.llm_tool(name="vcpedia_search")
    async def tool_search(self, event: AstrMessageEvent, query: str) -> str:
        """在 VCPedia（中文V家百科）中搜索条目，返回标题、摘要与提示。适合在不确认确切条目标题时先搜索。

        Args:
            query(string): 搜索关键词，例如「洛天依」「殿堂曲」「某个P主」。
        """
        try:
            result = await self._client.search(query, limit=self._search_limit)
            return cards.format_search(query, result)
        except VCPediaError as exc:
            return f"查询 VCPedia 失败：{exc}"

    # ------------------------------------------------------------------
    # 聊天指令
    # ------------------------------------------------------------------

    @filter.command_group("v家", alias={"vc"})
    def vc_group(self) -> None:
        """VCPedia 中文V家百科助手指令组。"""

    @vc_group.command("歌曲", alias={"song", "歌"})
    async def cmd_song(
        self, event: AstrMessageEvent, title: GreedyStr
    ) -> AsyncGenerator:
        """查询歌曲资料卡：/v家 歌曲 <歌名>"""
        try:
            page, hint = await self._resolve_song(str(title))
        except VCPediaError as exc:
            yield event.plain_result(f"查询失败：{exc}")
            return
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_song 异常：%s", exc)
            yield event.plain_result("查询歌曲时出现未知错误，请稍后再试。")
            return
        if page is None:
            yield event.plain_result(hint or "没有找到这首歌。")
            return
        yield event.plain_result(await self._song_card(page))

    @vc_group.command("歌手", alias={"singer", "角色"})
    async def cmd_character(
        self, event: AstrMessageEvent, name: GreedyStr
    ) -> AsyncGenerator:
        """查询虚拟歌手/角色资料卡：/v家 歌手 <名字>"""
        try:
            page, hint = await self._resolve_character(str(name))
        except VCPediaError as exc:
            yield event.plain_result(f"查询失败：{exc}")
            return
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_character 异常：%s", exc)
            yield event.plain_result("查询歌手资料时出现未知错误，请稍后再试。")
            return
        if page is None:
            yield event.plain_result(hint or "没有找到这位虚拟歌手。")
            return
        yield event.plain_result(await self._character_card(page))

    @vc_group.command("P主", alias={"producer", "p主", "创作者"})
    async def cmd_producer(
        self, event: AstrMessageEvent, name: GreedyStr = ""
    ) -> AsyncGenerator:
        """查询 P主 / 创作者资料卡：/v家 P主 <名字>"""
        try:
            yield event.plain_result(await self._producer_card(str(name)))
        except VCPediaError as exc:
            yield event.plain_result(f"查询 P主 失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_producer 异常：%s", exc)
            yield event.plain_result("查询 P主 资料时出现未知错误，请稍后再试。")

    @vc_group.command("今日", alias={"today"})
    async def cmd_today(self, event: AstrMessageEvent) -> AsyncGenerator:
        """查看今日寿星与今日投稿曲：/v家 今日"""
        try:
            birthdays, songs = await self._today_payload()
            yield event.plain_result(
                cards.format_today(
                    self._today(),
                    birthdays,
                    songs,
                    sample_size=self._today_sample,
                    site_url=self._site_url,
                )
            )
        except VCPediaError as exc:
            yield event.plain_result(f"查询失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_today 异常：%s", exc)
            yield event.plain_result("查询今日动态时出现未知错误，请稍后再试。")

    @vc_group.command("荣誉", alias={"honor", "殿堂"})
    async def cmd_honor(
        self, event: AstrMessageEvent, level: GreedyStr = ""
    ) -> AsyncGenerator:
        """查看荣誉曲统计或神话曲名单：/v家 荣誉 [神话]"""
        try:
            if "神话" in str(level):
                yield event.plain_result(
                    cards.format_myth_list(await self._myth_list())
                )
                return
            yield event.plain_result(
                cards.format_honor_stats(await self._honor_stats())
            )
        except VCPediaError as exc:
            yield event.plain_result(f"查询失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_honor 异常：%s", exc)
            yield event.plain_result("查询荣誉曲时出现未知错误，请稍后再试。")

    @vc_group.command("随机", alias={"random"})
    async def cmd_random(
        self, event: AstrMessageEvent, kind: GreedyStr = ""
    ) -> AsyncGenerator:
        """随机殿堂曲或随机歌姬：/v家 随机 [角色]"""
        try:
            want_character = any(word in str(kind) for word in ("角色", "歌手", "歌姬"))
            if want_character:
                page = await self._random_character()
                if page is None:
                    yield event.plain_result("角色数据还没准备好，先试试随机殿堂曲吧。")
                    return
                yield event.plain_result(await self._character_card(page))
                return
            page = await self._random_song()
            if page is None:
                yield event.plain_result("暂时没有随机到曲子，稍后再试试。")
                return
            yield event.plain_result(await self._song_card(page, random_pick=True))
        except VCPediaError as exc:
            yield event.plain_result(f"查询失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_random 异常：%s", exc)
            yield event.plain_result("随机查询时出现未知错误，请稍后再试。")

    @vc_group.command("助攻", alias={"assist"})
    async def cmd_assist(
        self, event: AstrMessageEvent, level: GreedyStr = ""
    ) -> AsyncGenerator:
        """助攻榜：/v家 助攻 [殿堂/传说/神话]"""
        try:
            yield event.plain_result(await self._assist_text(str(level)))
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_assist 异常：%s", exc)
            yield event.plain_result("查询助攻榜时出现未知错误，请稍后再试。")

    @vc_group.command("周刊", alias={"weekly"})
    async def cmd_weekly(
        self, event: AstrMessageEvent, issue: GreedyStr = ""
    ) -> AsyncGenerator:
        """周刊榜单图片：/v家 周刊 [期数|上期]"""
        try:
            weekly_issue = await self._get_weekly_issue(str(issue))
        except weekly.WeeklyError as exc:
            yield event.plain_result(f"查询周刊失败：{exc}")
            return
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_weekly 查询异常：%s", exc)
            yield event.plain_result("查询周刊时出现未知错误，请稍后再试。")
            return
        try:
            path = await self._weekly_image(weekly_issue)
            yield event.image_result(path)
        except Exception as exc:  # noqa: BLE001 - 渲染失败时降级为文字摘要
            logger.error("vcpedia 周刊图片渲染失败：%s", exc)
            try:
                yield event.plain_result(weekly.format_weekly_summary(weekly_issue))
            except Exception:  # noqa: BLE001
                yield event.plain_result("周刊图片生成失败，请稍后再试。")

    @vc_group.command("搜索", alias={"search"})
    async def cmd_search(
        self, event: AstrMessageEvent, query: GreedyStr
    ) -> AsyncGenerator:
        """搜索 VCPedia 条目：/v家 搜索 <关键词>"""
        keyword = normalize_title_input(str(query))
        if not keyword:
            yield event.plain_result("请输入搜索关键词，例如：「搜索 洛天依」。")
            return
        try:
            result = await self._client.search(keyword, limit=self._search_limit)
            yield event.plain_result(cards.format_search(keyword, result))
        except VCPediaError as exc:
            yield event.plain_result(f"查询失败：{exc}")
        except Exception as exc:  # noqa: BLE001
            logger.error("vcpedia cmd_search 异常：%s", exc)
            yield event.plain_result("搜索时出现未知错误，请稍后再试。")

    @vc_group.command("帮助", alias={"help"})
    async def cmd_help(self, event: AstrMessageEvent) -> AsyncGenerator:
        """查看 VCPedia 插件指令帮助。"""
        yield event.plain_result(cards.format_help())

    @filter.regex(_VC_UNKNOWN_COMMAND_RE)
    async def cmd_unknown_vc(self, event: AstrMessageEvent) -> AsyncGenerator:
        """兜底：收到「vc / v家」开头但不存在的指令时提示错误，而不是交给 LLM 闲聊。"""
        if not event.is_at_or_wake_command:
            event.stop_event()
            return
        yield event.plain_result(
            "❌ 没有这个 v家/vc 指令～\n"
            "可用：歌曲 / 歌手 / P主 / 今日 / 荣誉 / 助攻 / 周刊 / 随机 / 搜索 / 帮助\n"
            "例：v家 歌曲 千年食谱颂、v家 P主 ilem、v家 帮助"
        )
        event.stop_event()


# 兼容直接引用（调试时方便）
__all__ = ["VCPediaPlugin"]
