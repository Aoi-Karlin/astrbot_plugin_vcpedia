"""构建「助攻榜」数据（data/assist.json）。

该模块同时被插件后台任务复用：插件会定期调用 :func:`build` 自动刷新助攻榜，
不需要手动运行 scripts/build_assist.py。

思路
----
「助攻」指给播放量还差一点就达成荣誉的曲子补量。本脚本用 VCPedia 的
B 站数据收集器（vcpedia.cn 页面里的 BilibiliCount 同款后端）批量取当前播放量：

- 殿堂助攻：从最近若干期「周刊虚拟歌手中文曲排行榜」榜单里取播放量 < 10万的曲目，
  再逐个查询实时播放量，筛出 8万–10万 的曲目；
- 传说助攻：VCPedia 各引擎「中文殿堂曲」分类里、尚未进入「传说曲」的曲目，
  筛出 80万–100万；
- 神话助攻：各引擎「中文传说曲」分类里、尚未进入「神话曲」的曲目，筛出 800万–1000万。

数据由脚本离线生成，插件运行时只读快照，并可用收集器刷新展示条目的播放量。

用法：
    python scripts/build_assist.py                # 完整构建
    python scripts/build_assist.py --dry-run      # 只统计候选，不请求 B 站数据
    python scripts/build_assist.py --issues 8 --top 40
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

PLUGIN_DIR = Path(__file__).resolve().parent
OUTPUT_FILE = PLUGIN_DIR / "data" / "assist.json"
PRODUCERS_FILE = PLUGIN_DIR / "data" / "producers.json"

try:  # 作为插件模块导入
    from . import producers as producer_data
    from . import wiki_parser as wp
except ImportError:  # 独立脚本方式运行
    sys.path.insert(0, str(PLUGIN_DIR))
    import producers as producer_data
    import wiki_parser as wp

API_URL = "https://vcpedia.cn/api.php"
COLLECTOR_URL = "https://moegirlpedia.annangela.cn/bilibiliCollector/video"
USER_AGENT = (
    "AstrBotVCPediaAssistBuilder/0.1 (https://vcpedia.cn; contact: example@example.com)"
)
COLLECTOR_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
LEVELS: dict[str, int] = {"殿堂": 100_000, "传说": 1_000_000, "神话": 10_000_000}
# 与插件保持一致的引擎顺序
ENGINE_ORDER = (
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
BATCH_SIZE = 20
COLLECTOR_RETRIES = 3
CATEGORY_BATCH = 50


# ---------------------------------------------------------------------------
# VCPedia API
# ---------------------------------------------------------------------------


def api_get(**params: object) -> dict:
    params = {**params, "format": "json", "formatversion": "2", "utf8": "1"}
    url = API_URL + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.load(response)
            if "error" in payload:
                raise RuntimeError(payload["error"].get("info", payload["error"]))
            return payload
        except Exception:  # noqa: BLE001
            if attempt == 2:
                raise
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError("unreachable")


def category_titles(category: str, limit: int = 5000) -> list[str]:
    """列出分类下的条目（自动翻页）。"""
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


def fetch_wikitexts(titles: list[str]) -> dict[str, str]:
    """批量获取页面 wikitext。"""
    pages: dict[str, str] = {}
    for offset in range(0, len(titles), CATEGORY_BATCH):
        batch = titles[offset : offset + CATEGORY_BATCH]
        payload = api_get(
            action="query",
            prop="revisions",
            titles="|".join(batch),
            redirects="1",
            rvprop="content",
            rvslots="main",
        )
        for page in payload.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            revisions = page.get("revisions") or []
            content = ""
            if revisions:
                content = (
                    revisions[0].get("slots", {}).get("main", {}).get("content", "")
                    or ""
                )
            pages[page["title"]] = content
        print(f"    页面 {min(offset + CATEGORY_BATCH, len(titles))}/{len(titles)}")
    return pages


_BILIBILI_URL_RE = re.compile(
    r"bilibili\.com/video/(av\d+|BV[0-9A-Za-z]{10})", re.IGNORECASE
)
_RAW_ID_RE = re.compile(r"^\s*(av\d+|BV[0-9A-Za-z]{10}|\d+)\s*$", re.IGNORECASE)


def extract_video_id(wikitext: str) -> str | None:
    """从歌曲页 wikitext 中提取 B 站视频号。"""
    box = wp.parse_songbox(wikitext)
    raw = (box.get("bb_id") or "").strip()
    match = _RAW_ID_RE.match(raw)
    if match:
        return match.group(1)
    match = _BILIBILI_URL_RE.search(wikitext)
    return match.group(1) if match else None


def normalize_video_id(video_id: str) -> tuple[str, str] | None:
    """规范化视频号：返回 ("aid", 数字) 或 ("bvid", "BV...")。"""
    value = (video_id or "").strip()
    if not value:
        return None
    if value.lower().startswith("bv"):
        return "bvid", "BV" + value[2:]
    match = re.search(r"\d+", value)
    if not match:
        return None
    return "aid", match.group(0)


def video_url(video_id: str) -> str:
    kind, value = normalize_video_id(video_id) or ("aid", video_id)
    return (
        f"https://www.bilibili.com/video/{value}"
        if kind == "bvid"
        else (f"https://www.bilibili.com/video/av{value}")
    )


# ---------------------------------------------------------------------------
# 荣誉曲集合
# ---------------------------------------------------------------------------


def load_honor_sets() -> dict[str, dict[str, dict]]:
    """返回 ``{等级: {视频号: {"title": 标题, "engine": 引擎, "up": UP主参数}}}``。"""
    sets: dict[str, dict[str, dict]] = {level: {} for level in LEVELS}
    for engine in ENGINE_ORDER:
        for level in LEVELS:
            category = f"{engine}中文{level}曲"
            try:
                titles = category_titles(category)
            except Exception as exc:  # noqa: BLE001
                print(f"  ! 分类 {category} 获取失败：{exc}")
                continue
            if not titles:
                continue
            pages = fetch_wikitexts(titles)
            found = 0
            for title, wikitext in pages.items():
                video_id = extract_video_id(wikitext)
                if not video_id:
                    continue
                _, value = normalize_video_id(video_id) or ("", "")
                if not value:
                    continue
                box = wp.parse_songbox(wikitext)
                up = (box.get("UP主") or box.get("P主") or "").strip()
                sets[level][value] = {"title": title, "engine": engine, "up": up}
                found += 1
            print(f"  - {category}: 条目 {len(titles)}，取到视频号 {found}")
    return sets


def load_producer_list() -> list[producer_data.Producer]:
    """读取 VCPedia「创作者列表/P主」页面并解析。"""
    payload = api_get(
        action="parse",
        page=producer_data.LIST_PAGE,
        prop="wikitext",
    )
    wikitext = payload.get("parse", {}).get("wikitext", "")
    if not wikitext:
        raise RuntimeError("P主列表页面为空")
    return producer_data.parse_producer_list(wikitext)


def build_producers(
    honor_sets: dict[str, dict[str, dict]] | None = None,
    output_path: Path | str | None = None,
) -> dict:
    """构建 ``data/producers.json``（P主列表 + 荣誉曲统计）。"""
    if honor_sets is None:
        print("读取荣誉曲分类（用于统计 P主 荣誉）…")
        honor_sets = load_honor_sets()
    print("读取 VCPedia P主 列表…")
    producer_list = load_producer_list()
    print(f"   P主 列表：{len(producer_list)} 位")
    payload = producer_data.build_payload(producer_list, honor_sets)
    target = Path(output_path) if output_path else PRODUCERS_FILE
    producer_data.write_payload(payload, target)
    with_honors = sum(
        1 for item in payload["producers"] if sum(item["honors"].values())
    )
    print(f"完成 -> {target}（其中 {with_honors} 位有荣誉曲）")
    return payload


# ---------------------------------------------------------------------------
# 周刊助攻候选
# ---------------------------------------------------------------------------


def latest_weekly_issues(count: int) -> list[tuple[int, str]]:
    """找出最近 ``count`` 期周刊。"""
    titles: list[str] = []
    params: dict[str, object] = {
        "action": "query",
        "list": "allpages",
        "apnamespace": "0",
        "apprefix": "周刊虚拟歌手中文曲排行榜",
        "aplimit": "500",
    }
    while True:
        payload = api_get(**params)
        titles.extend(
            item["title"] for item in payload.get("query", {}).get("allpages", [])
        )
        cont = payload.get("continue")
        if not cont:
            break
        params.update(cont)
    issues: list[int] = []
    for title in titles:
        match = re.fullmatch(r"周刊虚拟歌手中文曲排行榜(\d+)", title)
        if match:
            issues.append(int(match.group(1)))
    issues.sort()
    return [(number, f"周刊虚拟歌手中文曲排行榜{number}") for number in issues[-count:]]


def weekly_candidates(count: int) -> list[dict]:
    """从最近几期周刊中取播放量尚未到 10 万的曲目。"""
    candidates: dict[str, dict] = {}
    for number, page in latest_weekly_issues(count):
        payload = api_get(action="parse", page=page, prop="wikitext")
        wikitext = payload.get("parse", {}).get("wikitext", "")
        added = 0
        for name, body in wp.iter_templates(wikitext):
            if "ranking/bricks" not in wp.normalize_template_name(name):
                continue
            params = wp.parse_template_params(body)
            raw_id = (params.get("id") or "").strip()
            title = wp.strip_wikitext(params.get("曲名") or "").strip()
            if not raw_id or not title:
                continue
            play = params.get("播放", "").strip()
            if play.isdigit() and int(play) >= LEVELS["殿堂"]:
                continue
            normalized = normalize_video_id(raw_id)
            if not normalized:
                continue
            _, value = normalized
            if value not in candidates:
                candidates[value] = {
                    "id": raw_id,
                    "title": title,
                    "issue": number,
                }
                added += 1
        print(f"  - 周刊第 {number} 期：新增候选 {added}（累计 {len(candidates)}）")
    return list(candidates.values())


# ---------------------------------------------------------------------------
# 收集器批量取播放量
# ---------------------------------------------------------------------------


def collector_fetch(ids: list[tuple[str, str]]) -> dict[str, dict]:
    """批量请求收集器，返回 ``{视频号: {"view": n, "title": t}}``。

    Args:
        ids: ``[("aid"|"bvid", value), ...]``
    """
    results: dict[str, dict] = {}
    if not ids:
        return results
    kind, values = ids[0][0], [value for _, value in ids]
    params = {kind: "|".join(values)}
    url = COLLECTOR_URL + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": COLLECTOR_UA,
            "Referer": "https://vcpedia.cn/",
            "Accept": "application/json",
        },
    )
    for attempt in range(COLLECTOR_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = json.load(response)
            videos = payload.get("query", {}).get("videos", {}).get(kind, {}) or {}
            for key, item in videos.items():
                data = item.get("data")
                if not data or item.get("status") != "ok":
                    continue
                view = data.get("view")
                if not isinstance(view, int):
                    continue
                value = key if kind == "aid" else f"BV{key}"
                results[value] = {"view": view, "title": data.get("title", "")}
            return results
        except Exception as exc:  # noqa: BLE001
            if attempt + 1 >= COLLECTOR_RETRIES:
                print(f"    ! 收集器请求失败（{len(values)} 个）：{exc}")
                break
            time.sleep(1.5 * (attempt + 1))
    return results


def scan_candidates(
    candidates: list[dict], label: str, workers: int = 3
) -> dict[str, dict]:
    """把候选列表分批送进收集器，返回 ``{视频号: {"view","title"}}``。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    views: dict[str, dict] = {}
    for kind in ("aid", "bvid"):
        values = [
            (kind, item["_value"]) for item in candidates if item["_kind"] == kind
        ]
        total = len(values)
        batches = [
            values[offset : offset + BATCH_SIZE]
            for offset in range(0, total, BATCH_SIZE)
        ]
        print(
            f"  [{label}] {kind} 共 {total} 个，{len(batches)} 批，{workers} 并发",
            flush=True,
        )
        done = 0
        with ThreadPoolExecutor(max_workers=max(workers, 1)) as executor:
            futures = {
                executor.submit(collector_fetch, batch): len(batch) for batch in batches
            }
            for future in as_completed(futures):
                try:
                    part = future.result()
                except Exception as exc:  # noqa: BLE001
                    print(f"    ! 批次异常：{exc}", flush=True)
                    part = {}
                views.update(part)
                done += futures[future]
                print(
                    f"    {min(done, total)}/{total}（成功 {len(part)}）",
                    flush=True,
                )
    return views


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def build(
    margin_percent: int = 20,
    top: int = 60,
    issues: int = 16,
    dry_run: bool = False,
    workers: int = 3,
    output_path: Path | str | None = None,
    producers_path: Path | str | None = None,
) -> dict:
    print("1/4 读取荣誉曲分类（殿堂/传说/神话）…")
    honor = load_honor_sets()
    try:
        build_producers(honor, producers_path)
    except Exception as exc:  # noqa: BLE001 - P主数据失败不影响助攻榜
        print(f"! P主数据构建失败（不影响助攻榜）：{exc}")

    print("2/4 从周刊收集殿堂助攻候选…")
    weekly = weekly_candidates(issues)
    for item in weekly:
        kind, value = normalize_video_id(item["id"]) or ("aid", "")
        item["_kind"], item["_value"] = kind, value

    hall = honor["殿堂"]
    legend = honor["传说"]
    myth = honor["神话"]

    print(
        f"   荣誉集合：殿堂 {len(hall)}，传说 {len(legend)}，神话 {len(myth)}；"
        f"周刊候选 {len(weekly)}"
    )

    # 殿堂助攻：周刊候选 - 已是殿堂
    hall_assist: dict[str, dict] = {}
    for item in weekly:
        value = item["_value"]
        if not value or value in hall:
            continue
        hall_assist[value] = {
            "id": item["id"],
            "title": item["title"],
            "current_level": "殿堂",
            "source": f"周刊第{item.get('issue', '')}期",
            "_kind": item["_kind"],
            "_value": value,
        }

    # 传说助攻：殿堂 - 传说 - 神话
    legend_assist: dict[str, dict] = {}
    for value, meta in hall.items():
        if value in legend:
            continue
        legend_assist[value] = {
            "id": value,
            "title": meta["title"],
            "current_level": "殿堂",
            "engine": meta["engine"],
            "source": "殿堂曲分类",
            "_kind": normalize_video_id(value)[0],
            "_value": value,
        }

    # 神话助攻：传说 - 神话
    myth_assist: dict[str, dict] = {}
    for value, meta in legend.items():
        if value in myth:
            continue
        myth_assist[value] = {
            "id": value,
            "title": meta["title"],
            "current_level": "传说",
            "engine": meta["engine"],
            "source": "传说曲分类",
            "_kind": normalize_video_id(value)[0],
            "_value": value,
        }

    pools = {
        "殿堂": list(hall_assist.values()),
        "传说": list(legend_assist.values()),
        "神话": list(myth_assist.values()),
    }
    print(
        f"   候选池：殿堂助攻 {len(pools['殿堂'])}，"
        f"传说助攻 {len(pools['传说'])}，神话助攻 {len(pools['神话'])}"
    )
    if dry_run:
        for level, pool in pools.items():
            sample = [(item["title"], item["_value"]) for item in pool[:5]]
            print(f"   [dry-run] {level}: {sample}")
        return {}

    print("3/4 请求 B 站数据收集器刷新播放量…")
    level_entries: dict[str, list[dict]] = {}
    level_views: dict[str, dict[str, dict]] = {}
    for level, pool in pools.items():
        views = scan_candidates(pool, level, workers=workers)
        level_views[level] = views
        threshold = LEVELS[level]
        lower = threshold * (100 - margin_percent) // 100
        hit: list[dict] = []
        for item in pool:
            data = views.get(item["_value"])
            if not data:
                continue
            view = data["view"]
            if not (lower <= view < threshold):
                continue
            hit.append(
                {
                    "id": item["id"],
                    "title": item["title"] or wp.strip_wikitext(data.get("title", "")),
                    "view": view,
                    "url": video_url(item["id"]),
                    "engine": item.get("engine", ""),
                    "current_level": item["current_level"],
                }
            )
        hit.sort(key=lambda entry: entry["view"], reverse=True)
        level_entries[level] = hit[:top]
        print(
            f"   {level}助攻：命中 {len(hit)} 首，保留前 {len(level_entries[level])} 首"
        )

    print("4/4 写入数据文件…")
    # 候选池：保留所有取到播放量的候选，供插件后台刷新/重新筛选
    candidate_lists: dict[str, list[dict]] = {}
    for level, pool in pools.items():
        views = level_views[level]
        candidates: list[dict] = []
        for item in pool:
            data = views.get(item["_value"])
            if not data:
                continue
            title = item["title"] or wp.strip_wikitext(data.get("title", ""))
            if not title:
                continue
            candidates.append(
                {
                    "id": item["id"],
                    "title": title,
                    "view": data["view"],
                    "engine": item.get("engine", ""),
                    "source": str(item.get("source", "")),
                }
            )
        candidates.sort(key=lambda entry: entry["view"], reverse=True)
        candidate_lists[level] = candidates

    payload = {
        "generated_at": datetime.now(timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
        "source": "vcpedia.cn + moegirlpedia.annangela.cn/bilibiliCollector",
        "collector": COLLECTOR_URL,
        "margin_percent": margin_percent,
        "weekly_issues": issues,
        "levels": {
            level: {
                "threshold": LEVELS[level],
                "lower": LEVELS[level] * (100 - margin_percent) // 100,
                "entries": level_entries[level],
                "candidates": candidate_lists[level],
            }
            for level in LEVELS
        },
    }
    target = Path(output_path) if output_path else OUTPUT_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target.with_suffix(".json.tmp")
    temp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    temp_path.replace(target)
    print(f"完成 -> {target}")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 VCPedia 助攻榜 / P主 数据")
    parser.add_argument(
        "--margin", type=int, default=20, help="距门槛的窗口百分比，默认 20"
    )
    parser.add_argument("--top", type=int, default=60, help="每级保留条数，默认 60")
    parser.add_argument(
        "--issues", type=int, default=16, help="扫描最近多少期周刊，默认 16"
    )
    parser.add_argument(
        "--workers", type=int, default=3, help="收集器并发批次数，默认 3"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="只统计候选，不请求收集器"
    )
    parser.add_argument(
        "--producers-only",
        action="store_true",
        help="只重建 P主 数据（读取荣誉曲分类后写入 producers.json，不扫播放量）",
    )
    args = parser.parse_args()
    if args.producers_only:
        print("1/2 读取荣誉曲分类（用于统计 P主 荣誉）…")
        honor = load_honor_sets()
        print("2/2 构建 P主 数据…")
        build_producers(honor)
        return 0
    build(args.margin, args.top, args.issues, args.dry_run, args.workers)
    return 0


if __name__ == "__main__":
    sys.exit(main())
