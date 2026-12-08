"""中V周刊（周刊虚拟歌手中文曲排行榜）数据读取与图片渲染。

数据来源：eVocalRank（周刊网页版）的静态 JSON：
- 最新一期：``/data/info/latest.json``
- 指定期数：``/data/rank_data/{期数}.json``
- 每期包含 main_rank（1~30 名）、second_rank（31~110 名）、super_hit、
  pick_up、op/ed 等字段，以及 B 站视频号、封面、播放/得分等数据。

本模块不依赖 AstrBot，方便单独测试；图片渲染使用 Pillow。
"""

from __future__ import annotations

import asyncio
import io
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import aiohttp
from PIL import Image, ImageDraw, ImageFont

DEFAULT_BASE_URL = "https://www.evocalrank.com"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
MAX_COVER_BYTES = 2 * 1024 * 1024
COVER_CONCURRENCY = 8

# 主题色（洛天依应援色系）
ACCENT = (102, 204, 255)
ACCENT_DARK = (47, 142, 207)
BG = (244, 249, 253)
CARD = (255, 255, 255)
CARD_ALT = (238, 247, 252)
INK = (32, 45, 58)
MUTED = (105, 122, 136)
GOLD = (232, 173, 48)
SILVER = (150, 162, 172)
BRONZE = (191, 121, 70)

_FONT_CANDIDATES_BOLD = (
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.otf",
    "/System/Library/Fonts/PingFang.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "DejaVuSans-Bold.ttf",
)
_FONT_CANDIDATES = (
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
    "/System/Library/Fonts/PingFang.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "DejaVuSans.ttf",
)
_FONT_CACHE: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


class WeeklyError(Exception):
    """周刊数据请求/解析失败。"""


def _load_font(size: int, *, bold: bool = False):
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    for path in _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(path, size)
        except (OSError, TypeError):
            continue
        _FONT_CACHE[key] = font
        return font
    font = ImageFont.load_default(size=size)
    _FONT_CACHE[key] = font
    return font


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------


@dataclass
class WeeklyEntry:
    """榜单中的一首歌。"""

    rank: int
    title: str
    avid: str = ""
    url: str = ""
    cover: str = ""
    play: int = 0
    point: int = 0
    pubdate: str = ""
    super_hit_times: int = 0


@dataclass
class WeeklyIssue:
    """一期周刊。"""

    ranknum: int
    pubdate: str = ""
    generate_time: str = ""
    collect_start: str = ""
    collect_end: str = ""
    url: str = ""
    entries: list[WeeklyEntry] = field(default_factory=list)
    super_hit: list[WeeklyEntry] = field(default_factory=list)
    pick_up: list[WeeklyEntry] = field(default_factory=list)


def _clean_title(title: str) -> str:
    """清理标题：压缩空白，并去掉字体可能缺失的 emoji/特殊符号。"""
    text = re.sub(r"\s+", " ", (title or "").strip())
    cleaned = []
    for char in text:
        code = ord(char)
        if (
            char.isascii()
            or "\u4e00" <= char <= "\u9fff"  # CJK
            or "\u3000" <= char <= "\u303f"  # CJK 标点
            or "\u3040" <= char <= "\u30ff"  # 假名
            or "\uac00" <= char <= "\ud7af"  # 谚文
            or "\u00c0" <= char <= "\u024f"  # 拉丁扩展
            or "\uff00" <= char <= "\uffef"  # 全角
            or char in "♪♥★☆×·—–…、。！？：；（）【】《》“”‘’"
        ):
            cleaned.append(char)
        elif code in (0xFE0F, 0x200D, 0x20E3):
            continue
        else:
            cleaned.append(" ")
    return re.sub(r"\s+", " ", "".join(cleaned)).strip()


def _parse_entries(items: object, *, include_rank: bool = True) -> list[WeeklyEntry]:
    if not isinstance(items, list):
        return []
    entries: list[WeeklyEntry] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _clean_title(str(item.get("title", "")))
        if not title:
            continue
        rank_raw = item.get("rank")
        try:
            rank = int(rank_raw) if include_rank else 0
        except (TypeError, ValueError):
            rank = 0
        entries.append(
            WeeklyEntry(
                rank=rank,
                title=title,
                avid=str(item.get("avid", "") or ""),
                url=str(item.get("url", "") or ""),
                cover=str(item.get("coverurl", "") or ""),
                play=int(item.get("play", 0) or 0),
                point=int(item.get("point", 0) or 0),
                pubdate=str(item.get("pubdate", "") or ""),
                super_hit_times=int(item.get("superHit_times", 0) or 0),
            )
        )
    return entries


def parse_issue(payload: dict) -> WeeklyIssue:
    """把 eVocalRank 的 JSON 解析成 WeeklyIssue。"""
    try:
        ranknum = int(payload["ranknum"])
    except (KeyError, TypeError, ValueError) as exc:
        raise WeeklyError("周刊数据缺少 ranknum 字段") from exc
    entries = _parse_entries(payload.get("main_rank"))
    entries += _parse_entries(payload.get("second_rank"))
    entries.sort(key=lambda entry: entry.rank if entry.rank > 0 else 10**6)
    return WeeklyIssue(
        ranknum=ranknum,
        pubdate=str(payload.get("pubdate", "") or ""),
        generate_time=str(payload.get("generate_time", "") or ""),
        collect_start=str(payload.get("collect_start_time", "") or ""),
        collect_end=str(payload.get("collect_end_time", "") or ""),
        url=str(payload.get("url", "") or ""),
        entries=entries,
        super_hit=_parse_entries(payload.get("super_hit")),
        pick_up=_parse_entries(payload.get("pick_up")),
    )


# ---------------------------------------------------------------------------
# 数据客户端
# ---------------------------------------------------------------------------


class WeeklyClient:
    """读取 eVocalRank 周刊 JSON 与封面缩略图（带缓存）。"""

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = 15.0,
        cache_ttl: float = 600.0,
    ) -> None:
        self._base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, WeeklyIssue | None]] = {}
        self._cover_cache: dict[str, tuple[float, bytes | None]] = {}
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                headers={
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Referer": f"{self._base_url}/",
                },
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    async def _get_json(self, path: str) -> dict:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                async with self._get_session().get(f"{self._base_url}{path}") as resp:
                    resp.raise_for_status()
                    payload = await resp.json(content_type=None)
            except asyncio.TimeoutError as exc:
                last_error = exc
            except aiohttp.ClientError as exc:
                last_error = exc
            except Exception as exc:  # noqa: BLE001
                last_error = exc
            else:
                if isinstance(payload, dict):
                    return payload
                last_error = WeeklyError("周刊数据格式错误")
            if attempt < 2:
                await asyncio.sleep(0.5 * (attempt + 1))
        if isinstance(last_error, asyncio.TimeoutError):
            raise WeeklyError("请求周刊数据超时，请稍后再试") from last_error
        raise WeeklyError(
            f"请求周刊数据失败：{last_error!r}" if last_error else "请求周刊数据失败"
        )

    async def get_issue(self, ranknum: int | None = None) -> WeeklyIssue:
        """获取指定期数；``ranknum`` 为空时取最新一期。"""
        cache_key = str(ranknum or "latest")
        cached = self._cache.get(cache_key)
        now = datetime.now().timestamp()
        if cached is not None and cached[0] > now:
            issue = cached[1]
            if issue is None:
                raise WeeklyError("周刊数据不可用")
            return issue

        path = (
            "/data/info/latest.json"
            if ranknum is None
            else f"/data/rank_data/{ranknum}.json"
        )
        try:
            issue = parse_issue(await self._get_json(path))
        except WeeklyError:
            self._cache[cache_key] = (now + 60, None)
            raise
        self._cache[cache_key] = (now + self._cache_ttl, issue)
        return issue

    async def fetch_covers(self, entries: list[WeeklyEntry]) -> dict[str, bytes]:
        """并发下载封面缩略图，失败时跳过（返回可用部分）。"""
        now = datetime.now().timestamp()
        results: dict[str, bytes] = {}
        pending: list[WeeklyEntry] = []
        for entry in entries:
            if not entry.cover:
                continue
            cached = self._cover_cache.get(entry.cover)
            if cached is not None and cached[0] > now:
                if cached[1]:
                    results[entry.cover] = cached[1]
                continue
            pending.append(entry)

        semaphore = asyncio.Semaphore(COVER_CONCURRENCY)

        async def fetch(entry: WeeklyEntry) -> None:
            async with semaphore:
                body: bytes | None = None
                for attempt in range(2):
                    try:
                        async with self._get_session().get(entry.cover) as resp:
                            if resp.status != 200:
                                raise WeeklyError(f"HTTP {resp.status}")
                            if not str(resp.headers.get("Content-Type", "")).startswith(
                                "image/"
                            ):
                                raise WeeklyError("不是图片")
                            body = await resp.read()
                        break
                    except Exception:  # noqa: BLE001 - 封面失败不影响主图
                        if attempt == 0:
                            await asyncio.sleep(0.3)
                            continue
                        body = None
                if not body or len(body) > MAX_COVER_BYTES:
                    self._cover_cache[entry.cover] = (now + 120, None)
                    return
                self._cover_cache[entry.cover] = (now + 6 * 3600, body)
                results[entry.cover] = body

        await asyncio.gather(*(fetch(entry) for entry in pending))
        return results


# ---------------------------------------------------------------------------
# 图片渲染
# ---------------------------------------------------------------------------

IMAGE_WIDTH = 1000
PADDING = 26
ROW_HEIGHT = 92


def _format_count(number: int) -> str:
    if number >= 100_000_000:
        return f"{number / 100_000_000:.1f}".rstrip("0").rstrip(".") + "亿"
    if number >= 10_000:
        return f"{number / 10_000:.1f}".rstrip("0").rstrip(".") + "万"
    return f"{number:,}"


def _truncate(text: str, font, max_width: int) -> str:
    if font.getlength(text) <= max_width:
        return text
    ellipsis = "…"
    while text and font.getlength(text + ellipsis) > max_width:
        text = text[:-1]
    return (text + ellipsis) if text else ellipsis


def _rank_color(rank: int) -> tuple[int, int, int]:
    if rank == 1:
        return GOLD
    if rank == 2:
        return SILVER
    if rank == 3:
        return BRONZE
    return ACCENT_DARK


def _draw_gradient(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    start: tuple[int, int, int],
    end: tuple[int, int, int],
) -> None:
    left, top, right, bottom = box
    height = max(1, bottom - top)
    for offset in range(height):
        ratio = offset / height
        color = tuple(int(start[i] + (end[i] - start[i]) * ratio) for i in range(3))
        draw.line((left, top + offset, right, top + offset), fill=color)


def _load_cover(data: bytes, size: int) -> Image.Image | None:
    if not data:
        return None
    try:
        image = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    # 居中裁成正方形，避免缩略图被拉伸
    width, height = image.size
    side = min(width, height)
    image = image.crop(
        (
            (width - side) // 2,
            (height - side) // 2,
            (width + side) // 2,
            (height + side) // 2,
        )
    )
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    return image


def _paste_rounded(
    canvas: Image.Image,
    image: Image.Image,
    box: tuple[int, int],
    size: int,
    radius: int,
) -> None:
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius, fill=255)
    canvas.paste(image, box, mask)


def render_weekly_image(
    issue: WeeklyIssue,
    *,
    top_n: int = 20,
    covers: dict[str, bytes] | None = None,
    output_path: str | Path | None = None,
) -> str:
    """把一期周刊渲染成图片，返回图片文件路径。"""
    covers = covers or {}
    top_n = max(1, min(top_n, 30))
    entries = issue.entries[:top_n]
    has_super_hit = bool(issue.super_hit)
    super_hit_height = (58 + len(issue.super_hit[:3]) * 30) if has_super_hit else 0

    header_height = 168
    rows_height = len(entries) * ROW_HEIGHT
    footer_height = 92
    height = (
        PADDING + header_height + 14 + rows_height + super_hit_height + footer_height
    )
    image = Image.new("RGB", (IMAGE_WIDTH, height), BG)
    draw = ImageDraw.Draw(image)

    # ---- 头部
    header_box = (PADDING, PADDING, IMAGE_WIDTH - PADDING, PADDING + header_height)
    _draw_gradient(draw, header_box, (72, 169, 232), ACCENT)
    draw.rounded_rectangle(
        (header_box[0], header_box[1], header_box[2] - 1, header_box[3] - 1),
        radius=22,
        outline=(255, 255, 255, 60),
        width=2,
    )
    title_font = _load_font(40, bold=True)
    issue_font = _load_font(62, bold=True)
    meta_font = _load_font(19)
    small_font = _load_font(17)

    draw.text(
        (PADDING + 28, PADDING + 24),
        "周刊虚拟歌手中文曲排行榜",
        font=title_font,
        fill=(255, 255, 255),
    )
    issue_text = f"#{issue.ranknum}"
    issue_width = issue_font.getlength(issue_text)
    draw.text(
        (IMAGE_WIDTH - PADDING - 30 - issue_width, PADDING + 12),
        issue_text,
        font=issue_font,
        fill=(255, 255, 255),
    )
    date_line = f"发布：{issue.pubdate or issue.generate_time or '-'}"
    draw.text(
        (PADDING + 28, PADDING + 86),
        date_line,
        font=meta_font,
        fill=(240, 250, 255),
    )
    collect_line = (
        f"统计区间：{issue.collect_start or '-'} — {issue.collect_end or '-'}"
    )
    draw.text(
        (PADDING + 28, PADDING + 118),
        _truncate(collect_line, small_font, IMAGE_WIDTH - 2 * PADDING - 56),
        font=small_font,
        fill=(230, 246, 255),
    )

    # ---- 榜单行
    y = PADDING + header_height + 14
    rank_font = _load_font(34, bold=True)
    row_title_font = _load_font(24, bold=True)
    row_meta_font = _load_font(16)
    play_font = _load_font(22, bold=True)
    point_font = _load_font(17)

    for index, entry in enumerate(entries):
        row_top = y + index * ROW_HEIGHT
        row_box = (PADDING, row_top, IMAGE_WIDTH - PADDING, row_top + ROW_HEIGHT - 8)
        draw.rounded_rectangle(
            row_box,
            radius=16,
            fill=CARD if index % 2 == 0 else CARD_ALT,
        )
        draw.rounded_rectangle(
            (row_box[0], row_box[1], row_box[0] + 8, row_box[3]),
            radius=4,
            fill=_rank_color(entry.rank),
        )

        # 封面
        cover_size = 64
        cover_x = row_box[0] + 22
        cover_y = row_top + 10
        cover_image = None
        if entry.cover:
            cover_image = _load_cover(covers.get(entry.cover, b""), cover_size)
        if cover_image is not None:
            _paste_rounded(image, cover_image, (cover_x, cover_y), cover_size, 12)
        else:
            draw.rounded_rectangle(
                (cover_x, cover_y, cover_x + cover_size, cover_y + cover_size),
                radius=12,
                fill=(224, 238, 248),
            )
            note_font = _load_font(22, bold=True)
            note = "VC"
            note_width = note_font.getlength(note)
            draw.text(
                (cover_x + (cover_size - note_width) / 2, cover_y + 20),
                note,
                font=note_font,
                fill=ACCENT_DARK,
            )

        # 名次
        rank_text = str(entry.rank) if entry.rank else "-"
        rank_width = rank_font.getlength(rank_text)
        draw.text(
            (cover_x + cover_size + 18 + max(0, (26 - rank_width) / 2), row_top + 24),
            rank_text,
            font=rank_font,
            fill=_rank_color(entry.rank),
        )

        # 标题与副信息
        title_x = cover_x + cover_size + 62
        title_width = 560
        title_font_for_row = row_title_font
        if entry.rank and entry.rank <= 3:
            title_font_for_row = _load_font(25, bold=True)
        title = _truncate(entry.title, title_font_for_row, title_width)
        draw.text((title_x, row_top + 18), title, font=title_font_for_row, fill=INK)
        meta = _truncate(
            f"{entry.avid or ''}　投稿 {entry.pubdate or '-'}",
            row_meta_font,
            title_width,
        )
        draw.text((title_x, row_top + 54), meta, font=row_meta_font, fill=MUTED)

        # 播放 / 得分
        play_text = f"播放 {_format_count(entry.play)}"
        play_width = play_font.getlength(play_text)
        draw.text(
            (IMAGE_WIDTH - PADDING - 26 - play_width, row_top + 22),
            play_text,
            font=play_font,
            fill=ACCENT_DARK,
        )
        point_text = f"得分 {_format_count(entry.point)}"
        point_width = point_font.getlength(point_text)
        draw.text(
            (IMAGE_WIDTH - PADDING - 26 - point_width, row_top + 54),
            point_text,
            font=point_font,
            fill=MUTED,
        )

    # ---- SUPER HIT
    y_after_rows = y + rows_height
    if has_super_hit:
        sh_title_font = _load_font(24, bold=True)
        sh_font = _load_font(18)
        draw.text(
            (PADDING + 8, y_after_rows + 6),
            "★ SUPER HIT",
            font=sh_title_font,
            fill=GOLD,
        )
        sh_y = y_after_rows + 38
        for entry in issue.super_hit[:3]:
            times = f"×{entry.super_hit_times}" if entry.super_hit_times else ""
            text = f"{entry.title}{times}"
            draw.text(
                (PADDING + 12, sh_y),
                _truncate(text, sh_font, IMAGE_WIDTH - PADDING * 2 - 160),
                font=sh_font,
                fill=INK,
            )
            play_text = f"播放 {_format_count(entry.play)}"
            draw.text(
                (
                    IMAGE_WIDTH - PADDING - 16 - sh_font.getlength(play_text),
                    sh_y,
                ),
                play_text,
                font=sh_font,
                fill=MUTED,
            )
            sh_y += 30

    # ---- 页脚
    footer_y = height - footer_height + 18
    draw.line(
        (PADDING, footer_y - 10, IMAGE_WIDTH - PADDING, footer_y - 10),
        fill=(214, 228, 238),
        width=1,
    )
    footer_font = _load_font(16)
    footer = (
        f"数据来源：eVocalRank 周刊网页版 · 第 {issue.ranknum} 期"
        f"（{issue.pubdate or issue.generate_time or '-'}）"
    )
    draw.text((PADDING + 6, footer_y), footer, font=footer_font, fill=MUTED)
    if issue.url:
        footer2 = f"周刊视频：{issue.url}"
    else:
        footer2 = f"周刊网页版：https://www.evocalrank.com/normal/{issue.ranknum}"
    draw.text(
        (PADDING + 6, footer_y + 26),
        _truncate(footer2, footer_font, IMAGE_WIDTH - PADDING * 2 - 12),
        font=footer_font,
        fill=(140, 158, 172),
    )
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")
    generated_text = "VCPedia 中V百科插件生成 · " + generated
    generated_width = footer_font.getlength(generated_text)
    draw.text(
        (IMAGE_WIDTH - PADDING - 6 - generated_width, footer_y + 26),
        generated_text,
        font=footer_font,
        fill=(170, 185, 196),
    )

    if output_path is None:
        import tempfile

        with tempfile.NamedTemporaryFile(
            prefix="vcpedia_weekly_", suffix=".jpg", delete=False
        ) as handle:
            output_path = handle.name
    output_path = str(output_path)
    image.convert("RGB").save(output_path, "JPEG", quality=90, optimize=True)
    return output_path


# ---------------------------------------------------------------------------
# 文本摘要（LLM Tool / 图片生成失败时的降级）
# ---------------------------------------------------------------------------


def format_weekly_summary(issue: WeeklyIssue, *, top_n: int = 10) -> str:
    """生成周刊的文字摘要（用于 LLM Tool 与图片失败时的降级）。"""
    lines = [
        f"📊 周刊虚拟歌手中文曲排行榜 #{issue.ranknum}",
        f"发布：{issue.pubdate or issue.generate_time or '-'}",
        f"统计区间：{issue.collect_start or '-'} — {issue.collect_end or '-'}",
    ]
    if issue.url:
        lines.append(f"B站：{issue.url}")
    lines.append("")
    for entry in issue.entries[: max(1, top_n)]:
        lines.append(
            f"{entry.rank}. {entry.title}"
            f"（播放 {_format_count(entry.play)}｜得分 {_format_count(entry.point)}）"
        )
    if issue.super_hit:
        lines.append("")
        lines.append("★ SUPER HIT")
        for entry in issue.super_hit[:3]:
            times = f"×{entry.super_hit_times}" if entry.super_hit_times else ""
            lines.append(f"· {entry.title}{times}（播放 {_format_count(entry.play)}）")
    lines.append("")
    lines.append(f"周刊页面：https://www.evocalrank.com/normal/{issue.ranknum}")
    return "\n".join(lines)
