"""助攻榜数据加载与排版。

「助攻」指给播放量还差一点就达成荣誉的曲子补量。本模块只负责读取
``data/assist.json`` 快照、把等级名规范化、生成聊天文本，不做网络请求。

快照由 ``scripts/build_assist.py`` 离线生成。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

LEVELS: tuple[str, ...] = ("殿堂", "传说", "神话")
THRESHOLDS: dict[str, int] = {"殿堂": 100_000, "传说": 1_000_000, "神话": 10_000_000}
LEVEL_ALIASES: dict[str, str] = {
    "殿堂曲": "殿堂",
    "殿堂助攻": "殿堂",
    "hall": "殿堂",
    "传说曲": "传说",
    "传说助攻": "传说",
    "legend": "传说",
    "神话曲": "神话",
    "神话助攻": "神话",
    "myth": "神话",
}
_VIDEO_ID_RE = re.compile(r"(BV[0-9A-Za-z]{10}|av\d+|\d+)", re.IGNORECASE)


@dataclass
class AssistEntry:
    """一条助攻候选。"""

    id: str
    title: str
    view: int
    url: str
    engine: str = ""


@dataclass
class AssistLevel:
    """一个等级的助攻榜。"""

    level: str
    threshold: int
    lower: int
    entries: list[AssistEntry] = field(default_factory=list)
    candidates: list[AssistEntry] = field(default_factory=list)


@dataclass
class AssistData:
    """助攻榜快照。"""

    generated_at: str
    margin_percent: int
    levels: dict[str, AssistLevel]


def normalize_level(text: str | None, default: str = "殿堂") -> str | None:
    """把用户输入规范化为「殿堂 / 传说 / 神话」。"""
    value = (text or "").strip()
    if not value:
        return default
    for alias, level in LEVEL_ALIASES.items():
        if alias in value:
            return level
    match = re.search(r"殿堂|传说|神话|殿堂曲|传说曲|神话曲", value)
    if match:
        return match.group(0).removesuffix("曲")
    return None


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


def video_url(video_id: str) -> str:
    """构造 B 站视频链接。"""
    target = video_target(video_id)
    if target is None:
        return ""
    kind, value = target
    return (
        f"https://www.bilibili.com/video/{value}"
        if kind == "bvid"
        else f"https://www.bilibili.com/video/av{value}"
    )


# ---------------------------------------------------------------------------
# 读取快照
# ---------------------------------------------------------------------------

_PROCESS_CACHE: dict[str, tuple[float, AssistData | None]] = {}


def _parse_entries(items: object) -> list[AssistEntry]:
    """解析 JSON 里的 entries / candidates 列表。"""
    if not isinstance(items, list):
        return []
    entries: list[AssistEntry] = []
    for item in items:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        video_id = str(item.get("id", ""))
        entries.append(
            AssistEntry(
                id=video_id,
                title=str(item.get("title", "")),
                view=int(item.get("view", 0) or 0),
                url=str(item.get("url", "")) or video_url(video_id),
                engine=str(item.get("engine", "")),
            )
        )
    return entries


def load_assist_data(path: str | Path) -> AssistData | None:
    """读取助攻榜快照；文件不存在或格式错误时返回 None。"""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        modified = path.stat().st_mtime
    except OSError:
        return None
    cached = _PROCESS_CACHE.get(str(path))
    if cached is not None and cached[0] == modified:
        return cached[1]

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _PROCESS_CACHE[str(path)] = (modified, None)
        return None

    levels: dict[str, AssistLevel] = {}
    for level, node in (payload.get("levels") or {}).items():
        if level not in LEVELS or not isinstance(node, dict):
            continue
        levels[level] = AssistLevel(
            level=level,
            threshold=int(node.get("threshold", THRESHOLDS[level])),
            lower=int(node.get("lower", THRESHOLDS[level] * 4 // 5)),
            entries=_parse_entries(node.get("entries")),
            candidates=_parse_entries(node.get("candidates")),
        )
    if not levels:
        _PROCESS_CACHE[str(path)] = (modified, None)
        return None
    data = AssistData(
        generated_at=str(payload.get("generated_at", "")),
        margin_percent=int(payload.get("margin_percent", 20) or 20),
        levels=levels,
    )
    _PROCESS_CACHE[str(path)] = (modified, data)
    return data


# ---------------------------------------------------------------------------
# 候选筛选
# ---------------------------------------------------------------------------


def band_entries(node: AssistLevel) -> list[AssistEntry]:
    """当前落在助攻区间内的候选，按播放量降序。"""
    source = node.candidates or node.entries
    return sorted(
        (entry for entry in source if node.lower <= entry.view < node.threshold),
        key=lambda entry: entry.view,
        reverse=True,
    )


def hot_entries(node: AssistLevel, floor_ratio: float = 0.85) -> list[AssistEntry]:
    """接近门槛、值得在后台频繁刷新播放量的候选。"""
    floor = int(node.lower * floor_ratio)
    return [entry for entry in node.candidates if floor <= entry.view < node.threshold]


# ---------------------------------------------------------------------------
# 排版
# ---------------------------------------------------------------------------


def format_count(number: int) -> str:
    """1.2万 / 224.3万 / 1.2亿 这种易读格式。"""
    if number >= 100_000_000:
        return _trim(number / 100_000_000) + "亿"
    if number >= 10_000:
        return _trim(number / 10_000) + "万"
    return str(number)


def _trim(value: float) -> str:
    text = f"{value:.1f}"
    return text[:-2] if text.endswith(".0") else text


def _format_gap(gap: int) -> str:
    if gap >= 10_000:
        return format_count(gap)
    return f"{gap:,}"


def _format_since(generated_at: str) -> str:
    """把 ISO 时间转成 MM-DD HH:MM（本地时区）。"""
    try:
        moment = datetime.fromisoformat(generated_at)
        return moment.strftime("%m-%d %H:%M")
    except ValueError:
        return generated_at[:16]


def _stale_hint(generated_at: str) -> str:
    """快照超过 2 天时提示重新生成。"""
    try:
        moment = datetime.fromisoformat(generated_at)
    except ValueError:
        return ""
    now = datetime.now(moment.tzinfo)
    if (now - moment).total_seconds() > 2 * 24 * 3600:
        return "（快照已超过 2 天，可重新运行 scripts/build_assist.py 更新候选）"
    return ""


def format_assist(
    data: AssistData,
    level: str,
    *,
    entries: Iterable[AssistEntry] | None = None,
    top_n: int = 10,
    refreshed: bool = True,
    updated_views: dict[str, int] | None = None,
) -> str:
    """生成助攻榜文本。

    Args:
        data: 快照数据。
        level: 殿堂 / 传说 / 神话。
        entries: 指定条目（刷新后的结果）；为空时用快照。
        top_n: 展示条数。
        refreshed: 播放量是否为本轮实时刷新。
        updated_views: 刷新得到的视频号 -> 播放量。
    """
    node = data.levels.get(level)
    threshold = node.threshold if node else THRESHOLDS.get(level, 0)
    lower = node.lower if node else threshold * 4 // 5
    source = list(entries if entries is not None else (node.entries if node else []))

    views = updated_views or {}
    refreshed_entries: list[AssistEntry] = []
    for entry in source:
        view = views.get(entry.id, entry.view)
        if view >= threshold:
            continue  # 已经达成，不再算助攻
        refreshed_entries.append(
            AssistEntry(
                id=entry.id,
                title=entry.title,
                view=view,
                url=entry.url or video_url(entry.id),
                engine=entry.engine,
            )
        )
    refreshed_entries.sort(key=lambda item: item.view, reverse=True)
    shown = refreshed_entries[: max(top_n, 1)]

    lines = [
        f"🎯 {level}助攻榜（{format_count(lower)}–{format_count(threshold)}，"
        f"还差一点就到{level}）"
    ]
    if not shown:
        lines.append("暂时没有还在区间内的助攻曲，等下一次数据刷新吧。")
    for index, entry in enumerate(shown, start=1):
        gap = threshold - entry.view
        suffix = f"｜{entry.engine}" if entry.engine else ""
        lines.append(
            f"{index}. 《{entry.title}》 {format_count(entry.view)}"
            f"（还差 {_format_gap(gap)}）{suffix}"
        )
        if entry.url:
            lines.append(f"   {entry.url}")
    time_hint = _format_since(data.generated_at)
    mode = "实时刷新" if refreshed else "快照数据"
    lines.append(
        f"（数据：{time_hint}｜{mode}；来源 VCPedia 的 B 站数据收集器）"
        + _stale_hint(data.generated_at)
    )
    lines.append(f"发送「助攻 {' / '.join(LEVELS)}」查看其他等级")
    return "\n".join(lines)


def format_no_data() -> str:
    """快照缺失时的提示。"""
    return (
        "📭 助攻榜数据还没生成。\n"
        "请先运行：python scripts/build_assist.py\n"
        "（需要能访问 VCPedia 与 B 站数据收集器）"
    )
