"""P主数据：VCPedia「创作者列表/P主」+ 荣誉曲统计。

数据来源
--------
- ``List:创作者列表/P主``：VCPedia 收录的 P主 列表（名称、条目、简介、B站 UID、别名等）；
- 荣誉曲：插件/构建脚本从各引擎「中文殿堂/传说/神话曲」分类的歌曲页里取到的
  ``{{VOCALOID_Songbox|UP主=...}}`` 字段，按 P主 汇总。

本模块只做纯数据处理（不联网），构建逻辑在 ``assist_builder.py`` 中复用荣誉曲数据；
运行时由插件加载 ``data/producers.json``，因此不需要每次查询都重新统计。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

try:  # 作为插件模块导入
    from . import wiki_parser as wp
except ImportError:  # 独立脚本方式运行
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import wiki_parser as wp

LIST_PAGE = "List:创作者列表/P主"
LIST_PAGE_URL = (
    "https://vcpedia.cn/List:%E5%88%9B%E4%BD%9C%E8%80%85%E5%88%97%E8%A1%A8/P%E4%B8%BB"
)
LEVELS = ("殿堂", "传说", "神话")
LEVEL_ORDER = {level: index for index, level in enumerate(LEVELS)}
MAX_SONGS = 8
MAX_INTRO = 320

_ALIAS_SEP_RE = re.compile(r"[、,，;；/／|&＆]+")
_LINK_RE = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\[\]|]*)?(?:\|([^\[\]]+))?\]\]")
_BILI_ID_RE = re.compile(r"(?:space\.bilibili\.com/)?(\d{3,})", re.I)
_INTRO_SPACE_RE = re.compile(r"[ \t\u3000]+")


@dataclass
class Producer:
    """一位 P主（或创作者）。"""

    name: str
    article: str = ""
    intro: str = ""
    bilibili_id: str = ""
    wyy_id: str = ""
    aliases: list[str] = field(default_factory=list)
    honors: dict[str, int] = field(default_factory=dict)
    songs: list[dict] = field(default_factory=list)
    listed: bool = True

    @property
    def key(self) -> str:
        return normalize_name(self.name)

    @property
    def bilibili_url(self) -> str:
        if not self.bilibili_id:
            return ""
        return f"https://space.bilibili.com/{self.bilibili_id}"

    @property
    def article_url(self) -> str:
        import urllib.parse

        title = self.article or self.name
        return "https://vcpedia.cn/" + urllib.parse.quote(title.replace(" ", "_"))

    @property
    def honor_total(self) -> int:
        return sum(self.honors.values())

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "article": self.article,
            "intro": self.intro,
            "bilibili_id": self.bilibili_id,
            "wyy_id": self.wyy_id,
            "aliases": self.aliases,
            "honors": self.honors,
            "songs": self.songs,
            "listed": self.listed,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> Producer:
        return cls(
            name=str(payload.get("name", "")),
            article=str(payload.get("article", "")),
            intro=str(payload.get("intro", "")),
            bilibili_id=str(payload.get("bilibili_id", "")),
            wyy_id=str(payload.get("wyy_id", "")),
            aliases=[str(item) for item in payload.get("aliases") or []],
            honors={
                str(level): int(count or 0)
                for level, count in (payload.get("honors") or {}).items()
                if level in LEVELS
            },
            songs=[
                {
                    "title": str(item.get("title", "")),
                    "level": str(item.get("level", "")),
                }
                for item in payload.get("songs") or []
                if item.get("title")
            ],
            listed=bool(payload.get("listed", True)),
        )


def normalize_name(name: str) -> str:
    """名称归一化：去首尾空白、压缩空格、忽略大小写。"""
    return _INTRO_SPACE_RE.sub(" ", (name or "").strip()).casefold()


def split_aliases(raw: str | None) -> list[str]:
    """把别名字符串拆成列表（支持 、，,;；/／|& 等分隔）。"""
    if not raw:
        return []
    aliases: list[str] = []
    for part in _ALIAS_SEP_RE.split(wp.strip_wikitext(raw)):
        value = part.strip().strip("`'\"“”")
        if value and len(value) <= 24 and value not in aliases:
            aliases.append(value)
    return aliases


def _article_title(raw: str | None) -> str:
    if not raw:
        return ""
    match = _LINK_RE.search(raw)
    if match:
        return match.group(1).strip()
    return wp.strip_wikitext(raw).strip()


def _clean_bilibili_id(raw: str | None) -> str:
    if not raw:
        return ""
    stripped = raw.strip()
    if stripped.isdigit():
        return stripped
    match = _BILI_ID_RE.search(stripped)
    return match.group(1) if match else ""


def parse_producer_list(wikitext: str) -> list[Producer]:
    """解析 ``List:创作者列表/P主`` 里的 ``{{Producer_list_infobox}}``。"""
    producers: list[Producer] = []
    seen: set[str] = set()
    for name, body in wp.iter_templates(wikitext):
        if wp.normalize_template_name(name) != "producer list infobox":
            continue
        params = wp.parse_template_params(body)
        producer_name = wp.strip_wikitext(params.get("名称") or "").strip()
        if not producer_name:
            continue
        key = normalize_name(producer_name)
        if key in seen:
            continue
        seen.add(key)
        intro = wp.strip_wikitext(params.get("简介") or "").strip()
        intro = _INTRO_SPACE_RE.sub(" ", intro.replace("\n", " "))[:MAX_INTRO]
        producers.append(
            Producer(
                name=producer_name,
                article=_article_title(params.get("条目")),
                intro=intro,
                bilibili_id=_clean_bilibili_id(params.get("bilibili_id")),
                wyy_id=_clean_bilibili_id(params.get("wyy_id")),
                aliases=split_aliases(params.get("bili_alias")),
            )
        )
    return producers


def extract_up_names(raw: str | None) -> list[str]:
    """从 ``UP主`` 参数字符串中提取创作者名称（链接目标 + 纯文本）。"""
    if not raw:
        return []
    names: list[str] = []
    for match in _LINK_RE.finditer(raw):
        target = match.group(1).strip()
        if target.lower().startswith(("file:", "文件:", "category:", "分类:")):
            continue
        if target and target not in names:
            names.append(target)
    plain = wp.strip_wikitext(raw)
    for part in _ALIAS_SEP_RE.split(plain):
        value = part.strip()
        if value and len(value) <= 40 and value not in names:
            names.append(value)
    return names


def _song_sort_key(song: dict) -> tuple[int, str]:
    return (-LEVEL_ORDER.get(song.get("level", ""), -1), song.get("title", ""))


def aggregate_honors(
    producers: list[Producer],
    honor_sets: dict[str, dict[str, dict]],
) -> None:
    """把荣誉曲集合按 P主 汇总，原地更新 ``honors`` / ``songs``。"""
    index: dict[str, Producer] = {}
    for producer in producers:
        for name in [producer.name, producer.article, *producer.aliases]:
            key = normalize_name(name or "")
            if key and key not in index:
                index[key] = producer

    # 标题 -> 最高等级（同一首歌可能同时属于多个等级分类）
    song_levels: dict[int, dict[str, str]] = {
        id(producer): {} for producer in producers
    }
    for level in LEVELS:
        for entry in (honor_sets.get(level) or {}).values():
            title = str(entry.get("title", "")).strip()
            if not title:
                continue
            for raw_name in extract_up_names(entry.get("up", "")):
                key = normalize_name(raw_name)
                if not key:
                    continue
                producer = index.get(key)
                if producer is None:
                    # 不把歌手/社团/官方账号等非 P主 的 UP主 当成 P主 收录
                    continue
                producer.honors[level] = producer.honors.get(level, 0) + 1
                levels = song_levels[id(producer)]
                current = levels.get(title)
                if current is None or LEVEL_ORDER[level] > LEVEL_ORDER[current]:
                    levels[title] = level

    for producer in producers:
        levels = song_levels.get(id(producer)) or {}
        songs = [{"title": title, "level": level} for title, level in levels.items()]
        songs.sort(key=_song_sort_key)
        producer.songs = songs[:MAX_SONGS]
        producer.honors = {
            level: producer.honors.get(level, 0)
            for level in LEVELS
            if producer.honors.get(level)
        }


def build_payload(
    producers: list[Producer],
    honor_sets: dict[str, dict[str, dict]],
    *,
    generated_at: str | None = None,
) -> dict:
    """生成 ``data/producers.json`` 的 payload。"""
    aggregate_honors(producers, honor_sets)
    producers.sort(
        key=lambda item: (
            -sum(item.honors.values()),
            normalize_name(item.name),
        )
    )
    return {
        "generated_at": generated_at
        or datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {
            "list_page": LIST_PAGE,
            "url": LIST_PAGE_URL,
            "honors": "VCPedia 各引擎中文荣誉曲分类 + 歌曲信息框 UP主 字段",
        },
        "count": len(producers),
        "producers": [producer.to_dict() for producer in producers],
    }


def write_payload(payload: dict, path: str | Path) -> None:
    """原子写入 producers.json。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    temp.replace(target)


# ---------------------------------------------------------------------------
# 运行时加载与解析
# ---------------------------------------------------------------------------


@dataclass
class ProducerData:
    """加载后的 P主 数据（带别名索引）。"""

    generated_at: str = ""
    producers: list[Producer] = field(default_factory=list)
    index: dict[str, Producer] = field(default_factory=dict)

    def resolve(self, name: str) -> Producer | None:
        key = normalize_name(name)
        if not key:
            return None
        direct = self.index.get(key)
        if direct is not None:
            return direct
        # 允许「P主:xxx」「《xxx》」之类的输入
        cleaned = re.sub(r"^(?:p主|producer|作者)[:：\s]+", "", key)
        cleaned = cleaned.strip("《》〈〉「」『』\"'")
        if cleaned and cleaned != key:
            return self.index.get(cleaned) or self.index.get(normalize_name(cleaned))
        return None

    def add(self, producer: Producer) -> None:
        self.producers.append(producer)
        for name in [producer.name, producer.article, *producer.aliases]:
            key = normalize_name(name or "")
            if key and key not in self.index:
                self.index[key] = producer


def data_from_payload(payload: dict) -> ProducerData:
    data = ProducerData(generated_at=str(payload.get("generated_at", "")))
    for item in payload.get("producers") or []:
        if not item.get("name") or not item.get("listed", True):
            continue
        data.add(Producer.from_dict(item))
    return data


def load_producers(path: str | Path) -> ProducerData | None:
    """读取 producers.json；文件不存在/损坏时返回 None。"""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    data = data_from_payload(payload)
    return data if data.producers else None


_PRODUCER_TEMPLATES = (
    "Producer",
    "P主信息",
    "ProducerInfo",
    "P主",
)


def parse_producer_page(wikitext: str) -> dict[str, str]:
    """解析 P主 条目里的 ``{{Producer}}`` 信息框（返回清洗后的字段）。"""
    body = wp.find_template(wikitext, *_PRODUCER_TEMPLATES)
    if body is None:
        return {}
    params = wp.parse_template_params(body)
    fields: dict[str, str] = {}
    mapping = {
        "P主名字": "name",
        "艺名": "stage_name",
        "别号": "aliases",
        "性别": "gender",
        "出身": "origin",
        "真名": "real_name",
        "生日": "birthday",
        "状态": "status",
        "活跃年份": "active_years",
        "歌曲风格": "style",
        "B站": "bilibili",
        "微博": "weibo",
        "网易云": "netease",
        "相关人物": "related",
        "合作团体": "groups",
    }
    for raw_key, field_name in mapping.items():
        raw = params.get(raw_key)
        if not raw:
            continue
        if raw_key in ("B站", "微博", "网易云"):
            # 链接字段保留原始外部链接，交给 producer_links() 提取 URL
            value = re.sub(r"\s+", " ", raw.replace("\n", " ")).strip()
        else:
            value = wp.strip_wikitext(raw).strip()
            value = re.sub(r"\s+", " ", value.replace("\n", " "))
        if value:
            fields[field_name] = value
    return fields


def producer_links(fields: dict[str, str]) -> dict[str, str]:
    """从 P主 信息框里提取外部链接（B站/微博/网易云）。"""
    links: dict[str, str] = {}
    for key, label in (("bilibili", "B站"), ("weibo", "微博"), ("netease", "网易云")):
        value = fields.get(key, "")
        match = re.search(r"https?://[^\s\]]+", value)
        if match:
            links[label] = match.group(0).rstrip(".,，。")
    return links


def bilibili_id_from_fields(fields: dict[str, str]) -> str:
    value = fields.get("bilibili", "")
    match = re.search(r"space\.bilibili\.com/(\d+)", value)
    return match.group(1) if match else ""
