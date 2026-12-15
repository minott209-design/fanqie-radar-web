# -*- coding: utf-8 -*-
"""
合并 fanqie-radar 快照为在线版两个数据文件：
  data/today.json     —— 最新一天全部榜单（数组：4 个榜单对象）
  data/yesterday.json —— 昨日快照（无真实昨日时按在读数打 9.2~0.98 折 + 排名 ±5 模拟，
                        供页面计算增量演示；接入 GitHub Actions 后为真实昨日数据）

用法：python merge_snapshots.py [快照目录=./data] [--simulate-yesterday]
"""
import argparse
import json
import random
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_snapshot(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser(description="合并快照为 today.json / yesterday.json")
    ap.add_argument("data_dir", nargs="?", default="data")
    ap.add_argument("--simulate-yesterday", action="store_true",
                    help="无真实昨日快照时，模拟昨日数据（在读数打折+排名抖动）")
    a = ap.parse_args()
    d = Path(a.data_dir)

    files = sorted(d.glob("fanqie_*_ranks_*.json"))
    if not files:
        sys.exit(f"✗ {d} 下没有 fanqie_*_ranks_*.json 快照")

    # 每个（性别, 榜单类型）组合取最新一份
    latest: dict[str, Path] = {}
    for f in files:
        m = re.match(r"fanqie_(female|male)_([a-z_]+?)_ranks_(\d{8})\.json", f.name)
        if not m:
            continue
        key, date = f"{m.group(1)}_{m.group(2)}", m.group(3)
        if key not in latest or date > latest[key].name.split("_ranks_")[1][:8]:
            latest[key] = f

    snapshots = []
    for key, f in sorted(latest.items()):
        snap = load_snapshot(f)
        snap["_date"] = snap.get("date", "")
        snapshots.append(snap)

    today_path = d / "today.json"
    today_path.write_text(json.dumps(snapshots, ensure_ascii=False),
                          encoding="utf-8")
    total = sum(len(c["books"]) for s in snapshots for c in s["categories"])
    print(f"✓ today.json：{len(snapshots)} 个榜单，{total} 本 -> {today_path}")

    # yesterday.json：优先找真实的上一份；否则模拟
    yest_snaps = []
    for key, f in latest.items():
        gender, rank_type = key.split("_", 1)
        prev = None
        for cand in sorted(d.glob(f"fanqie_{gender}_{rank_type}_ranks_*.json")):
            m = re.match(rf"fanqie_{gender}_([a-z_]+?)_ranks_(\d{{8}})\.json", cand.name)
            if not m or m.group(1) != rank_type:
                continue
            if m.group(2) < f.name.split("_ranks_")[1][:8] and (prev is None or m.group(2) > prev[0]):
                prev = (m.group(2), cand)
        if prev:
            yest_snaps.append(load_snapshot(prev[1]))
        elif a.simulate_yesterday:
            snap = load_snapshot(f)
            snap = json.loads(json.dumps(snap))
            snap["date"] = (datetime.strptime(snap["date"], "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
            random.seed(int(snap["date"]))
            for cat in snap["categories"]:
                for b in cat["books"]:
                    b["reads"] = max(1, int(b.get("reads", 0) * random.uniform(0.92, 0.985)))
                    b["rank_pos"] = max(1, int(b.get("rank_pos", 1)) + random.randint(-5, 5))
            yest_snaps.append(snap)

    if not yest_snaps:
        print("⚠ 未找到真实昨日快照，且未指定 --simulate-yesterday；"
              "页面将回退演示数据")
        return

    yest_path = d / "yesterday.json"
    yest_path.write_text(json.dumps(yest_snaps, ensure_ascii=False),
                         encoding="utf-8")
    total_y = sum(len(c["books"]) for s in yest_snaps for c in s["categories"])
    print(f"✓ yesterday.json：{len(yest_snaps)} 个榜单，{total_y} 本 -> {yest_path}")


if __name__ == "__main__":
    main()
