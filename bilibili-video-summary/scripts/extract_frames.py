#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ffmpeg 跳帧抽图。

用法:
  extract_frames.py --video PATH --outdir DIR [--interval 秒] [--cap 120]

未指定 interval 时按规则自动：时长 <600s 用 10s，>=600s 用 30s；
若估算帧数超过 cap，自动拉大间隔。输出 JSON {frames, interval, dir}。
"""
import shutil
import argparse
import json
import os
import re
import subprocess
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

def _default_ffmpeg():
    cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
    try:
        cfg = json.load(open(cfg_path, encoding="utf-8-sig"))
        if cfg.get("ffmpeg") and os.path.isfile(cfg["ffmpeg"]):
            return cfg["ffmpeg"]
    except Exception:
        pass
    if not shutil.which("ffmpeg"):
        print("提示: 未找到 config.json 或 PATH 上无 ffmpeg，请先运行 python scripts/setup.py", file=sys.stderr)
    return "ffmpeg"  # 未配置时使用 PATH 上的 ffmpeg


DEFAULT_FFMPEG = _default_ffmpeg()


def probe_duration(path, ffmpeg):
    try:
        p = subprocess.run([ffmpeg, "-i", path], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        print("提示: ffmpeg 调用失败(%s)，请先运行 python scripts/setup.py 检查/安装" % e, file=sys.stderr)
        return None
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not m:
        return None
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--interval", type=int)
    ap.add_argument("--cap", type=int, default=120)
    ap.add_argument("--ffmpeg", default=DEFAULT_FFMPEG)
    args = ap.parse_args()

    dur = probe_duration(args.video, args.ffmpeg)
    if not dur or dur <= 0:
        print(json.dumps({"ok": False, "error": "无法获取视频时长"}))
        return

    interval = args.interval
    if not interval:
        interval = 10 if dur < 600 else 30
    if int(dur // interval) + 1 > args.cap:
        import math
        interval = int(math.ceil(dur / args.cap))

    os.makedirs(args.outdir, exist_ok=True)
    cmd = [args.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
           "-i", args.video, "-vf", f"fps=1/{interval}", "-q:v", "2",
           os.path.join(args.outdir, "frame_%04d.jpg")]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        print(json.dumps({"ok": False, "error": f"ffmpeg 调用失败: {e}（请先运行 python scripts/setup.py 检查/安装）"}, ensure_ascii=False))
        return
    frames = sorted(f for f in os.listdir(args.outdir) if f.lower().endswith((".jpg", ".jpeg", ".png")))
    print(json.dumps({
        "ok": p.returncode == 0,
        "frames": len(frames),
        "interval": interval,
        "dir": args.outdir,
        "duration": round(dur, 1),
        "error": p.stderr[-500:] if p.returncode != 0 else None,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
