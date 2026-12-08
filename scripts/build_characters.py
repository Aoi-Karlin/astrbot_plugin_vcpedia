"""构建本地角色/生日数据（data/characters.json）。

数据来源：VCPedia（https://vcpedia.cn）
- 虚拟歌手角色：各引擎「XX角色」分类下的条目，解析 ``{{人物信息}}`` 的生日、别号等；
- V家相关人士：链入 ``Template:生日祝福`` 的条目（声源、P主等）。

用法：
    python scripts/build_characters.py [--output data/characters.json]

脚本只使用 Python 标准库，不依赖 AstrBot / aiohttp。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_DIR))

import wiki_parser as wp  # noqa: E402  (需要先加入插件目录)

API_URL = "https://vcpedia.cn/api.php"
USER_AGENT = (
    "AstrBotVCPediaDataBuilder/0.1 (https://vcpedia.cn; contact: example@example.com)"
)
BATCH_SIZE = 50
ALIAS_SPLIT_RE = re.compile(r"[、，,／/;；|]+")
ALIAS_MAX_LENGTH = 16
ALIAS_FORBIDDEN_RE = re.compile(r"[\[\]{}<>=#\n]|^https?:")


def api_get(**params: object) -> dict:
    """调用 VCPedia Action API。"""
    query = {
        **params,
        "format": "json",
        "formatversion": "2",
        "utf8": "1",
    }
    url = API_URL + "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.load(response)
            if "error" in payload:
                raise RuntimeError(payload["error"].get("info", payload["error"]))
            return payload
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("unreachable")


def category_members(category: str, limit: int = 500) -> list[str]:
    """列出分类下的条目（自动翻页，最多 limit 条）。"""
    titles: list[str] = []
    params: dict[str, object] = {
        "action": "query",
        "list": "categorymembers",
        "cmtitle": f"Category:{category}",
        "cmlimit": "500",
        "cmnamespace": "0",
        "cmtype": "page",
    }
    while len(titles) < limit:
        payload = api_get(**params)
        titles.extend(
            item["title"]
            for item in payload.get("query", {}).get("categorymembers", [])
        )
        cont = payload.get("continue")
        if not cont:
            break
        params.update(cont)
    return titles[:limit]


def embedded_pages(template: str, limit: int = 500) -> list[str]:
    """列出链入某模板的条目。"""
    titles: list[str] = []
    params: dict[str, object] = {
        "action": "query",
        "list": "embeddedin",
        "eititle": f"Template:{template}",
        "eilimit": "500",
        "einamespace": "0",
    }
    while len(titles) < limit:
        payload = api_get(**params)
        titles.extend(
            item["title"] for item in payload.get("query", {}).get("embeddedin", [])
        )
        cont = payload.get("continue")
        if not cont:
            break
        params.update(cont)
    return titles[:limit]


def fetch_pages(titles: list[str]) -> dict[str, dict]:
    """批量获取 wikitext 与分类。"""
    pages: dict[str, dict] = {}
    for start in range(0, len(titles), BATCH_SIZE):
        batch = titles[start : start + BATCH_SIZE]
        payload = api_get(
            action="query",
            prop="revisions|categories",
            titles="|".join(batch),
            redirects="1",
            rvprop="content",
            rvslots="main",
            cllimit="max",
        )
        for page in payload.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            revisions = page.get("revisions") or []
            wikitext = ""
            if revisions:
                wikitext = (
                    revisions[0].get("slots", {}).get("main", {}).get("content", "")
                    or ""
                )
            pages[page["title"]] = {
                "wikitext": wikitext,
                "categories": [
                    item["title"]
                    for item in page.get("categories", [])
                    if item.get("title")
                ],
            }
        print(f"  已获取 {min(start + BATCH_SIZE, len(titles))}/{len(titles)} 个条目")
    return pages


def clean_aliases(raw: str | None) -> list[str]:
    """从信息框「别号」字段提取可搜索的别名。"""
    text = wp.inline_plain(raw)
    if not text:
        return []
    aliases: list[str] = []
    for item in ALIAS_SPLIT_RE.split(text):
        alias = item.strip(" 　·")
        if not alias or len(alias) > ALIAS_MAX_LENGTH:
            continue
        if ALIAS_FORBIDDEN_RE.search(alias):
            continue
        if alias not in aliases:
            aliases.append(alias)
    return aliases


def build_character(title: str, info: dict[str, dict]) -> dict | None:
    page = info.get(title)
    if not page:
        return None
    wikitext = page["wikitext"]
    categories = page["categories"]
    infobox = wp.parse_character_infobox(wikitext)
    birthday = wp.parse_birthday(infobox.get("生日") or infobox.get("特殊生日"))
    aliases = clean_aliases(infobox.get("别号"))
    real_name = wp.inline_plain(infobox.get("本名"))
    if real_name and wp.normalize_title_input(real_name) != title:
        aliases.append(wp.normalize_title_input(real_name))
    engines = [
        name[:-2]
        for name in wp.category_short_names(categories)
        if name.endswith("角色")
    ]

    record: dict = {
        "title": title,
        "kind": "character",
        "engines": engines,
        "aliases": aliases,
    }
    if birthday:
        month, day = birthday
        record.update(
            {
                "month": month,
                "day": day,
                "birthday": f"{month}月{day}日",
            }
        )
    else:
        record.update({"month": None, "day": None, "birthday": None})
    return record


def build_related(title: str, info: dict[str, dict]) -> dict | None:
    page = info.get(title)
    if not page:
        return None
    body = wp.find_template(page["wikitext"], "生日祝福")
    birthday = None
    if body is not None:
        params = wp.parse_template_params(body)
        candidates = [params[key] for key in sorted(params) if key.isdigit()]
        if candidates:
            birthday = wp.parse_birthday(candidates[0])
    if birthday is None:
        return None
    month, day = birthday
    return {
        "title": title,
        "kind": "related",
        "engines": [],
        "aliases": [],
        "month": month,
        "day": day,
        "birthday": f"{month}月{day}日",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 VCPedia 角色/生日数据")
    parser.add_argument(
        "--output",
        type=Path,
        default=PLUGIN_DIR / "data" / "characters.json",
        help="输出文件路径",
    )
    args = parser.parse_args()

    print("1/4 收集虚拟歌手角色条目…")
    role_titles: list[str] = []
    for category in wp.ROLE_CATEGORIES:
        try:
            members = category_members(category)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! 分类 {category} 获取失败：{exc}")
            continue
        print(f"  - {category}: {len(members)}")
        for title in members:
            if title not in role_titles:
                role_titles.append(title)

    print(f"2/4 获取 {len(role_titles)} 个角色条目的 wikitext…")
    role_info = fetch_pages(role_titles)

    print("3/4 收集 V家相关人士（生日祝福模板）…")
    related_titles = [
        title for title in embedded_pages("生日祝福") if title not in role_info
    ]
    related_info = fetch_pages(related_titles) if related_titles else {}

    print("4/4 解析并写入数据…")
    characters: list[dict] = []
    for title in role_titles:
        record = build_character(title, role_info)
        if record:
            characters.append(record)
    related: list[dict] = []
    for title in related_titles:
        record = build_related(title, related_info)
        if record:
            related.append(record)

    def sort_key(item: dict) -> tuple:
        if item.get("month") is None:
            return (13, 32, item["title"])
        return (item["month"], item["day"], item["title"])

    characters.sort(key=sort_key)
    related.sort(key=sort_key)

    # 别名去重：同一别名指向多个条目时视为有歧义，不参与索引
    alias_owner: dict[str, str] = {}
    ambiguous: set[str] = set()
    for record in characters:
        for name in [record["title"], *record["aliases"]]:
            key = re.sub(r"[\s\u3000]+", "", name).casefold()
            if not key:
                continue
            if key in alias_owner and alias_owner[key] != record["title"]:
                ambiguous.add(key)
            else:
                alias_owner[key] = record["title"]
    for record in characters:
        record["aliases"] = [
            alias
            for alias in record["aliases"]
            if re.sub(r"[\s\u3000]+", "", alias).casefold() not in ambiguous
        ]

    payload = {
        "generated_at": datetime.now(timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
        "source": "https://vcpedia.cn",
        "characters": characters + related,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )

    with_birthday = sum(1 for record in characters if record.get("birthday"))
    print(
        f"完成：{len(characters)} 个角色（{with_birthday} 个有生日），"
        f"{len(related)} 个相关人士 -> {args.output}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
