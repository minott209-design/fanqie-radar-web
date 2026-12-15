# -*- coding: utf-8 -*-
"""
番茄小说榜单增强采集器（fanqie-radar 本地化增强层）
================================================
基于 fanqie-radar (https://github.com/WindXRan/fanqie-radar) 的采集方案扩展：
  - 沿用其 HTTP + window.__INITIAL_STATE__ 解析方案（零第三方依赖）
  - 补齐 fanqie-radar 采集器缺失的扩展字段：真实字数 wordNumber、
    当前排名 currentPos、排名波动 rankPosDiff、最近章节更新时间
  - 输出格式与 fanqie-radar 快照契约完全一致，data/ 目录可直接被
    fanqie-radar 看板（fanqie-radar-web）读取，共用一套数据

覆盖范围（番茄网页版公开榜单，仅元数据，不含正文）：
  男频 / 女频 × 新书榜(type=1) / 阅读榜(type=2)，每频道 18 个分类

合规设计（沿用 fanqie-radar 三条红线）：
  - 只采集公开榜单元数据，不下载任何小说正文
  - 固定延迟 + User-Agent 轮换，采集频率克制
  - 数据只存本地，不上传不外传

用法：
  python fanqie_enhanced_scraper.py                     # 采集全部 4 个榜
  python fanqie_enhanced_scraper.py --gender female     # 只采女频
  python fanqie_enhanced_scraper.py --rank read        # 只采阅读榜
  python fanqie_enhanced_scraper.py --limit 10 --sleep 1.5

依赖：仅 Python 标准库（>=3.10）
"""
from __future__ import annotations

import argparse
import json
import random
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ── 番茄字体加密解码表（与 fanqie-radar scraper.py 保持同源） ──────────────
_START_CODE = 58344
_CHAR_SEQUENCE = [
    "D", "在", "主", "特", "家", "军", "然", "表", "场", "4", "要", "只", "v", "和", "\uFFFD", "6", "别", "还", "g", "现", "儿", "岁", "\uFFFD", "\uFFFD", "此", "象", "月", "3", "出", "战", "工", "相", "o", "男", "直", "失", "世", "F", "都", "平", "文", "什", "V", "O", "将", "真", "T", "那", "当", "\uFFFD", "会", "立", "些", "u", "是", "十", "张", "学", "气", "大", "爱", "两", "命", "全", "后", "东", "性", "通", "被", "1", "它", "乐", "接", "而", "感", "车", "山", "公", "了", "常", "以", "何", "可", "话", "先", "p", "i", "叫", "轻", "M", "士", "w", "着", "变", "尔", "快", "l", "个", "说", "少", "色", "里", "安", "花", "远", "7", "难", "师", "放", "t", "报", "认", "面", "道", "S", "\uFFFD", "克", "地", "度", "I", "好", "机", "U", "民", "写", "把", "万", "同", "水", "新", "没", "书", "电", "吃", "像", "斯", "5", "为", "y", "白", "几", "日", "教", "看", "但", "第", "加", "候", "作", "上", "拉", "住", "有", "法", "r", "事", "应", "位", "利", "你", "声", "身", "国", "问", "马", "女", "他", "Y", "比", "父", "x", "A", "H", "N", "s", "X", "边", "美", "对", "所", "金", "活", "回", "意", "到", "z", "从", "j", "知", "又", "内", "因", "点", "Q", "三", "定", "8", "R", "b", "正", "或", "夫", "向", "德", "听", "更", "\uFFFD", "得", "告", "并", "本", "q", "过", "记", "L", "让", "打", "f", "人", "就", "者", "去", "原", "满", "体", "做", "经", "K", "走", "如", "孩", "c", "G", "给", "使", "物", "\uFFFD", "最", "笑", "部", "\uFFFD", "员", "等", "受", "k", "行", "一", "条", "果", "动", "光", "门", "头", "见", "往", "自", "解", "成", "处", "天", "能", "于", "名", "其", "发", "总", "母", "的", "死", "手", "入", "路", "进", "心", "来", "h", "时", "力", "多", "开", "已", "许", "d", "至", "由", "很", "界", "n", "小", "与", "Z", "想", "代", "么", "分", "生", "口", "再", "妈", "望", "次", "西", "风", "种", "带", "J", "\uFFFD", "实", "情", "才", "这", "\uFFFD", "E", "我", "神", "格", "长", "觉", "间", "年", "眼", "无", "不", "亲", "关", "结", "0", "友", "信", "下", "却", "重", "己", "老", "2", "音", "字", "m", "呢", "明", "之", "前", "高", "P", "B", "目", "太", "e", "9", "起", "稜", "她", "也", "W", "用", "方", "子", "英", "每", "理", "便", "四", "数", "期", "中", "C", "外", "样", "a", "海", "们", "任",
]


def decode_text(text: str) -> str:
    """番茄字体加密文本解码（PUA 区字符 -> 真实汉字）。"""
    if not text:
        return ""
    result = []
    for char in text:
        code = ord(char)
        idx = code - _START_CODE
        if 0 <= idx < len(_CHAR_SEQUENCE):
            result.append(_CHAR_SEQUENCE[idx])
        else:
            result.append(char)
    return "".join(result)


def parse_reads(s) -> int:
    """'24.1万' -> 241000；'1.2亿' -> 120000000；纯数字原样；失败返回 0。"""
    if isinstance(s, (int, float)):
        return int(s)
    if not s:
        return 0
    s = str(s).strip()
    m = re.match(r"([\d.]+)\s*(万|亿)?", s)
    if not m:
        return 0
    v = float(m.group(1))
    unit = m.group(2)
    if unit == "万":
        v *= 10_000
    elif unit == "亿":
        v *= 100_000_000
    return int(v)


# ── 榜单配置（实测：type 1=新书榜 2=阅读榜；0=女频 1=男频） ──────────────────
RANK_CONFIGS = [
    {"gender": 0, "type": 1, "name": "女频新书榜", "prefix": "female_new"},
    {"gender": 0, "type": 2, "name": "女频阅读榜", "prefix": "female_read"},
    {"gender": 1, "type": 1, "name": "男频新书榜", "prefix": "male_new"},
    {"gender": 1, "type": 2, "name": "男频阅读榜", "prefix": "male_read"},
]

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
]


def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _fetch(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": random.choice(_USER_AGENTS),
        "Referer": "https://fanqienovel.com/",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _parse_state(html: str) -> dict:
    """括号配对提取 window.__INITIAL_STATE__（非贪婪正则在嵌套 JSON 上会截断）。"""
    i = html.find("window.__INITIAL_STATE__")
    if i < 0:
        return {}
    start = html.find("{", i)
    if start < 0:
        return {}
    depth, end, instr, esc = 0, -1, False, False
    for j in range(start, len(html)):
        c = html[j]
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                instr = False
        else:
            if c == '"':
                instr = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end = j
                    break
    if end < 0:
        return {}
    try:
        return json.loads(html[start:end + 1])
    except Exception:
        return {}


def _normalize_book(b: dict, category: str, rank_pos: int) -> dict:
    """__INITIAL_STATE__ 原始书目 -> 快照书目叶子（含扩展字段）。"""
    def get(*keys):
        for k in keys:
            if k in b and b[k] not in (None, ""):
                return b[k]
        return ""

    title = decode_text(str(get("bookName", "book_name", "title")))
    author = decode_text(str(get("author", "author_name", "authorName")))
    reads_raw = str(get("readCount", "read_count", "reading_count", "reads"))
    reads = parse_reads(decode_text(reads_raw))
    word_number = str(get("wordNumber", "word_number", "wordCount"))
    try:
        word_count = int(float(word_number))
    except (TypeError, ValueError):
        word_count = 0
    bid = str(get("bookId", "book_id", "bookid"))
    url = str(get("url", "page_url"))
    if not url and bid:
        url = f"https://fanqienovel.com/page/{bid}"
    cs = str(get("creationStatus", "creation_status"))
    status = "完结" if cs == "0" else ("连载中" if cs == "1" else "")
    update_ts = get("lastChapterUpdateTime")
    try:
        update_time = datetime.fromtimestamp(int(update_ts)).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        update_time = ""
    publish_time = ""
    lp = get("lastPublishTime")
    if lp:
        try:
            publish_time = datetime.fromtimestamp(int(lp)).strftime("%Y-%m-%d")
        except (TypeError, ValueError, OSError):
            publish_time = ""
    return {
        # ── fanqie-radar 契约字段 ──
        "title": title,
        "author": author,
        "reads": reads,                # 当前在读数（int）
        "reads_raw": decode_text(reads_raw),
        "intro": decode_text(str(get("abstract", "intro", "description"))).replace("\n", " "),
        "cover": str(get("thumbUri", "thumb_uri", "cover_url", "cover")),
        "url": url,
        "bookid": bid,
        "status": status,
        "category": category,
        # ── 增强字段（fanqie-radar 原生采集不含） ──
        "word_count": word_count,      # 真实字数（wordNumber）
        "rank_pos": rank_pos,          # 当前排名
        "rank_diff": int(get("rankPosDiff") or 0),   # 排名波动
        "update_time": update_time,    # 最近章节更新时间（Unix ts 转本地时间）
        "publish_time": publish_time,  # 最近发布/上架时间（YYYY-MM-DD）
    }


def _fetch_bookinfo(book_id: str, timeout: int = 15) -> dict:
    """公开端点 /api/book/info：补真实在读数 readCount 与最近发布时间。"""
    url = f"https://fanqienovel.com/api/book/info?bookId={book_id}"
    req = urllib.request.Request(url, headers={
        "User-Agent": random.choice(_USER_AGENTS),
        "Referer": "https://fanqienovel.com/",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if data.get("code") == 0 and isinstance(data.get("data"), dict):
            return data["data"]
    except Exception:
        pass
    return {}


def enrich_reads(books: list[dict], sleep_sec: float = 0.3, log=print) -> None:
    """逐本调用公开 book info 端点，补真实在读数（榜单页内嵌 readCount 为 0）。"""
    filled = 0
    for b in books:
        bid = b.get("bookid")
        if not bid or b.get("reads"):
            continue
        info = _fetch_bookinfo(bid)
        rc = info.get("readCount")
        if rc not in (None, "", "0"):
            b["reads"] = parse_reads(rc)
            b["reads_raw"] = str(rc)
            filled += 1
        lp = info.get("lastPublishTime")
        if lp and not b.get("publish_time"):
            try:
                b["publish_time"] = datetime.fromtimestamp(int(lp)).strftime("%Y-%m-%d")
            except (TypeError, ValueError, OSError):
                pass
        time.sleep(sleep_sec)
    if filled:
        log(f"  ✓ 富化在读数：{filled}/{len(books)} 本拿到真实在读数")


def _scrape_rank(rank_config: dict, out_dir: Path, limit: int, sleep_sec: float,
                 log=print) -> Path | None:
    gender, rank_type = rank_config["gender"], rank_config["type"]
    name, prefix = rank_config["name"], rank_config["prefix"]
    date_str = datetime.now().strftime("%Y%m%d")

    def fetch_rank(cat_id: str) -> list[dict]:
        url = f"https://fanqienovel.com/rank/{gender}_{rank_type}_{cat_id}"
        last_err = None
        for attempt in range(1, 4):
            try:
                html = _fetch(url)
                state = _parse_state(html)
                books = state.get("rank", {}).get("book_list") or []
                if books:
                    return books
                last_err = "book_list 为空"
            except Exception as e:  # noqa: BLE001
                last_err = str(e)
            time.sleep(2)
        log(f"  ✗ {name}[{cat_id}] 采集失败：{last_err}")
        return []

    # 1) 首页：一次请求同时拿分类列表 + 首批书籍
    log(f"[{_ts()}] 开始 {name}")
    entry_cat = "1139" if gender == 0 else "1141"
    url = f"https://fanqienovel.com/rank/{gender}_{rank_type}_{entry_cat}"
    html = ""
    for attempt in range(1, 4):
        try:
            html = _fetch(url)
            break
        except Exception as e:  # noqa: BLE001
            if attempt == 3:
                log(f"  ✗ {name} 首页访问失败：{e}")
                return None
            time.sleep(2)
    state = _parse_state(html)
    home_books = state.get("rank", {}).get("book_list") or []

    cat_map = {}
    ctl = state.get("rank", {}).get("rankCategoryTypeList") or {}
    for c in (ctl.get("female" if gender == 0 else "male") or []):
        cat_map[str(c.get("id"))] = c.get("name") or ""

    # 2) 逐分类采集
    all_categories = []
    # 首页（全部）分类
    cat_name = cat_map.get("1139" if gender == 0 else "1141") or "全部"
    books = [_normalize_book(b, cat_name, i + 1) for i, b in enumerate(home_books[:limit])]
    enrich_reads(books, sleep_sec, log=log)
    all_categories.append({"name": cat_name, "books": books})
    log(f"  {cat_name}: {len(books)} 本")
    for cat_id, cat_name in cat_map.items():
        if cat_id in ("1139", "1141"):
            continue
        time.sleep(sleep_sec)
        raw = fetch_rank(cat_id)
        if not raw:
            continue
        books = [_normalize_book(b, cat_name, i + 1) for i, b in enumerate(raw[:limit])]
        enrich_reads(books, sleep_sec, log=log)
        if books:
            all_categories.append({"name": cat_name, "books": books})
            log(f"  {cat_name}: {len(books)} 本")

    if not all_categories:
        log(f"  ✗ {name} 未采集到任何书籍")
        return None

    # 3) 写快照（fanqie-radar 契约格式）
    snapshot = {
        "date": date_str,
        "rank_type": name,
        "gender": "female" if gender == 0 else "male",
        "categories": all_categories,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"fanqie_{prefix}_ranks_{date_str}.json"
    out_file.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    total = sum(len(c["books"]) for c in all_categories)
    log(f"  ✓ {name} 完成：{len(all_categories)} 分类，{total} 本 -> {out_file.name}")
    return out_file


def run(out_dir: Path, limit: int = 10, sleep_sec: float = 1.0,
        gender_filter: str = "", rank_filter: str = "", log=print) -> bool:
    configs = RANK_CONFIGS
    if gender_filter:
        g = 0 if gender_filter in ("female", "女频", "女") else 1
        configs = [c for c in configs if c["gender"] == g]
    if rank_filter:
        r = 1 if rank_filter in ("new", "新书榜", "新书") else 2
        configs = [c for c in configs if c["type"] == r]
    log(f"开始采集 {len(configs)} 个榜单，每分类延迟 {sleep_sec}s，每分类上限 {limit} 本")
    log(f"输出目录：{out_dir}")
    log("-" * 46)
    ok = True
    for rc in configs:
        if _scrape_rank(rc, out_dir, limit, sleep_sec, log=log) is None:
            ok = False
    log("✓ 全部采集完成" if ok else "⚠ 部分榜单采集失败，请检查日志")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="番茄小说榜单增强采集器（fanqie-radar 增强层）")
    ap.add_argument("--gender", choices=["female", "male", "女频", "男频", "女", "男"], default="")
    ap.add_argument("--rank", choices=["read", "new", "阅读榜", "新书榜"], default="")
    ap.add_argument("--limit", type=int, default=10, help="每个分类抓取上限（默认 10）")
    ap.add_argument("--sleep", type=float, default=1.0, help="分类间延迟秒数（默认 1）")
    ap.add_argument("--data", default="data", help="输出目录（默认 ./data）")
    a = ap.parse_args()
    sys.exit(0 if run(Path(a.data), a.limit, a.sleep, a.gender, a.rank) else 1)


if __name__ == "__main__":
    main()
