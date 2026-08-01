#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站字幕直取·手机简化版（零第三方依赖，仅标准库；可选 cookies.txt 拿 AI 字幕）。"""
import json
import sys
import urllib.parse
import urllib.request

API = "https://api.bilibili.com"
UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Mobile Safari/537.36")

MIXIN_KEY_ENC_TAB = [46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52]
_buvid3 = None
_wbi_mixin = None


def warmup():
    """获取 buvid3 指纹 cookie（部分字幕轨需它才带 subtitle_url）。"""
    global _buvid3
    if _buvid3 is None:
        try:
            d = http_get(f"{API}/x/frontend/finger/spi")
            _buvid3 = (d.get("data") or {}).get("b_3") or ""
        except Exception:
            _buvid3 = ""
    return _buvid3


def _get_wbi_mixin():
    global _wbi_mixin
    if _wbi_mixin:
        return _wbi_mixin
    d = http_get(f"{API}/x/web-interface/nav")
    wbi = (d.get("data") or {}).get("wbi_img") or {}
    ik = (wbi.get("img_url") or "").rsplit("/", 1)[-1].split(".")[0]
    sk = (wbi.get("sub_url") or "").rsplit("/", 1)[-1].split(".")[0]
    _wbi_mixin = "".join((ik + sk)[i] for i in MIXIN_KEY_ENC_TAB)[:32]
    return _wbi_mixin


def sign_wbi(params):
    import hashlib
    import time as _t
    params = {k: str(v) for k, v in params.items() if k not in ("w_rid", "wts")}
    params["wts"] = int(_t.time())
    params["w_rid"] = hashlib.md5(
        (urllib.parse.urlencode(sorted(params.items())) + _get_wbi_mixin()).encode()).hexdigest()
    return params


def load_cookies(path):
    """解析 Netscape cookies.txt，返回 Cookie 头字符串；文件缺失返回空。"""
    pairs = []
    try:
        for line in open(path, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7 and parts[5] and parts[6]:
                pairs.append(f"{parts[5]}={parts[6]}")
    except OSError:
        pass
    return "; ".join(pairs)


def http_get(url, cookies="", timeout=15):
    headers = {"User-Agent": UA, "Referer": "https://www.bilibili.com/"}
    if cookies:
        headers["Cookie"] = cookies
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def locate(bvid, cookies=""):
    d = http_get(f"{API}/x/web-interface/view?bvid={bvid}", cookies)
    if d.get("code") != 0:
        raise RuntimeError(f"view 失败 code={d['code']} msg={d.get('message')}")
    v = d["data"]
    pages = v.get("pages") or []
    return {
        "title": v["title"], "owner": v["owner"]["name"],
        "duration": v["duration"], "play": (v.get("stat") or {}).get("view"),
        "aid": v["aid"],
        "cid": (pages[0] if pages else {}).get("cid") or v.get("cid"),
        "page_count": v.get("videos"),
        "pages": [{"page": p.get("page"), "title": p.get("part"),
                  "duration": p.get("duration"), "cid": p.get("cid")} for p in pages],
    }


def get_tracks(bvid, aid, cid, cookies=""):
    """字幕轨：player/wbi/v2（签名）→ player/v2 → x/v2/subtitle/web/view 兜底。"""
    tracks = []
    try:
        q = urllib.parse.urlencode(sign_wbi({"bvid": bvid, "cid": cid}))
        d = http_get(f"{API}/x/player/wbi/v2?{q}", cookies)
        tracks = ((d.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
    except Exception:
        tracks = []
    if not tracks:
        try:
            d = http_get(f"{API}/x/player/v2?bvid={bvid}&cid={cid}", cookies)
            tracks = ((d.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
        except Exception:
            tracks = []
    if not tracks:
        try:
            q = urllib.parse.urlencode({
                "oid": aid, "pid": aid, "type": 1,
                "context_ext": '{"video_type":1}', "cur_production_type": 0,
                "preferred_language": "ai-zh", "playlist_switch": 0})
            d = http_get(f"{API}/x/v2/subtitle/web/view?{q}", cookies)
            tracks = ((d.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
        except Exception:
            tracks = []
    return tracks


def subtitle(bvid, cid=None, cookies=""):
    info = locate(bvid, cookies)
    cid = cid or info["cid"]
    tracks = get_tracks(bvid, info["aid"], cid, cookies)
    if not tracks:
        return {"ok": False,
                "reason": "无字幕轨：未提供 cookies 或该视频无 AI/CC 字幕（手机版可放 cookies.txt 后用 --cookies）",
                "info": info}
    tr = next((t for t in tracks if t.get("lan") in ("ai-zh", "zh-CN")), tracks[0])
    url = tr.get("subtitle_url") or ""
    if not url:
        return {"ok": False, "reason": "字幕轨缺少 subtitle_url（可能需登录态/cookies）", "info": info}
    if url.startswith("//"):
        url = "https:" + url
    body = http_get(url, cookies).get("body") or []
    lines, seen = [], set()
    for it in body:
        t = (it.get("content") or "").strip()
        if not t:
            continue
        plain = t.replace("♪", "").replace("♫", "").strip()
        if not plain or plain.lower() in ("music", "音乐"):
            continue
        if t not in seen:
            seen.add(t)
            lines.append({"from": it.get("from"), "to": it.get("to"), "content": t})
    return {
        "ok": True, "info": info, "lines": len(lines),
        "text": "\n".join(x["content"] for x in lines),
        "timed": [f"[{x['from']:.1f}-{x['to']:.1f}] {x['content']}" for x in lines],
    }


def main():
    import argparse
    ap = argparse.ArgumentParser(description="B站字幕直取（手机简化版）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("locate")
    p.add_argument("--cookies", help="Netscape cookies.txt（可选）")
    p.add_argument("--bvid", required=True)
    p = sub.add_parser("subtitle")
    p.add_argument("--cookies", help="Netscape cookies.txt（可选）")
    p.add_argument("--bvid", required=True)
    p.add_argument("--cid", type=int)
    args = ap.parse_args()
    cookies = load_cookies(args.cookies) if args.cookies else ""
    b3 = warmup()
    if b3:
        cookies = (cookies + "; " if cookies else "") + "buvid3=" + b3
    out = locate(args.bvid, cookies) if args.cmd == "locate" else subtitle(args.bvid, args.cid, cookies)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()