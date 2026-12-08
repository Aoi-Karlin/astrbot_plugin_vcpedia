"""VCPedia wikitext 解析工具。

该模块不依赖 AstrBot 与网络请求，方便单独进行单元测试：
- 轻量模板扫描（支持嵌套模板）
- 模板参数拆分
- wikitext -> 纯文本
- 章节 / 导言 / 信息框提取
- VCPedia 分类语义解析（歌曲、歌手、殿堂曲、投稿日期）

VCPedia（https://vcpedia.cn）使用 MediaWiki + 大量中文语义模板，
其中歌曲信息框 ``{{VOCALOID_Songbox}}``、角色信息框 ``{{人物信息}}``
的字段相对稳定，本模块按“模板名 + 参数”的方式读取，避免依赖 HTML 结构。
"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator

# ---------------------------------------------------------------------------
# 模板扫描与参数解析
# ---------------------------------------------------------------------------


def _scan_template(text: str, start: int) -> tuple[str, int] | None:
    """从 ``text[start]`` 处的 ``{{`` 开始扫描一个完整模板。

    Returns:
        (模板内部文本, 模板结束后的下标)，未闭合时返回 None。
    """
    if not text.startswith("{{", start):
        return None
    depth = 1
    i = start + 2
    while i < len(text):
        if text.startswith("{{", i):
            depth += 1
            i += 2
        elif text.startswith("}}", i):
            depth -= 1
            if depth == 0:
                return text[start + 2 : i], i + 2
            i += 2
        else:
            i += 1
    return None


def _template_name(body: str) -> str:
    """取模板名：第一个 ``|`` / 换行之前的文本。"""
    name = re.split(r"[|\n]", body, maxsplit=1)[0]
    return name.strip()


def normalize_template_name(name: str) -> str:
    """统一模板名写法：下划线视作空格、忽略大小写与首尾空白。"""
    return re.sub(r"\s+", " ", name.replace("_", " ")).strip().lower()


def iter_templates(text: str) -> Iterator[tuple[str, str]]:
    """遍历文本中的模板（仅最外层），产出 ``(模板名, 内部文本)``。"""
    i = 0
    while i < len(text):
        if text.startswith("{{", i):
            scanned = _scan_template(text, i)
            if scanned is None:
                return
            body, i = scanned
            yield _template_name(body), body
        else:
            i += 1


def find_template(text: str, *names: str) -> str | None:
    """查找第一个名字匹配的模板，返回其内部文本（不含 ``{{}}``）。"""
    wanted = {normalize_template_name(name) for name in names}
    for name, body in iter_templates(text):
        if normalize_template_name(name) in wanted:
            return body
    return None


def split_top_level(text: str, sep: str = "|") -> list[str]:
    """按顶层分隔符拆分，忽略 ``{{...}}`` / ``[[...]]`` 内部的分隔符。"""
    parts: list[str] = []
    buf: list[str] = []
    brace = 0
    bracket = 0
    i = 0
    while i < len(text):
        if text.startswith("{{", i):
            brace += 1
            buf.append("{{")
            i += 2
            continue
        if text.startswith("}}", i) and brace > 0:
            brace -= 1
            buf.append("}}")
            i += 2
            continue
        if text.startswith("[[", i):
            bracket += 1
            buf.append("[[")
            i += 2
            continue
        if text.startswith("]]", i) and bracket > 0:
            bracket -= 1
            buf.append("]]")
            i += 2
            continue
        char = text[i]
        if char == sep and brace == 0 and bracket == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(char)
        i += 1
    parts.append("".join(buf))
    return parts


def parse_template_params(body: str) -> dict[str, str]:
    """解析模板参数。

    - 命名参数：``|键=值`` -> ``{"键": "值"}``
    - 位置参数：``|值1|值2`` -> ``{"1": "值1", "2": "值2"}``

    注意：值中可能包含 ``=``（例如 URL 参数），只有键看起来像参数名时才按
    命名参数处理。
    """
    params: dict[str, str] = {}
    positional: list[str] = []
    chunks = split_top_level(body)
    for chunk in chunks[1:]:
        key, sep, value = chunk.partition("=")
        stripped_key = key.strip()
        if (
            sep
            and stripped_key
            and _PARAM_KEY_RE.fullmatch(stripped_key)
            and not stripped_key.isdigit()
        ):
            params[stripped_key] = value.strip()
        else:
            positional.append(chunk.strip())
    for index, value in enumerate(positional, start=1):
        params[str(index)] = value
    return params


_PARAM_KEY_RE = re.compile(r"[^\s=<>{}|\[\]]+")


# 这些模板在正文中应当保留显示文本，而不是整个丢弃。
_TEMPLATE_TEXT_RULES: dict[str, str] = {
    "黑幕": "first",
    "隐藏": "first",
    "胡话": "first",
    "吐槽": "first",
    "spoiler": "first",
    "ruby": "first",
    "ruby-ja": "first",
    "ruby-en": "first",
    "color": "last",
    "coloured": "last",
    "coloredlink": "last",
    "color block": "last",
    "color block/wl": "last",
    "彩色文字": "last",
    "lang": "last",
    "le": "last",
    "nowrap": "last",
    "small": "last",
    "big": "last",
    "center": "last",
}


def _template_display_text(name: str, body: str) -> str:
    """把白名单模板转换为纯文本；其它模板返回空串（直接丢弃）。"""
    rule = _TEMPLATE_TEXT_RULES.get(normalize_template_name(name))
    if rule is None:
        return ""
    params = parse_template_params(body)
    positional = [params[key] for key in sorted(params) if key.isdigit()]
    if not positional:
        return ""
    return positional[0] if rule == "first" else positional[-1]


# ---------------------------------------------------------------------------
# wikitext -> 纯文本
# ---------------------------------------------------------------------------

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_REF_RE = re.compile(r"<ref[^>]*>.*?</ref>", re.S | re.I)
_REF_SELF_RE = re.compile(r"<ref[^>]*/\s*>", re.I)
_TABLE_RE = re.compile(r"\{\|.*?\|\}", re.S)
_HTML_TABLE_RE = re.compile(r"<table\b.*?</table>", re.S | re.I)
_FILE_LINK_RE = re.compile(
    r"\[\[\s*(?:file|image|文件|图像|档案)\s*:[^\[\]]*\]\]", re.I
)
_CATEGORY_LINK_RE = re.compile(r"\[\[\s*(?:category|分类)\s*:[^\[\]]*\]\]", re.I)
_INTERWIKI_LINK_RE = re.compile(r"\[\[[a-z]{2,3}:[^\[\]]*\]\]", re.I)
_PIPED_LINK_RE = re.compile(r"\[\[([^\[\]|]+)\|([^\[\]]+)\]\]")
_BARE_LINK_RE = re.compile(r"\[\[([^\[\]|]+)\]\]")
_EXTERNAL_LINK_RE = re.compile(r"\[(?:https?:)?//[^\s\]]+\s+([^\]]+)\]")
_EXTERNAL_LINK_ONLY_RE = re.compile(r"\[(?:https?:)?//[^\]]+\]")
_HEADING_RE = re.compile(r"^={1,6}\s*(.+?)\s*=*\s*$", re.M)
_LIST_MARK_RE = re.compile(r"^[*#:;]+\s*", re.M)
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_TAG_RE = re.compile(r"<[^>\n]+>")
_BOLD_ITALIC_RE = re.compile(r"'{2,}")
_MAGIC_RE = re.compile(r"__[A-Z]+__")
_MULTI_SPACE_RE = re.compile(r"[ \t\u3000]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def strip_wikitext(text: str, *, _depth: int = 0) -> str:
    """把 wikitext 粗略转换为适合聊天阅读的纯文本。

    只做展示用途的轻量转换，不追求与 MediaWiki 解析器一致：
    丢弃引用、表格、文件与分类链接、多数语义模板，保留正文与链接文字。
    """
    if not text:
        return ""
    if _depth > 8:  # 防御异常嵌套
        return ""

    text = _COMMENT_RE.sub("", text)
    text = _REF_RE.sub("", text)
    text = _REF_SELF_RE.sub("", text)
    text = _HTML_TABLE_RE.sub("", text)
    text = _TABLE_RE.sub("", text)

    # 模板：只保留白名单模板的展示文本，其余整体丢弃
    pieces: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("{{", i):
            scanned = _scan_template(text, i)
            if scanned is not None:
                body, end = scanned
                display = _template_display_text(_template_name(body), body)
                if display:
                    pieces.append(strip_wikitext(display, _depth=_depth + 1))
                i = end
                continue
        pieces.append(text[i])
        i += 1
    text = "".join(pieces)

    text = _FILE_LINK_RE.sub("", text)
    text = _CATEGORY_LINK_RE.sub("", text)
    text = _INTERWIKI_LINK_RE.sub("", text)
    text = _PIPED_LINK_RE.sub(lambda m: m.group(2), text)
    text = _BARE_LINK_RE.sub(lambda m: m.group(1), text)
    text = _EXTERNAL_LINK_RE.sub(lambda m: m.group(1), text)
    text = _EXTERNAL_LINK_ONLY_RE.sub("", text)

    text = _BR_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = _HEADING_RE.sub(lambda m: m.group(1), text)
    text = _LIST_MARK_RE.sub("", text)
    text = _BOLD_ITALIC_RE.sub("", text)
    text = _MAGIC_RE.sub("", text)
    text = html.unescape(text)

    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines).strip()
    return _MULTI_NEWLINE_RE.sub("\n\n", text)


def inline_plain(text: str | None) -> str:
    """把一段 wikitext 压缩成单行纯文本（用于信息框字段）。"""
    if not text:
        return ""
    plain = strip_wikitext(text)
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain.strip(" \t·")


# ---------------------------------------------------------------------------
# 章节、导言、信息框
# ---------------------------------------------------------------------------

_HEADING_FULL_RE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$", re.M)


def extract_section(text: str, *keywords: str) -> str:
    """取出第一个标题包含任一关键词的章节正文（不含标题）。"""
    headings = list(_HEADING_FULL_RE.finditer(text))
    for index, match in enumerate(headings):
        title = strip_wikitext(match.group(2))
        if any(keyword in title for keyword in keywords):
            level = len(match.group(1))
            start = match.end()
            end = len(text)
            for later in headings[index + 1 :]:
                if len(later.group(1)) <= level:
                    end = later.start()
                    break
            return strip_wikitext(text[start:end])
    return ""


def extract_lead(text: str) -> str:
    """取出第一个章节标题之前的导言（信息框等模板会被清理掉）。"""
    match = _HEADING_FULL_RE.search(text)
    lead = text[: match.start()] if match else text
    plain = strip_wikitext(lead)
    return re.sub(r"\n{2,}", "\n", plain).strip()


def parse_songbox(wikitext: str) -> dict[str, str]:
    """解析歌曲信息框。返回原始参数字典（值未清洗），找不到时返回空字典。"""
    body = find_template(
        wikitext,
        "VOCALOID_Songbox",
        "VOCALOID Songbox",
        "VOCALOID_SongBox",
    )
    if body is None:
        return {}
    return parse_template_params(body)


def parse_character_infobox(wikitext: str) -> dict[str, str]:
    """解析虚拟歌手/角色信息框 ``{{人物信息}}``。"""
    body = find_template(wikitext, "人物信息", "虚拟歌手信息")
    if body is None:
        return {}
    return parse_template_params(body)


_BIRTHDAY_RE = re.compile(r"(?:(\d{4})\s*年)?\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")


def parse_birthday(value: str | None) -> tuple[int, int] | None:
    """从 ``7月12日`` / ``2007年8月31日`` 之类的文本中解析 (月, 日)。"""
    if not value:
        return None
    match = _BIRTHDAY_RE.search(value)
    if not match:
        return None
    month, day = int(match.group(2)), int(match.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return month, day


# ---------------------------------------------------------------------------
# 分类语义
# ---------------------------------------------------------------------------

# 虚拟歌手角色分类（用于构建本地角色/生日数据）
ROLE_CATEGORIES: tuple[str, ...] = (
    "ACE Studio角色",
    "AISingers角色",
    "CeVIO角色",
    "DeepVocal角色",
    "DiffSinger角色",
    "Espoir Songster角色",
    "MUTA角色",
    "NEUTRINO角色",
    "NNSVS角色",
    "Sharpkey角色",
    "Synthesizer V角色",
    "TALQu角色",
    "UTAU角色",
    "VOCALOID角色",
    "VOICEVOX角色",
    "VocalSharp角色",
    "Vogen角色",
    "VoiSona角色",
    "X Studio角色",
)

# 中文 V 家荣誉曲的引擎前缀（分类命名规则：``{引擎}中文{等级}曲``）
HONOR_ENGINES: tuple[str, ...] = (
    "VOCALOID",
    "ACE",
    "Synthesizer V",
    "X Studio",
    "UTAU",
    "DiffSinger",
    "DeepVocal",
    "Sharpkey",
    "MUTA",
    "VocalSharp",
    "袅袅虚拟歌手",
)

ENGINE_DISPLAY: dict[str, str] = {
    "VOCALOID": "VOCALOID",
    "ACE": "ACE Studio",
    "Synthesizer V": "Synthesizer V",
    "X Studio": "X Studio",
    "UTAU": "UTAU",
    "DiffSinger": "DiffSinger",
    "DeepVocal": "DeepVocal",
    "Sharpkey": "Sharpkey",
    "MUTA": "MUTA",
    "VocalSharp": "VocalSharp",
    "袅袅虚拟歌手": "袅袅",
}

HONOR_LEVELS: tuple[str, ...] = ("殿堂曲", "传说曲", "神话曲")
HONOR_LEVEL_LABELS: dict[str, str] = {
    "殿堂曲": "殿堂",
    "传说曲": "传说",
    "神话曲": "神话",
}

_DATE_CATEGORY_RE = re.compile(r"^(\d{1,2})月(\d{1,2})日投稿的音乐作品$")
_YEAR_CATEGORY_RE = re.compile(r"^(\d{4})年投稿的音乐作品$")


def category_short_name(category: str) -> str:
    """``Category:洛天依歌曲`` / ``分类:洛天依歌曲`` -> ``洛天依歌曲``。"""
    return re.split(r"[:：]", category, maxsplit=1)[-1].strip()


def category_short_names(categories: list[str]) -> list[str]:
    return [category_short_name(category) for category in categories]


def song_singers(categories: list[str]) -> list[str]:
    """从 ``洛天依歌曲`` / ``言和歌曲`` 这类分类推断演唱者。"""
    singers: list[str] = []
    for name in category_short_names(categories):
        if not name.endswith("歌曲") or name == "歌曲":
            continue
        if name.startswith("使用") or "角色" in name or "投稿" in name:
            continue
        singer = name[: -len("歌曲")].strip()
        if singer and singer not in singers:
            singers.append(singer)
    return singers


def honor_categories(categories: list[str]) -> list[str]:
    """从分类中提取荣誉曲分类，按神话 > 传说 > 殿堂排序。"""
    found: list[str] = []
    for name in category_short_names(categories):
        if name.endswith(HONOR_LEVELS) and name not in found:
            found.append(name)

    def sort_key(name: str) -> tuple[int, str]:
        for index, level in enumerate(HONOR_LEVELS[::-1]):  # 神话曲优先
            if name.endswith(level):
                return index, name
        return len(HONOR_LEVELS), name

    return sorted(found, key=sort_key)


def publish_dates_from_categories(categories: list[str]) -> list[tuple[int, int]]:
    """从 ``7月13日投稿的音乐作品`` 分类推断投稿月日（可能有多条，如重制版）。"""
    dates: list[tuple[int, int]] = []
    for name in category_short_names(categories):
        match = _DATE_CATEGORY_RE.match(name)
        if match:
            value = (int(match.group(1)), int(match.group(2)))
            if value not in dates:
                dates.append(value)
    return dates


def publish_years_from_categories(categories: list[str]) -> list[int]:
    years: list[int] = []
    for name in category_short_names(categories):
        match = _YEAR_CATEGORY_RE.match(name)
        if match:
            year = int(match.group(1))
            if year not in years:
                years.append(year)
    return years


def sort_engines(engines: list[str]) -> list[str]:
    """按常见认知顺序排列引擎名（VOCALOID 优先）。"""
    return sorted(
        engines,
        key=lambda engine: (
            _ENGINE_ORDER.get(engine, len(_ENGINE_ORDER)),
            engine,
        ),
    )


_ENGINE_ORDER: dict[str, int] = {
    "VOCALOID": 0,
    "ACE Studio": 1,
    "X Studio": 2,
    "Synthesizer V": 3,
    "DiffSinger": 4,
    "DeepVocal": 5,
    "VocalSharp": 6,
    "Sharpkey": 7,
    "MUTA": 8,
    "AISingers": 9,
    "Vogen": 10,
    "Espoir Songster": 11,
    "袅袅虚拟歌手": 12,
    "UTAU": 20,
    "CeVIO": 21,
    "NEUTRINO": 22,
    "NNSVS": 23,
    "TALQu": 24,
    "VOICEVOX": 25,
    "VoiSona": 26,
}


def engine_names(categories: list[str]) -> list[str]:
    """从 ``VOCALOID角色`` 之类的分类提取引擎显示名。"""
    engines: list[str] = []
    for name in category_short_names(categories):
        if not name.endswith("角色"):
            continue
        engine = name[: -len("角色")].strip()
        if engine and engine not in engines:
            engines.append(engine)
    return engines


def is_disambiguation(categories: list[str]) -> bool:
    return any(name == "消歧义页" for name in category_short_names(categories))


def looks_like_song(wikitext: str, categories: list[str]) -> bool:
    """判断一个页面是否是歌曲条目。"""
    if parse_songbox(wikitext):
        return True
    if song_singers(categories):
        return True
    return bool(honor_categories(categories))


def looks_like_character(wikitext: str, categories: list[str]) -> bool:
    """判断一个页面是否是虚拟歌手/角色条目。"""
    if parse_character_infobox(wikitext):
        return True
    return bool(engine_names(categories))


# ---------------------------------------------------------------------------
# 文本小工具
# ---------------------------------------------------------------------------

_QUOTE_CHARS = "《》【】「」『』“”\"'‘’ \t\u3000"


def normalize_title_input(text: str) -> str:
    """清洗用户输入的标题：去掉书名号/引号/多余空白。"""
    cleaned = (text or "").strip()
    cleaned = cleaned.replace("\u3000", " ")
    cleaned = cleaned.strip(_QUOTE_CHARS)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def display_title(title: str) -> str:
    """去掉消歧义后缀，用于展示：``标本(墨清弦)`` -> ``标本``。"""
    return re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", title).strip() or title
