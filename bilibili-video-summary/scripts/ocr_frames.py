#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""调用 OCR venv 对帧图静默识别（后台无窗口）。

用法:
  ocr_frames.py --frames DIR --out result.json [--text out.txt] [--ocr-python PATH]

从 config.json 读取 ocr_python；用 CREATE_NO_WINDOW 启动 venv_ocr_worker.py，
识别结果写 result.json，并聚合为纯文本 out.txt（按帧顺序、去除相邻重复行）。
"""
import argparse
import json
import os
import subprocess
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")


def load_config():
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def aggregate(frames, min_len=2, watermark_ratio=0.3, sim=0.58):
    """按帧序合并文本：去相邻重复行、去纯符号行、剔除常驻水印。

    水印（UP主名/bilibili logo）常被 OCR 识别成多个相似变体，
    先按相似度聚类，再按"聚类累计出现帧占比 >= watermark_ratio"整体剔除。
    """
    from collections import Counter
    from difflib import SequenceMatcher
    names = sorted(frames)
    n = max(1, len(names))
    cnt = Counter()
    for name in names:
        for t in frames[name]:
            t = t.strip()
            if len(t) >= min_len:
                cnt[t] += 1

    unique = list(cnt)
    # 连通分量聚类：相似(>=sim)的行两两连边，整体为一组（顺序无关）
    import itertools
    parent = {u: u for u in unique}

    def _find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a, b):
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[ra] = rb

    for a, b in itertools.combinations(unique, 2):
        if SequenceMatcher(None, a, b).ratio() >= sim:
            _union(a, b)
    groups = {}
    for u in unique:
        groups.setdefault(_find(u), set()).add(u)

    drop = set()
    min_count = max(2, int(n * watermark_ratio))  # 小样本防误杀：至少出现2次才算水印
    for g in groups.values():
        if sum(cnt[u] for u in g) >= min_count:
            drop.update(g)
    # 子串扩展：包含/被包含于水印行(>=3字)的碎片一并剔除
    base = [d for d in drop if len(d) >= 3]
    for u in unique:
        for d in base:
            if u in d or d in u:
                drop.add(u)
                break

    lines = []
    last = None
    for name in names:
        for t in frames[name]:
            t = t.strip()
            if len(t) < min_len or t == last or t in drop:
                continue
            lines.append(t)
            last = t
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True, help="帧图目录")
    ap.add_argument("--out", required=True, help="result.json 输出路径")
    ap.add_argument("--text", help="聚合文本输出路径(可选)")
    ap.add_argument("--ocr-python", help="OCR venv python 路径，缺省读 config.json")
    args = ap.parse_args()

    ocr_python = args.ocr_python
    if not ocr_python:
        cfg = load_config()
        ocr_python = cfg.get("ocr_python")
    if not ocr_python or not os.path.isfile(ocr_python):
        print(json.dumps({"ok": False, "error": f"OCR venv python 不存在: {ocr_python}（请先运行 python scripts/setup.py 检查/安装，或修改 config.json 的 ocr_python）"}))
        sys.exit(1)

    worker = os.path.join(HERE, "venv_ocr_worker.py")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.run(
        [ocr_python, worker, "--input", args.frames, "--out", args.out],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=flags, timeout=3600)
    if p.returncode != 0:
        print(json.dumps({"ok": False, "error": p.stderr[-800:]}))
        sys.exit(1)

    with open(args.out, encoding="utf-8") as f:
        result = json.load(f)
    if args.text:
        lines = aggregate(result.get("frames", {}))
        if args.text and os.path.dirname(os.path.abspath(args.text)):
            os.makedirs(os.path.dirname(os.path.abspath(args.text)), exist_ok=True)
        with open(args.text, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    print(json.dumps({
        "ok": True,
        "frames": len(result.get("frames", {})),
        "total_texts": result.get("total_texts", 0),
        "text_file": args.text,
        "ocr_python": ocr_python,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
