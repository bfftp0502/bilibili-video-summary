#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清理指定 BV 的临时产物（下载的视频、帧图、OCR 结果等）。

用法:
  cleanup.py --bvid BVxxx [--work-dir 目录]

只删除 <work_dir>/<bvid> 整个目录；带路径安全校验，绝不删除 work_dir 本身或外部路径。
"""
import argparse
import json
import os
import shutil
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(HERE, "config.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bvid", required=True)
    ap.add_argument("--work-dir")
    args = ap.parse_args()

    work = args.work_dir
    if not work:
        try:
            cfg = json.load(open(DEFAULT_CONFIG, encoding="utf-8"))
            work = cfg.get("work_dir")
        except Exception:
            work = None
    if not work or not os.path.isdir(work):
        print(json.dumps({"ok": False, "error": f"work_dir 不存在: {work}（请先运行 python scripts/setup.py 检查配置）"}))
        sys.exit(1)

    target = os.path.join(work, args.bvid)
    work_real = os.path.realpath(work)
    target_real = os.path.realpath(target)
    if os.path.dirname(target_real) != work_real:
        print(json.dumps({"ok": False, "error": f"非法路径(必须为 work_dir 直接子目录): {target}"}))
        sys.exit(1)

    if os.path.isdir(target_real):
        shutil.rmtree(target_real)
        print(json.dumps({"ok": True, "deleted": target_real}, ensure_ascii=False))
    else:
        print(json.dumps({"ok": True, "deleted": None, "note": "无残留目录"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
