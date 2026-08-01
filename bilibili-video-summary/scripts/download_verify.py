#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""yt-dlp 下载视频并校验时长（下载长度不对判定为失败）。

用法:
  download_verify.py --bvid BVxxx --outdir DIR [--expected-duration 1234] \
      [--cookies-from chrome|none|file.txt] [--ffmpeg PATH]

策略：默认不带 cookie 下载（清晰度较低但足够 OCR）；
失败后自动尝试 --cookies-from chrome（登录态，更高清晰度）。
输出 JSON: {ok, path, duration, size, error, tried_cookies}
"""
import shutil
import argparse
import json
import os
import re
import subprocess
import sys
import time
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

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


def download(bvid, outdir, cookies_from, ffmpeg):
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()  # 任务开始时间，兜底找文件时只认本次新产生的
    url = f"https://www.bilibili.com/video/{bvid}"
    opts = {
        "outtmpl": os.path.join(outdir, "%(title).60s.%(ext)s"),
        "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "noprogress": True,
    }
    if cookies_from == "chrome":
        opts["cookiesfrombrowser"] = ("chrome",)
    elif cookies_from.startswith("chrome::"):
        opts["cookiesfrombrowser"] = cookies_from
    elif cookies_from and os.path.isfile(cookies_from):
        opts["cookiefile"] = cookies_from

    import yt_dlp
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = ydl.prepare_filename(info)
        if not os.path.isfile(path):
            # 可能被合并成 mp4 等，找目录里最新文件兜底；只接受本次任务新产生的（mtime>=t0），避免误用上次残留
            cands = sorted(
                (os.path.join(outdir, f) for f in os.listdir(outdir)),
                key=os.path.getmtime, reverse=True)
            cands = [c for c in cands if os.path.getmtime(c) >= t0]
            path = cands[0] if cands else None
        if not path:
            return {"ok": False, "error": "下载后找不到文件"}
        dur = probe_duration(path, ffmpeg) if ffmpeg else None
        return {
            "ok": True,
            "path": path,
            "duration": dur,
            "size": os.path.getsize(path),
            "title": info.get("title"),
        }


def download_playurl(bvid, cid, outdir, ffmpeg):
    """playurl API 直连下载（匿名 480p，OCR 足够）。"""
    import bili_api
    info = bili_api.get_playurl(bvid, cid, qn=64)
    out_path = os.path.join(outdir, f"{bvid}_playurl.mp4")
    size = bili_api.download_stream(info["url"], out_path)
    dur = probe_duration(out_path, ffmpeg) if ffmpeg else None
    return {"ok": True, "path": out_path, "duration": dur, "size": size,
            "title": f"{bvid} (playurl {info.get('height')}p {info.get('codecs')})",
            "method": "playurl"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bvid", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--expected-duration", type=int, help="接口给出的视频时长(秒)")
    ap.add_argument("--cookies-from", default="none", help="chrome / chrome::<用户数据目录> / none / cookies.txt")
    ap.add_argument("--ffmpeg", default=DEFAULT_FFMPEG)
    args = ap.parse_args()

    result = {"ok": False, "path": None, "duration": None, "size": None,
              "error": None, "tried_cookies": args.cookies_from}
    try:
        result = download(args.bvid, args.outdir, args.cookies_from, args.ffmpeg)
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"

    # 无 cookie 失败且未试过 cookie -> 再试 chrome 登录态
    if (not result.get("ok") and args.cookies_from != "chrome"
            and not (args.cookies_from and os.path.isfile(args.cookies_from))):
        result["tried_cookies"] = "chrome"
        try:
            result = download(args.bvid, args.outdir, "chrome", args.ffmpeg)
        except Exception as e:
            result["error"] = f"{type(e).__name__}: {e}"

    # yt-dlp 全部失败 -> playurl API 直连（匿名 480p）
    if not result.get("ok"):
        try:
            import bili_api
            vinfo = bili_api.get_video_info(args.bvid)
            result = download_playurl(args.bvid, vinfo["cid"], args.outdir, args.ffmpeg)
        except Exception as e:
            result["error"] = f"playurl: {type(e).__name__}: {e}"

    # 时长校验
    if result.get("ok") and args.expected_duration:
        d = result["duration"]
        if d is None:
            result["ok"] = False
            result["error"] = "无法解析下载文件时长(下载长度不对)"
        else:
            tol = max(15.0, args.expected_duration * 0.02)
            if abs(d - args.expected_duration) > tol:
                result["ok"] = False
                result["error"] = (f"下载时长不符: 期望 {args.expected_duration}s, "
                                   f"实际 {d:.0f}s (下载长度不对)")

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
