# -*- coding: utf-8 -*-
"""
corpus/verify_corpus.py — C1 语料库独立验收脚本。

核查 PROMPT_ROADMAP §C1 全部验收标准：
  1. 条目数 >= 60
  2. 许可字段 100% 非空
  3. 无重复 (DOI, 图号)
  4. 本地文件全部存在且像素宽 >= 800 px
  5. 分类覆盖 >= 4 类
  6. DOI 100% 可经 Crossref API 解析（支持 --offline 跳过在线抽查，默认在线全量核查）

用法：
  python corpus/verify_corpus.py
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from optics_kb.core.utils import configure_utf8_stdio  # noqa: E402

configure_utf8_stdio()
CSV_PATH = os.path.join(HERE, "corpus.csv")
UA = "AntigravityOpticsCorpusVerify/1.0 (mailto:research@example.org)"


def check_dois_crossref_batch(dois: list[str], batch_size: int = 10) -> set[str]:
    """用 Crossref 官方 Polite Pool 批量 filter=doi:... 接口校验全部 DOI。"""
    import time
    ok_set: set[str] = set()
    for i in range(0, len(dois), batch_size):
        chunk = dois[i:i + batch_size]
        flt = ",".join(f"doi:{d}" for d in chunk)
        params = urllib.parse.urlencode({
            "filter": flt,
            "rows": str(len(chunk) + 5),
            "select": "DOI",
            "mailto": "optics@example.edu",
        })
        u = f"https://api.crossref.org/works?{params}"
        for attempt in range(3):
            try:
                req = urllib.request.Request(u, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=15) as r:
                    d = json.loads(r.read().decode("utf-8", "ignore"))
                for it in d.get("message", {}).get("items", []):
                    if it.get("DOI"):
                        ok_set.add(it["DOI"].lower())
                break
            except Exception:
                time.sleep(0.5 * (attempt + 1))
        time.sleep(0.15)
    # 极少数批查遗漏时单条兜底
    missing = [d for d in dois if d.lower() not in ok_set]
    for d in missing:
        u = f"https://api.crossref.org/works/{urllib.parse.quote(d, safe='')}?mailto=optics@example.edu"
        for attempt in range(2):
            try:
                req = urllib.request.Request(u, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=12) as r:
                    js = json.loads(r.read().decode("utf-8", "ignore"))
                if (js.get("message", {}).get("DOI") or "").lower() == d.lower():
                    ok_set.add(d.lower())
                break
            except Exception:
                time.sleep(0.5)
    return ok_set


def main() -> int:
    ap = argparse.ArgumentParser(description="C1 语料库验收")
    ap.add_argument("--offline", action="store_true", help="跳过在线 Crossref 复检")
    args = ap.parse_args()

    fails = []

    def chk(cond: bool, msg: str):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    chk(len(rows) >= 60, f"语料总数 = {len(rows)} >= 60")

    # 许可非空
    empty_lic = [r["doi"] for r in rows if not (r.get("license") or "").strip()]
    chk(not empty_lic, f"许可字段非空 100%（空 {len(empty_lic)} 条）")

    # 无重复 (DOI, 图号)
    keys = [(r["doi"].strip().lower(), r["fig_num"].strip().lower()) for r in rows]
    chk(len(keys) == len(set(keys)), f"无重复 (DOI, 图号)（唯一 {len(set(keys))}/{len(keys)}）")

    # 分类 >= 4
    cats = {}
    for r in rows:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    chk(len(cats) >= 4, f"分类覆盖 {len(cats)} 类 >= 4：{cats}")

    # 本地文件存在且宽 >= 800 px
    min_w = 10**9
    bad_imgs = []
    for r in rows:
        p = os.path.join(HERE, r["local_file"])
        if not os.path.isfile(p):
            bad_imgs.append((r["local_file"], "missing"))
            continue
        try:
            with Image.open(p) as im:
                w, _ = im.size
            min_w = min(min_w, w)
            if w < 800:
                bad_imgs.append((r["local_file"], f"w={w}"))
        except Exception as exc:
            bad_imgs.append((r["local_file"], str(exc)))
    chk(not bad_imgs, f"全部原图存在且宽度 >= 800 px（实测最小宽 {min_w} px，异常 {len(bad_imgs)}）")

    # 在线 Crossref 100% 校验
    if not args.offline:
        dois = sorted({r["doi"].strip() for r in rows})
        ok_set = check_dois_crossref_batch(dois)
        bad_dois = [d for d in dois if d.lower() not in ok_set]
        chk(not bad_dois, f"Crossref DOI 在线可解析 {len(dois) - len(bad_dois)}/{len(dois)}（失败 {bad_dois}）")

    print()
    if fails:
        print(f"FAILED {len(fails)} check(s)")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
