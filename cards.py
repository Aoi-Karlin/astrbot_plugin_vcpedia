"""VCPedia 查询结果的纯文本卡片排版。

该模块只做“数据 -> 聊天文本”的转换，不进行网络请求，方便快照测试。
输出面向 QQ / Lark 等直接显示纯文本的场景，不使用 Markdown 语法。
"""

from __future__ import annotations

import html
import random
import re
from datetime import date
from urllib.parse import quote

from .vcpedia_client import PageData, SearchResult
from .wiki_parser import (
    HONOR_LEVEL_LABELS,
    HONOR_LEVELS,
    display_title,
    engine_names,
    extract_lead,
    extract_section,
    honor_categories,
    inline_plain,
    looks_like_song,
    parse_birthday,
    parse_character_infobox,
    parse_songbox,
    publish_dates_from_categories,
    publish_years_from_categories,
    song_singers,
    sort_engines,
    strip_wikitext,
)

_WEEKDAYS = "一二三四五六日"
_SNIPPET_TAG_RE = re.compile(r"<[^>]+>")
_ALIAS_SPLIT_RE = re.compile(r"[、，,／/;；|]+")
_SONG_EXTRA_PREVIEW_RE = re.compile(r"是.{0,60}(投稿|演唱)的歌曲[。！!]?$")
_BILIBILI_URL_RE = re.compile(
    r"https?://(?:www\.)?bilibili\.com/video/(av\d+|BV[0-9A-Za-z]{10})",
    re.IGNORECASE,
)
# wikitext 里的播放量/收藏数模板被丢弃后会留下“已有次观看”这类残缺句，整句跳过
_ARTIFACT_MARKERS = ("次观看", "人收藏", "硬币数", "枚硬币")


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def format_count(number: int) -> str:
    """把数字格式化成 1.2万 / 3.4亿 这种易读形式。"""
    if number >= 100_000_000:
        return _trim_float(number / 100_000_000) + "亿"
    if number >= 10_000:
        return _trim_float(number / 10_000) + "万"
    return str(number)


def _trim_float(value: float) -> str:
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def _shorten(text: str, limit: int) -> str:
    """压缩空白并截断到 limit 个字符。"""
    text = re.sub(r"[ \t]+", " ", (text or "").strip())
    text = re.sub(r"\n{2,}", "\n", text)
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit].rstrip("，。、；： ") + "…"


def _clean_snippet(snippet: str, limit: int = 60) -> str:
    text = _SNIPPET_TAG_RE.sub("", snippet or "")
    text = html.unescape(text)
    return _shorten(text, limit)


def _pretty_title(title: str) -> str:
    """展示用标题：半角括号转全角，方便中文阅读。"""
    return (title or "").replace("(", "（").replace(")", "）")


def _birthday_countdown(month: int, day: int, today: date | None) -> str:
    if today is None:
        return ""
    for year in (today.year, today.year + 1):
        try:
            target = date(year, month, day)
        except ValueError:  # 2 月 29 日等闰年日期
            continue
        if target < today:
            continue
        days = (target - today).days
        return "今天！" if days == 0 else f"还有 {days} 天"
    return ""


def _split_aliases(raw: str | None) -> list[str]:
    text = inline_plain(raw)
    if not text:
        return []
    aliases = []
    for item in _ALIAS_SPLIT_RE.split(text):
        name = item.strip(" 　·")
        if name and name not in aliases:
            aliases.append(name)
    return aliases


def _join_fields(items: list[tuple[str, str]]) -> str:
    return "｜".join(f"{label}：{value}" for label, value in items if value)


def _song_summary(page: PageData, max_summary: int) -> str:
    """歌曲简介：优先「简介」章节，其次导言，最后用 API extract（跳过信息框预览）。"""
    text = extract_section(page.wikitext, "简介", "介绍", "歌曲简介")
    if not text:
        text = extract_lead(page.wikitext)
    if not text:
        extract = (page.extract or "").strip()
        if extract and not _SONG_EXTRA_PREVIEW_RE.search(extract):
            text = extract
    return _shorten(_drop_artifact_sentences(text), max_summary)


def _drop_artifact_sentences(text: str) -> str:
    """丢弃播放量模板被清理后留下的残缺句子。"""
    if not text:
        return ""
    sentences = re.split(r"(?<=[。！？])", text)
    kept = [
        sentence
        for sentence in sentences
        if sentence.strip()
        and not any(marker in sentence for marker in _ARTIFACT_MARKERS)
    ]
    cleaned = "".join(kept).strip()
    return cleaned or text


def _song_links(box: dict[str, str], wikitext: str) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    bb_id = inline_plain(box.get("bb_id"))
    if bb_id:
        links.append(("bilibili", f"https://www.bilibili.com/video/{bb_id}"))
    nnd_id = inline_plain(box.get("nnd_id"))
    if nnd_id:
        links.append(("niconico", f"https://www.nicovideo.jp/watch/{nnd_id}"))
    wyy_id = inline_plain(box.get("wyy_id"))
    if wyy_id:
        links.append(("网易云", f"https://music.163.com/#/song?id={wyy_id}"))
    if not links:
        match = _BILIBILI_URL_RE.search(wikitext)
        if match:
            links.append(
                ("bilibili", f"https://www.bilibili.com/video/{match.group(1)}")
            )
    if not links:
        raw_link = inline_plain(box.get("链接"))
        match = re.search(r"https?://\S+", raw_link)
        if match:
            links.append(("链接", match.group(0)))
    return links


def _song_title(box: dict[str, str], page: PageData) -> str:
    """歌曲标题：只取信息框名称的第一行，去掉英文副标题等。"""
    raw = box.get("歌曲名称") or box.get("预览名称")
    if raw:
        text = strip_wikitext(re.sub(r"<br\s*/?>", "\n", raw, flags=re.IGNORECASE))
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if lines:
            return lines[0]
    return display_title(page.title)


def _publish_time_from_categories(page: PageData) -> str:
    """信息框没有投稿时间时，用分类推断（仅当日期唯一时才使用）。"""
    dates = publish_dates_from_categories(page.categories)
    if len(dates) != 1:
        return ""
    years = publish_years_from_categories(page.categories)
    year = f"{years[0]}年" if len(years) == 1 else ""
    month, day = dates[0]
    return f"{year}{month}月{day}日"


_PUBLISH_IN_TEXT_RE = re.compile(r"(\d{4}年\d{1,2}月\d{1,2}日)[^。\n]{0,40}?投稿")


def _publish_time(box: dict[str, str], page: PageData) -> str:
    """投稿时间：信息框 -> 其他资料 / 正文 -> 分类（多重回退）。"""
    explicit = inline_plain(box.get("投稿时间"))
    if explicit:
        return explicit
    other = inline_plain(box.get("其他资料"))
    match = _PUBLISH_IN_TEXT_RE.search(other)
    if match:
        return match.group(1)
    match = _PUBLISH_IN_TEXT_RE.search(page.wikitext)
    if match:
        return match.group(1)
    return _publish_time_from_categories(page)


# ---------------------------------------------------------------------------
# 歌曲卡
# ---------------------------------------------------------------------------


def format_song_card(
    page: PageData,
    *,
    views: int | None = None,
    likes: int | None = None,
    max_summary: int = 220,
    prefix: str = "🎵",
) -> str:
    """歌曲资料卡。"""
    box = parse_songbox(page.wikitext)
    title = _song_title(box, page)
    singers = inline_plain(box.get("演唱")) or "、".join(song_singers(page.categories))
    up_owner = inline_plain(box.get("UP主") or box.get("P主"))
    up_label = "P主" if "P主" in box and "UP主" not in box else "UP主"
    publish_time = _publish_time(box, page)

    lines = [f"{prefix} 《{title}》"]
    fields: list[tuple[str, str]] = []
    if singers:
        fields.append(("演唱", singers))
    if up_owner:
        fields.append((up_label, up_owner))
    if publish_time:
        fields.append(("投稿", publish_time))
    honors = honor_categories(page.categories)
    if honors:
        fields.append(("荣誉", " / ".join(honors)))
    if views:
        view_text = f"{format_count(views)}（bilibili 实时）"
        if likes:
            view_text += f"｜赞 {format_count(likes)}"
        fields.append(("播放", view_text))
    for label, value in fields:
        lines.append(f"· {label}：{value}")

    for label, url in _song_links(box, page.wikitext):
        lines.append(f"· {label}：{url}")
    if page.fullurl:
        lines.append(f"· 百科：{page.fullurl}")

    summary = _song_summary(page, max_summary)
    if summary:
        lines.append("")
        lines.append(f"📖 {summary}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 角色卡
# ---------------------------------------------------------------------------


def format_character_card(
    page: PageData,
    *,
    song_count: int | None = None,
    today: date | None = None,
    max_summary: int = 220,
) -> str:
    """虚拟歌手 / 角色资料卡。"""
    info = parse_character_infobox(page.wikitext)
    name = display_title(page.title)
    lines = [f"🎤 {name}"]

    group = inline_plain(info.get("所属团体"))
    engines = sort_engines(engine_names(page.categories))
    if group:
        lines.append(f"· 所属：{group}")
    if engines:
        lines.append(f"· 引擎：{' / '.join(engines)}")

    real_name = inline_plain(info.get("本名"))
    if real_name and real_name.replace(" ", "") != name.replace(" ", ""):
        lines.append(f"· 本名：{real_name}")

    aliases = _split_aliases(info.get("别号"))
    if aliases:
        shown = "、".join(aliases[:5]) + (" 等" if len(aliases) > 5 else "")
        lines.append(f"· 别号：{shown}")

    birthday = parse_birthday(info.get("生日") or info.get("特殊生日"))
    if birthday:
        month, day = birthday
        countdown = _birthday_countdown(month, day, today)
        suffix = f"（{countdown}）" if countdown else ""
        lines.append(f"· 生日：{month}月{day}日{suffix}")

    basics: list[tuple[str, str]] = []
    height = inline_plain(info.get("身高"))
    if height:
        basics.append(("身高", height if not height.isdigit() else f"{height}cm"))
    age = inline_plain(info.get("年龄"))
    if age:
        basics.append(("年龄", age if not age.isdigit() else f"{age}岁"))
    weight = inline_plain(info.get("体重"))
    if weight:
        basics.append(("体重", weight if not weight.isdigit() else f"{weight}kg"))
    if basics:
        lines.append(f"· {_join_fields(basics)}")

    looks: list[tuple[str, str]] = []
    hair = inline_plain(info.get("发色"))
    if hair:
        looks.append(("发色", hair))
    eyes = inline_plain(info.get("瞳色"))
    if eyes:
        looks.append(("瞳色", eyes))
    if looks:
        lines.append(f"· {_join_fields(looks)}")

    voice = inline_plain(info.get("声源") or info.get("多位声源"))
    if voice:
        lines.append(f"· 声源：{voice}")

    color = inline_plain(info.get("代表色"))
    if color:
        lines.append(f"· 代表色：{color}")

    if song_count:
        lines.append(f"· 收录歌曲：{song_count} 首（VCPedia）")
    if page.fullurl:
        lines.append(f"· 百科：{page.fullurl}")

    summary = page.extract or extract_lead(page.wikitext)
    summary = _shorten(summary, max_summary)
    if summary:
        lines.append("")
        lines.append(f"📖 {summary}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# P主卡
# ---------------------------------------------------------------------------


def format_producer_card(
    *,
    name: str,
    aliases: list[str] | None = None,
    bilibili_url: str = "",
    honors: dict[str, int] | None = None,
    songs: list[dict] | None = None,
    fields: dict[str, str] | None = None,
    summary: str = "",
    page_url: str = "",
    max_summary: int = 220,
    prefix: str = "🎼",
) -> str:
    """P主 / 创作者资料卡。

    Args:
        name: P主名字。
        aliases: 本地 P主 数据里的别名。
        bilibili_url: B站空间链接。
        honors: ``{"殿堂": n, "传说": n, "神话": n}``（分类计数，含更高等级）。
        songs: 代表性的荣誉曲（``[{"title":..., "level":...}]``）。
        fields: ``{{Producer}}`` 信息框解析出的字段。
        summary: 简介。
        page_url: VCPedia 条目链接。
    """
    fields = fields or {}
    lines = [f"{prefix} P主 · {name}"]

    merged_aliases: list[str] = []
    for item in [*(aliases or []), *_split_aliases(fields.get("aliases"))]:
        item = (item or "").strip()
        if item and item != name and item not in merged_aliases:
            merged_aliases.append(item)
    if merged_aliases:
        shown = "、".join(merged_aliases[:6])
        if len(merged_aliases) > 6:
            shown += " 等"
        lines.append(f"· 别称：{shown}")

    real_name = fields.get("real_name")
    if real_name:
        lines.append(f"· 本名：{real_name}")

    basics: list[tuple[str, str]] = []
    if fields.get("birthday"):
        basics.append(("生日", fields["birthday"]))
    if fields.get("origin"):
        basics.append(("出身", fields["origin"]))
    if basics:
        lines.append(f"· {_join_fields(basics)}")

    profile: list[tuple[str, str]] = []
    if fields.get("active_years"):
        profile.append(("活跃", fields["active_years"]))
    if fields.get("style"):
        profile.append(("风格", fields["style"]))
    if fields.get("status"):
        profile.append(("状态", fields["status"]))
    if profile:
        lines.append(f"· {_join_fields(profile)}")

    if fields.get("groups"):
        lines.append(f"· 合作团体：{fields['groups']}")

    if bilibili_url:
        lines.append(f"· B站：{bilibili_url}")

    honors = {level: int(count or 0) for level, count in (honors or {}).items()}
    if sum(honors.values()):
        hall = honors.get("殿堂", 0)
        legend = honors.get("传说", 0)
        myth = honors.get("神话", 0)
        extras = [
            f"{label} {count}"
            for label, count in (("传说", legend), ("神话", myth))
            if count
        ]
        if hall and extras:
            lines.append(f"· 荣誉曲：殿堂 {hall} 首（其中{' / '.join(extras)}）")
        else:
            parts = [
                f"{label} {count} 首"
                for label, count in (("殿堂", hall), ("传说", legend), ("神话", myth))
                if count
            ]
            lines.append(f"· 荣誉曲：{'｜'.join(parts)}")

    if songs:
        shown_songs = []
        for song in songs[:5]:
            title = str(song.get("title", "")).strip()
            if not title:
                continue
            level = str(song.get("level", "")).strip()
            shown_songs.append(f"《{title}》" + (f"（{level}）" if level else ""))
        if shown_songs:
            lines.append(f"· 代表曲：{'、'.join(shown_songs)}")

    if page_url:
        lines.append(f"· 百科：{page_url}")

    summary = _shorten(summary, max_summary)
    if summary:
        lines.append("")
        lines.append(f"📖 {summary}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 今日 V 家
# ---------------------------------------------------------------------------


def format_today(
    now: date,
    birthdays: list[dict],
    songs: list[str],
    *,
    sample_size: int = 5,
    site_url: str = "https://vcpedia.cn",
) -> str:
    """今日寿星 + 今日投稿歌曲。"""
    weekday = _WEEKDAYS[now.weekday()]
    lines = [f"📅 今日V家 · {now.month}月{now.day}日 周{weekday}"]

    if birthdays:
        lines.append("🎂 今日寿星")
        characters = [item for item in birthdays if item.get("kind") != "related"]
        related = [item for item in birthdays if item.get("kind") == "related"]
        for item in characters + related:
            title = item.get("title", "")
            engines = sort_engines(
                [str(engine) for engine in item.get("engines") or []]
            )
            if item.get("kind") == "related":
                suffix = "（V家相关人士）"
            elif engines:
                suffix = f"（{' / '.join(engines)}）"
            else:
                suffix = ""
            lines.append(f"· {title}{suffix}")
    else:
        lines.append("🎂 今天没有记录在案的虚拟歌手生日")

    if songs:
        picked = _deterministic_sample(songs, sample_size, now)
        lines.append(f"🎵 今日投稿的歌曲（收录 {len(songs)} 首，随机看看）")
        lines.extend(f"· {_pretty_title(title)}" for title in picked)
        category = f"{now.month}月{now.day}日投稿的音乐作品"
        lines.append(f"🔗 全部：{site_url}/Category:{quote(category)}")
    else:
        lines.append("🎵 今天 VCPedia 还没有收录投稿曲目")

    lines.append("（数据来自 VCPedia 中文V家百科）")
    return "\n".join(lines)


def _deterministic_sample(
    items: list[str],
    sample_size: int,
    now: date,
) -> list[str]:
    """按日期固定随机种子抽样：同一天多次查询结果一致。"""
    unique = list(dict.fromkeys(items))
    if sample_size <= 0 or len(unique) <= sample_size:
        return unique
    rng = random.Random(f"{now.month}-{now.day}")
    return sorted(rng.sample(unique, sample_size), key=unique.index)


# ---------------------------------------------------------------------------
# 荣誉曲
# ---------------------------------------------------------------------------


def format_honor_stats(stats: dict[str, dict[str, int]]) -> str:
    """殿堂 / 传说 / 神话曲数量统计。

    Args:
        stats: ``{引擎显示名: {"殿堂曲": n, "传说曲": n, "神话曲": n}}``，按展示顺序排列。
    """
    lines = ["🏆 中文V家荣誉曲统计"]
    has_data = False
    for engine, levels in stats.items():
        parts = [
            f"{HONOR_LEVEL_LABELS[level]} {levels[level]}"
            for level in HONOR_LEVELS
            if levels.get(level)
        ]
        if not parts:
            continue
        has_data = True
        lines.append(f"· {engine}：{'｜'.join(parts)}")
    if not has_data:
        lines.append("暂时没有查询到荣誉曲数据，可能 VCPedia 分类有调整。")
    lines.append("（殿堂曲 10万+ 播放，传说曲 100万+，神话曲 1000万+）")
    if has_data:
        lines.append("发送「荣誉 神话」可查看神话曲完整名单")
    return "\n".join(lines)


def format_myth_list(myths: dict[str, list[str]]) -> str:
    """神话曲名单。

    Args:
        myths: ``{引擎显示名: [曲目标题, ...]}``，按展示顺序排列。
    """
    lines = ["🏆 中文V家神话曲（1000万+ 播放）"]
    total = sum(len(titles) for titles in myths.values())
    if total == 0:
        lines.append("暂时没有查询到数据。")
        return "\n".join(lines)
    for engine, titles in myths.items():
        if not titles:
            continue
        lines.append(f"【{engine}】{len(titles)} 首")
        lines.extend(f"· {_pretty_title(title)}" for title in titles)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 搜索 / 消歧义 / 帮助
# ---------------------------------------------------------------------------


def format_search(query: str, result: SearchResult) -> str:
    """搜索结果列表。"""
    if not result.hits:
        return f"🔍 VCPedia 没有找到与「{query}」相关的条目。\n换个关键词试试，或者直接用「歌曲 / 歌手」指令查询确切名字。"
    lines = [f"🔍 VCPedia 搜索「{query}」（约 {result.total_hits} 个结果）"]
    for index, hit in enumerate(result.hits, start=1):
        lines.append(f"{index}. {hit.title}")
        snippet = _clean_snippet(hit.snippet)
        if snippet:
            lines.append(f"   {snippet}")
    lines.append("提示：用「歌曲 <歌名>」或「歌手 <名字>」可以查看资料卡")
    return "\n".join(lines)


def format_disambiguation(page: PageData) -> str:
    """消歧义页提示。"""
    lines = [f"「{page.title}」在 VCPedia 是消歧义页，可能指："]
    options = [
        line.strip(" 　·-*")
        for line in (page.extract or extract_lead(page.wikitext)).splitlines()
        if line.strip()
    ]
    for option in options[:8]:
        lines.append(f"· {option}")
    lines.append("请换用更精确的名字重试，例如带上演唱者。")
    if page.fullurl:
        lines.append(f"百科：{page.fullurl}")
    return "\n".join(lines)


def format_help() -> str:
    """指令帮助。"""
    return "\n".join(
        [
            "📚 VCPedia 中文V家百科助手",
            "· 歌曲 <歌名>：歌曲资料卡（演唱 / P主 / 荣誉 / 播放）",
            "· 歌手 <名字>：虚拟歌手资料与生日倒计时",
            "· P主 <名字>：P主资料卡（B站 / 荣誉曲 / 代表作）",
            "· 今日：今日寿星 + 今天投稿的歌曲",
            "· 荣誉 [神话]：殿堂 / 传说 / 神话曲统计",
            "· 助攻 [殿堂/传说/神话]：距荣誉门槛只差一点的曲目",
            "· 周刊 [期数|上期]：中V周刊榜单图片",
            "· 随机 [角色]：随机殿堂曲或随机歌姬",
            "· 搜索 <关键词>：搜索 VCPedia 条目",
            "示例：「歌曲 千年食谱颂」「歌手 洛天依」「P主 ilem」「助攻 传说」「周刊 746」「今日」",
            "数据来自 VCPedia（https://vcpedia.cn），内容版权归其编辑者所有",
        ]
    )


def looks_like_song_page(page: PageData) -> bool:
    """页面是否是歌曲条目。"""
    return looks_like_song(page.wikitext, page.categories)
