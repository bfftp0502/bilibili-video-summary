#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B站 API 工具：视频定位 / 标题搜索打分 / 字幕获取。

子命令：
  locate --bvid BVxxx                通过 BV 号精确取视频信息
  search "关键词" [--top 5]          搜索视频，默认前 5 条
  pick --keyword 关键词 --expect-duration 秒 [--author 名字]   对 search 结果打分选最优
  prepare --bvid BVxxx [--pid N]  一步素材包（视频信息+分P列表+字幕）

输出均为 JSON（UTF-8）。搜索/播放接口可能触发风控，可用 --cookies 指定
Netscape 格式 cookies.txt；被风控时由上层改用 Chrome 兜底。
"""
import argparse
import datetime
import hashlib
import json
import logging
import math
import os
import re
import sys
import time
import urllib.parse

import requests
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

_log = logging.getLogger("bili_api")
if not logging.getLogger().handlers:
    logging.basicConfig(level=os.environ.get("BILI_LOG_LEVEL", "WARNING"),
                        format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
API = "https://api.bilibili.com"
BV_RE = re.compile(r"BV[0-9A-Za-z]{10}")

# WBI mixin key 混淆表
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]
_FILTER = re.compile(r"[!'()*]")

session = requests.Session()
session.headers.update({"User-Agent": UA, "Referer": "https://www.bilibili.com/"})


def _get_json(url, params=None, tries=3, timeout=15):
    """带重试的 GET，先确保有 buvid3 指纹 cookie。"""
    for i in range(tries):
        try:
            r = session.get(url, params=params, timeout=timeout)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("application/json"):
                return r.json()
        except Exception as e:
            _log.debug("GET 失败(第%d/%d次): %s | %s", i + 1, tries, url, e)
        time.sleep(1.0 * (i + 1))
    raise RuntimeError(f"GET 失败(重试{tries}次): {url}")


def warmup():
    """获取 buvid3 指纹 cookie，降低被风控概率。"""
    if not any(c.name == "buvid3" for c in session.cookies):
        try:
            session.get(f"{API}/x/frontend/finger/spi", timeout=8)
        except Exception as e:
            _log.debug("warmup(buvid3) 失败: %s", e)


def resolve_skill_path(path):
    """相对路径按 skill 根目录解析；绝对路径原样返回。"""
    if not path:
        return None
    if os.path.isabs(path):
        return path
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # skill 根
    return os.path.normpath(os.path.join(root, path))


def default_cookies_path():
    """默认 cookies 文件：<skill>/data/cookies.txt（随 skill 目录删除而删除）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "data", "cookies.txt")


def load_cookies(path):
    if not path:
        return 0
    path = resolve_skill_path(path)
    if not os.path.isfile(path):
        return 0
    import http.cookiejar
    cj = http.cookiejar.MozillaCookieJar(path)
    cj.load(ignore_discard=True, ignore_expires=True)
    session.cookies.update({c.name: c.value for c in cj})
    return len(list(cj))


def load_browser_cookies(spec="chrome", save_path=None):
    """从 Chrome profile 静默提取 cookies（不开浏览器）。spec: chrome 或 chrome::<用户数据目录>。
    save_path: 可选，把提取到的 cookies 另存为 Netscape cookies.txt（供后续静默使用）。"""
    from yt_dlp.cookies import extract_cookies_from_browser
    browser = "chrome"
    profile = None
    if "::" in spec:
        browser, profile = spec.split("::", 1)
    jar, _ = extract_cookies_from_browser(browser, profile=profile)
    session.cookies.update({c.name: c.value for c in jar})
    if save_path:
        save_path = resolve_skill_path(save_path) or save_path
        os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
        with open(save_path, "w", encoding="utf-8", newline="") as f:
            f.write("# Netscape HTTP Cookie File\n")
            for c in jar:
                if c.value is None:
                    continue
                domain = c.domain or ""
                flag = "TRUE" if domain.startswith(".") else "FALSE"
                f.write("\t".join([
                    domain, flag, c.path or "/", "TRUE" if c.secure else "FALSE",
                    str(int(c.expires)) if c.expires else "0", c.name, c.value]) + "\n")
    return len(list(jar))


# ---------------- WBI 签名 ----------------
def get_wbi_keys():
    warmup()
    last_err = None
    for url in (f"{API}/x/web-interface/nav", f"{API}/x/web-interface/wbi/index"):
        try:
            d = _get_json(url, tries=2)
            data = d.get("data") or {}
            wbi = data.get("wbi_img")
            if wbi and wbi.get("img_url"):
                img_key = wbi["img_url"].rsplit("/", 1)[-1].split(".")[0]
                sub_key = wbi["sub_url"].rsplit("/", 1)[-1].split(".")[0]
                return img_key, sub_key
        except Exception as e:
            _log.debug("wbi key 获取失败 %s: %s", url, e)
            last_err = e
    raise RuntimeError(f"获取 wbi key 失败: {last_err}")


def get_mixin_key(img_key, sub_key):
    raw = img_key + sub_key
    return "".join(raw[i] for i in MIXIN_KEY_ENC_TAB)[:32]


def sign_wbi(params):
    img_key, sub_key = get_wbi_keys()
    mixin = get_mixin_key(img_key, sub_key)
    params = {k: _FILTER.sub("", str(v)) for k, v in params.items() if k not in ("w_rid", "wts")}
    params["wts"] = int(time.time())
    query = urllib.parse.urlencode(sorted(params.items()))
    params["w_rid"] = hashlib.md5((query + mixin).encode()).hexdigest()
    return params


# ---------------- 视频定位 ----------------
def get_video_info(bvid):
    d = _get_json(f"{API}/x/web-interface/view", params={"bvid": bvid})
    if d["code"] != 0:
        raise RuntimeError(f"view API 失败 code={d['code']} msg={d.get('message')}")
    v = d["data"]
    pages = v.get("pages") or []
    first = pages[0] if pages else {}
    staff = [{"name": s.get("name"), "title": s.get("title")}
             for s in (v.get("staff") or [])]
    return {
        "bvid": v["bvid"],
        "aid": v["aid"],
        "cid": first.get("cid") or v.get("cid"),
        "title": v["title"],
        "duration": v["duration"],
        "owner": v["owner"]["name"],
        "staff": staff,
        "desc": (v.get("desc") or "")[:300],
        "pubdate": v.get("pubdate"),
        "play": (v.get("stat") or {}).get("view"),
        "page_count": v.get("videos"),
        "cover": v.get("pic"),
    }


def search_videos(keyword, top=5):
    warmup()
    d = _get_json(f"{API}/x/web-interface/search/type",
                  params={"search_type": "video", "keyword": keyword, "page": 1})
    if d["code"] != 0:
        raise RuntimeError(f"搜索 API 失败 code={d['code']} msg={d.get('message')} "
                           f"(可能被风控 -412，请改用 cookies 或 Chrome 兜底)")
    results = (d.get("data") or {}).get("result") or []
    out = []
    for it in results[:top]:
        out.append({
            "bvid": it.get("bvid"),
            "title": re.sub(r"<[^>]+>", "", it.get("title") or ""),
            "duration": it.get("duration"),
            "author": it.get("author"),
            "play": it.get("play"),
        })
    return out


def _parse_duration(d):
    """B站搜索结果的时长（"MM:SS" / "HH:MM:SS" / 秒）转秒数；无法解析返回 None。"""
    if isinstance(d, (int, float)):
        return float(d)
    s = str(d).strip()
    if not s:
        return None
    parts = s.split(":")
    try:
        if len(parts) == 1:
            return float(parts[0])
        secs = 0.0
        for x in parts:
            secs = secs * 60 + float(x)
        return secs
    except (ValueError, TypeError):
        return None


def pick_best(videos, keyword, expect_duration=None, author=None):
    """对搜索结果打分：标题相似度 > 时长接近 > UP主匹配 > 播放量。"""
    if not videos:
        return 0, []
    from difflib import SequenceMatcher

    def norm(s):
        return re.sub(r"[【】\[\]（）()\s_:：\-—_·,，。!！?？\"'\"']", "", s or "").lower()

    kw = norm(keyword)
    scores = []
    for v in videos:
        t = norm(v["title"])
        sim = SequenceMatcher(None, kw, t).ratio()
        if kw and kw in t:
            sim += 0.5
        score = sim * 100.0
        if expect_duration and v.get("duration"):
            dur = _parse_duration(v["duration"])
            if dur is not None:
                score -= min(20.0, abs(dur - float(expect_duration)) / 60.0)
        if author and v.get("author") and author in v["author"]:
            score += 10.0
        play = v.get("play")
        if play is not None:
            try:
                if isinstance(play, (int, float)):
                    _p = float(play)
                else:
                    s = str(play).strip()
                    if s.endswith("万"):
                        _p = float(s[:-1]) * 10000
                    elif s.endswith("亿"):
                        _p = float(s[:-1]) * 100000000
                    elif s:
                        _p = float(s)
                    else:
                        _p = 0.0
            except (ValueError, TypeError):
                _p = 0.0
            if _p > 0:
                score += min(10.0, math.log10(_p + 1) * 2.0)
        scores.append(round(score, 2))
    best = max(range(len(videos)), key=lambda i: scores[i])
    return best, scores


# ---------------- 字幕 ----------------
def get_subtitles_v2(bvid, aid, cid, preferred_language="ai-zh"):
    """播放器实际调用的字幕轨接口（登录态下 AI 字幕基本从这里出）。"""
    params = {"oid": aid, "pid": aid, "context_ext": '{"video_type":1}', "type": 1,
              "cur_production_type": 0, "preferred_language": preferred_language,
              "playlist_switch": 0}
    try:
        d = _get_json(f"{API}/x/v2/subtitle/web/view", params=params, tries=2)
    except Exception as e:
        _log.debug("subtitles-v2 接口失败(bvid=%s): %s", bvid, e)
        return []
    if d.get("code") != 0:
        return []
    return ((d.get("data") or {}).get("subtitle") or {}).get("subtitles") or []



def get_subtitle_tracks(bvid, cid):
    """返回 [{lan, lan_doc, subtitle_url, ai_status}]，无字幕返回 []。"""
    d = None
    try:
        params = sign_wbi({"bvid": bvid, "cid": cid})
        d = _get_json(f"{API}/x/player/wbi/v2", params=params, tries=2)
    except Exception:
        d = None
    if not d or d.get("code") != 0:
        try:
            d = _get_json(f"{API}/x/player/v2", params={"bvid": bvid, "cid": cid}, tries=2)
        except Exception:
            return []
    if d.get("code") != 0:
        return []
    sub = (d.get("data") or {}).get("subtitle") or {}
    return sub.get("subtitles") or []


def fetch_subtitle_body(subtitle_url):
    if subtitle_url.startswith("//"):
        subtitle_url = "https:" + subtitle_url
    r = session.get(subtitle_url, timeout=20)
    d = r.json()
    return d.get("body") or []


def body_to_lines(body):
    """把字幕 body 转为内容行：过滤纯音乐标记（B站 music≈1 或 ♪音乐♪ 占位），按内容去重。"""
    seen = set()
    lines = []
    for it in body:
        t = (it.get("content") or "").strip()
        if not t:
            continue
        plain = t.replace("♪", "").replace("♫", "").strip()
        if not plain or plain.lower() in ("music", "音乐"):
            continue  # 纯音乐占位（♪音乐♪ / 音乐 / music）；不用 music 字段（歌曲字幕整轨 music≈1，含真实歌词）
        if t not in seen:
            seen.add(t)
            lines.append({"from": it.get("from"), "to": it.get("to"), "content": t})
    return lines


# ---------------- playurl 直连下载 ----------------
def get_playurl(bvid, cid, qn=64):
    """获取可直连的 h264 流（匿名低清晰度，足够 OCR）。优先 avc，兜底 durl。"""
    params = sign_wbi({"bvid": bvid, "cid": cid, "qn": qn, "fnval": 16, "fourk": 1})
    d = _get_json(f"{API}/x/player/playurl", params=params)
    if d["code"] != 0:
        raise RuntimeError(f"playurl API 失败 code={d['code']} msg={d.get('message')}")
    data = d.get("data") or {}
    dash = data.get("dash") or {}
    vids = dash.get("video") or []
    avc = [v for v in vids if (v.get("codecs") or "").startswith("avc")]
    pick = (avc or vids)[0] if vids else None
    if pick:
        return {"url": pick.get("baseUrl") or pick.get("base_url"),
                "width": pick.get("width"), "height": pick.get("height"),
                "codecs": pick.get("codecs"), "quality": data.get("quality")}
    durl = data.get("durl") or []
    if durl and durl[0].get("url"):
        return {"url": durl[0]["url"], "width": None, "height": None,
                "codecs": "mp4", "quality": data.get("quality")}
    raise RuntimeError("playurl 未返回可用流")


def download_stream(url, out_path):
    """流式下载（带 B站 Referer）。"""
    headers = {"Referer": "https://www.bilibili.com/", "User-Agent": UA}
    with session.get(url, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(out_path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return os.path.getsize(out_path)


# ---------------- CLI ----------------
def main():
    ap = argparse.ArgumentParser(description="B站 API 工具", allow_abbrev=False)
    ap.add_argument("--cookies", help="Netscape cookies.txt 路径")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("locate", help="BV 号精确取信息")
    p.add_argument("--cookies", help="Netscape cookies.txt 路径")
    p.add_argument("--bvid", required=True)

    p = sub.add_parser("search", help="标题搜索")
    p.add_argument("--cookies", help="Netscape cookies.txt 路径")
    p.add_argument("keyword")
    p.add_argument("--top", type=int, default=5)

    p = sub.add_parser("pick", help="对 search 结果打分")
    p.add_argument("--cookies", help="Netscape cookies.txt 路径")
    p.add_argument("--keyword", required=True)
    p.add_argument("--expect-duration", type=int)
    p.add_argument("--author")
    p.add_argument("--top", type=int, default=5)

    p = sub.add_parser("prepare", help="一步获取总结素材包（视频信息+分P列表+字幕）")
    p.add_argument("--cookies", help="Netscape cookies.txt 路径")
    p.add_argument("--bvid", required=True)
    p.add_argument("--pid", type=int, help="指定第几个分P（默认第一P）")
    p.add_argument("--cookies-from-browser", help="chrome 或 chrome::<用户数据目录>")
    p.add_argument("--save-cookies", help="把提取的登录态另存为 Netscape cookies.txt")
    p.add_argument("--out", help="保存字幕 JSON 路径（含 body 时间戳）")
    p.add_argument("--text", help="保存字幕纯文本路径（[from-to] 前缀）")
    p.add_argument("--segments", action="store_true",
                   help="stdout JSON 额外输出带时间戳的字幕行 segments（不落盘，供一步总结）")

    args = ap.parse_args()
    if args.cookies:
        load_cookies(args.cookies)

    out = {}
    if args.cmd == "locate":
        out = get_video_info(args.bvid)
    elif args.cmd == "search":
        out = {"keyword": args.keyword, "results": search_videos(args.keyword, args.top)}
    elif args.cmd == "pick":
        vids = search_videos(args.keyword, args.top)
        if not vids:
            out = {"best_index": -1, "scores": [], "best": None, "results": [],
                   "close_top": True, "top_gap": None,
                   "note": "搜索结果为空（关键词过冷门或被风控），请换关键词或改用 BV 号"}
        else:
            best, scores = pick_best(vids, args.keyword, args.expect_duration, args.author)
            sorted_scores = sorted(scores, reverse=True)
            gap = (sorted_scores[0] - sorted_scores[1]) if len(sorted_scores) > 1 else 999.0
            out = {"best_index": best, "scores": scores, "best": vids[best], "results": vids,
                   "close_top": bool(gap < 20.0 or sorted_scores[0] < 60.0),
                   "top_gap": round(gap, 2)}
    elif args.cmd == "prepare":
        # 一步素材包：视频信息 + 分P列表 + 字幕全文
        d = _get_json(f"{API}/x/web-interface/view", params={"bvid": args.bvid})
        if d["code"] != 0:
            raise RuntimeError(f"view API 失败 code={d['code']} msg={d.get('message')}")
        v = d["data"]
        pages = [{"page": pg.get("page"), "title": pg.get("part"),
                  "duration": pg.get("duration"), "cid": pg.get("cid")}
                 for pg in (v.get("pages") or [])]
        if not pages:
            pages = [{"page": 1, "title": v.get("title"),
                      "duration": v.get("duration"), "cid": v.get("cid")}]
        pid = args.pid or 1
        sel = next((p for p in pages if p["page"] == pid), pages[0])
        aid = v["aid"]
        cid = sel["cid"]
        out = {
            "bvid": args.bvid, "aid": aid, "cid": cid,
            "title": v["title"], "duration": v["duration"],
            "owner": v["owner"]["name"],
            "staff": [{"name": s.get("name"), "title": s.get("title")} for s in (v.get("staff") or [])],
            "desc": (v.get("desc") or "")[:300],
            "pubdate": v.get("pubdate"),
            "pubdate_str": (datetime.datetime.fromtimestamp(v["pubdate"]).strftime("%Y-%m-%d %H:%M:%S")
                            if v.get("pubdate") else None),
            "play": (v.get("stat") or {}).get("view"),
            "page_count": v.get("videos"), "multi_p": len(pages) > 1,
            "pid": sel["page"], "pid_title": sel["title"], "pid_duration": sel["duration"],
            "pages": pages,
        }
        if args.pid and sel["page"] != args.pid:
            out["pid_invalid"] = f"指定 pid={args.pid} 不存在，已回退到第 {sel['page']} P"
        # 静默登录态（同 subtitles-v2）
        try:
            if args.cookies:
                out["cookies_file_count"] = load_cookies(args.cookies)
            else:
                default_c = default_cookies_path()
                if os.path.isfile(default_c):
                    out["cookies_file_count"] = load_cookies(default_c)
                    out["cookies_file"] = default_c
        except Exception as e:
            out["cookies_file_error"] = f"加载 cookies 失败: {type(e).__name__}: {e}"
        if args.cookies_from_browser:
            try:
                n = load_browser_cookies(args.cookies_from_browser, save_path=args.save_cookies)
                out["cookies_from_browser"] = n
            except Exception as e:
                _log.debug("浏览器 cookies 提取失败: %s", e)
                out["cookies_from_browser_error"] = f"浏览器 cookies 提取失败: {type(e).__name__}: {e}"
        # 字幕（player_api → v2 兜底）
        tracks = get_subtitle_tracks(args.bvid, cid)
        source = "player_api"
        if not tracks:
            try:
                tracks = get_subtitles_v2(args.bvid, aid, cid)
                source = "subtitle_web_view"
            except Exception as e:
                _log.debug("字幕 v2 兜底失败(bvid=%s): %s", args.bvid, e)
                out["v2_error"] = f"字幕 v2 兜底失败: {type(e).__name__}: {e}"
        out["source"] = source
        out["tracks"] = tracks
        chosen = None
        if tracks:
            chosen = next((t for t in tracks if t.get("lan") in ("ai-zh", "zh-CN")), tracks[0])
        out["chosen"] = {k: chosen.get(k) for k in ("lan", "lan_doc", "ai_status")} if chosen else None
        if chosen:
            try:
                body = fetch_subtitle_body(chosen["subtitle_url"])
            except Exception as e:
                _log.warning("字幕下载失败(bvid=%s): %s", args.bvid, e)
                body = None
                out["subtitle_error"] = f"字幕下载失败: {type(e).__name__}: {e}"
            if body:
                lines = body_to_lines(body)
                out["lines"] = len(lines)
                out["text"] = "\n".join(x["content"] for x in lines)
                if args.segments:
                    out["segments"] = lines
                if args.out:
                    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
                    with open(args.out, "w", encoding="utf-8") as f:
                        json.dump(body, f, ensure_ascii=False, indent=1)
                if args.text:
                    os.makedirs(os.path.dirname(os.path.abspath(args.text)), exist_ok=True)
                    with open(args.text, "w", encoding="utf-8") as f:
                        for it in lines:
                            f.write(f"[{it.get('from')}-{it.get('to')}] {it.get('content')}\n")
            else:
                out["lines"] = 0
                out["text"] = None
                out["hint"] = "字幕下载失败" + (": " + out.get("subtitle_error", "")) + "；可走 Chrome 兜底。"
        else:
            out["lines"] = 0
            out["text"] = None
            if out.get("cookies_file_count") or out.get("cookies_from_browser"):
                out["hint"] = "字幕轨为空：cookies 可能已过期（建议重新导出 data/cookies.txt）或该视频无 AI 字幕；可走 Chrome 兜底。"

    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
