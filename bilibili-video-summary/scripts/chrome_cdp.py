#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 Chrome DevTools Protocol 复用已登录的 Chrome（端口 9222，不新开窗口）。

依赖: pip install websocket-client
用法:
  chrome_cdp.py probe                                   # 探测 9222 是否可用
  chrome_cdp.py open --url <bilibili视频页>             # 找/开标签页并等待播放器
  chrome_cdp.py subtitle --url <视频页> --out 字幕.txt [--step 2] [--max-tries 3]
      # 尝试点击CC开启字幕；开启成功后 seek 逐段抽取字幕文本
  chrome_cdp.py screenshots --url <视频页> --outdir DIR [--interval 10] [--cap 120]

输出 JSON。字幕抽取策略：
  1) 点击 CC 按钮，等待 .bpx-player-subtitle-text 出现
  2) seek 逐段播放，读取字幕 DOM 文本（去重）
  3) 若 CC 不可用，尝试从页面 performance 资源里抓取字幕 JSON（兜底）
"""
import argparse
import base64
import json
import logging
import os
import re
import sys
import time
import urllib.parse
import urllib.request

import websocket  # websocket-client
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

_log = logging.getLogger("chrome_cdp")
if not logging.getLogger().handlers:
    logging.basicConfig(level=os.environ.get("BILI_LOG_LEVEL", "WARNING"),
                        format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)

CC_SELECTORS = [
    ".bpx-player-ctrl-cc",
    ".bpx-player-ctrl-subtitle",
    ".bpx-player-ctrl-btn.bpx-player-ctrl-subtitle",
]
SUBTITLE_TEXT_SEL = ".bpx-player-subtitle-text"

JS_VIDEO_DURATION = "(document.querySelector('video')?.duration)||0"
JS_VIDEO_SEEK = ("var v=document.querySelector('video');if(v){v.muted=true;"
                 "v.currentTime={t};v.pause();}")
JS_VIDEO_PLAY = ("var v=document.querySelector('video');if(v){v.muted=true;v.play();}")
JS_FETCH_SUBTITLE = (
    "(async function(){"
    "var getMeta=function(){"
    "  var v=(window.__INITIAL_STATE__&&window.__INITIAL_STATE__.videoData);"
    "  if(v&&v.aid&&v.cid)return {oid:v.aid,cid:v.cid};"
    "  var m=location.href.match(/BV[0-9A-Za-z]{10}/);"
    "  return m?{bvid:m[0]}:null;"
    "};"
    "var deadline=Date.now()+10000;"
    "while(Date.now()<deadline){"
    "  try{"
    "    var meta=getMeta();if(!meta)return [];"
    "    var oid=meta.oid,cid=meta.cid;"
    "    if(!oid||!cid){var r=await fetch('https://api.bilibili.com/x/web-interface/view?bvid='+meta.bvid);"
    "      var j=await r.json();oid=j.data.aid;cid=(j.data.pages&&j.data.pages[0])?j.data.pages[0].cid:j.data.cid;}"
    "    var u='https://api.bilibili.com/x/v2/subtitle/web/view?oid='+oid+'&pid='+oid"
    "      +'&context_ext=%7B%22video_type%22:1%7D&type=1&cur_production_type=0&preferred_language=ai-zh&playlist_switch=0';"
    "    var r1=await fetch(u);var j1=await r1.json();"
    "    var tracks=(j1.data&&j1.data.subtitle&&j1.data.subtitle.subtitles)||[];"
    "    if(tracks.length){"
    "      var tr=tracks.filter(function(t){return t.lan==='ai-zh'||t.lan==='zh-CN';})[0]||tracks[0];"
    "      var su=tr.subtitle_url;if(su.indexOf('//')===0)su='https:'+su;"
    "      var r2=await fetch(su);var j2=await r2.json();"
    "      var body=(j2.body||[]).map(function(x){return {from:x.from,to:x.to,content:x.content};});"
    "      if(body.length)return body;"
    "    }"
    "  }catch(e){}"
    "  await new Promise(function(r){setTimeout(r,400);});"
    "}"
    "return [];"
    "})()"
)


JS_SUBTITLE_TEXT = (
    "var el=document.querySelector('.bpx-player-subtitle-text');"
    "return el?el.innerText.trim():''")


def _filter_body(body):
    """过滤纯音乐标记并按内容去重（与 bili_api.body_to_lines 一致），供 --text 输出。"""
    seen = set()
    lines = []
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
    return lines


class CDP:
    def __init__(self, ws_url):
        self.ws = websocket.create_connection(ws_url, timeout=30)
        self.ws.settimeout(60)
        self._id = 0

    def send(self, method, params=None, timeout=60):
        self._id += 1
        mid = self._id
        self.ws.settimeout(timeout)
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method} 失败: {msg['error']}")
                return msg.get("result", {})
            # 忽略事件

    def evaluate(self, expr, timeout=15):
        res = self.send("Runtime.evaluate",
                        {"expression": expr, "returnByValue": True,
                         "awaitPromise": True, "userGesture": True}, timeout=timeout)
        r = res.get("result", {})
        if r.get("type") == "undefined":
            return None
        if r.get("subtype") == "error":
            raise RuntimeError(f"JS 错误: {r}")
        return r.get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def http_json(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def probe(port):
    try:
        d = http_json(f"http://127.0.0.1:{port}/json/version")
        return {"ok": True, "browser": d.get("Browser")}
    except Exception as e:
        _log.debug("9222 probe 失败: %s", e)
        return {"ok": False, "error": str(e)}


def open_page(port, url):
    """找已有 bilibili 视频标签页，否则新建；等待播放器就绪并静音。"""
    tabs = http_json(f"http://127.0.0.1:{port}/json/list")
    tab = next((t for t in tabs if t.get("type") == "page"
                and re.search(r"bilibili\.com/video/", t.get("url", ""))), None)
    if tab is None:
        new_url = (f"http://127.0.0.1:{port}/json/new?"
                   + urllib.parse.urlencode({"url": url}))
        tab = http_json(new_url, method="PUT")
    cdp = CDP(tab["webSocketDebuggerUrl"])
    cdp.send("Page.enable")
    cdp.send("Runtime.enable")
    cur = cdp.evaluate("location.href") or ""
    if cur.split("?")[0] != url.split("?")[0]:
        cdp.send("Page.navigate", {"url": url})
    dur = 0
    t0 = time.time()
    while time.time() - t0 < 40:
        try:
            dur = float(cdp.evaluate(JS_VIDEO_DURATION) or 0)
        except Exception:
            dur = 0
        if dur > 0:
            break
        time.sleep(1)
    if dur <= 0:
        raise RuntimeError("播放器未就绪(40s 超时)")
    cdp.evaluate(JS_VIDEO_PLAY)
    time.sleep(1.5)
    cdp.evaluate("var v=document.querySelector('video');if(v){v.pause();}")
    return cdp, dur, tab


def click_cc(cdp, max_tries=3):
    """点击 CC 按钮，返回是否出现字幕 DOM。"""
    for attempt in range(max_tries):
        try:
            cdp.evaluate(
                "[" + ",".join(f"'{s}'" for s in CC_SELECTORS) + "]"
                ".forEach(function(s){var el=document.querySelector(s);"
                "if(el){el.click();}})")
        except Exception:
            pass
        time.sleep(2.5)
        try:
            txt = cdp.evaluate(JS_SUBTITLE_TEXT) or ""
        except Exception:
            txt = ""
        if txt:
            return True
    return False


def extract_subtitles_by_seek(cdp, duration, out_path, step=2.0):
    """seek 逐段读取字幕 DOM。返回 (lines, ok)。"""
    lines = []
    seen = set()
    last = ""
    t = 0.5
    while t < duration:
        try:
            cdp.evaluate(JS_VIDEO_SEEK.format(t=round(t, 2)))
        except Exception:
            break
        time.sleep(0.7)
        try:
            txt = (cdp.evaluate(JS_SUBTITLE_TEXT) or "").strip()
        except Exception:
            txt = ""
        if txt and txt != last:
            if txt not in seen:
                seen.add(txt)
                lines.append({"time": round(t, 1), "content": txt})
            last = txt
        t += step
    if out_path:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(x["content"] for x in lines))
    return lines, len(lines) > 0


def capture_subtitle_json(cdp):
    """从页面 performance 资源抓字幕 JSON 兜底。"""
    expr = (
        "(async function(){var urls=performance.getEntriesByType('resource')"
        ".map(function(e){return e.name;})"
        ".filter(function(n){return /aisubtitle|subtitle/i.test(n);});"
        "var out=[];for(var i=0;i<urls.length;i++){try{"
        "var r=await fetch(urls[i]);var j=await r.json();"
        "if(j&&j.body){out=out.concat(j.body);}}catch(e){}}"
        "return JSON.stringify(out);})()")
    try:
        raw = cdp.evaluate(expr, timeout=30)
        body = json.loads(raw or "[]")
        lines = [x["content"].strip() for x in body if x.get("content", "").strip()]
        return lines
    except Exception:
        return []


def screenshots(cdp, duration, outdir, interval, cap):
    os.makedirs(outdir, exist_ok=True)
    if int(duration // interval) + 1 > cap:
        interval = int(duration / cap) + 1
    saved = []
    t = 0.5
    idx = 0
    while t < duration and idx < cap:
        try:
            cdp.evaluate(JS_VIDEO_SEEK.format(t=round(t, 2)))
        except Exception:
            break
        time.sleep(0.9)
        try:
            res = cdp.send("Page.captureScreenshot",
                           {"format": "jpeg", "quality": 70, "fromSurface": True})
            data = base64.b64decode(res["data"])
            path = os.path.join(outdir, f"frame_{idx:04d}.jpg")
            with open(path, "wb") as f:
                f.write(data)
            saved.append(path)
            idx += 1
        except Exception:
            pass
        t += interval
    return saved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9222)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe")

    p = sub.add_parser("open")
    p.add_argument("--url", required=True)

    p = sub.add_parser("subtitle")
    p.add_argument("--url", required=True)
    p.add_argument("--out", default="subtitles.txt")
    p.add_argument("--step", type=float, default=2.0)
    p.add_argument("--max-tries", type=int, default=3)

    p = sub.add_parser("subtitle-json")
    p.add_argument("--url", required=True)
    p.add_argument("--out", default="subtitle_full.json")
    p.add_argument("--text", help="可选：同时输出纯文本行")
    p.add_argument("--max-tries", type=int, default=3)

    p = sub.add_parser("screenshots")
    p.add_argument("--url", required=True)
    p.add_argument("--outdir", required=True)
    p.add_argument("--interval", type=int, default=10)
    p.add_argument("--cap", type=int, default=120)

    args = ap.parse_args()

    if args.cmd == "probe":
        print(json.dumps(probe(args.port), ensure_ascii=False))
        return

    st = probe(args.port)
    if st["ok"] is False:
        print(json.dumps({"ok": False, "error": f"9222 端口不可用: {st['error']}"}))
        return

    cdp, duration, tab = open_page(args.port, args.url)
    result = {"ok": False, "duration": round(duration, 1), "tab_url": tab.get("url")}
    try:
        if args.cmd == "open":
            result = {"ok": True, "duration": round(duration, 1), "tab_url": tab.get("url")}
        elif args.cmd == "subtitle":
            cc_ok = click_cc(cdp, args.max_tries)
            lines = []
            if cc_ok:
                lines, ok = extract_subtitles_by_seek(cdp, duration, args.out, args.step)
                result["mode"] = "cc_dom_seek"
                result["ok"] = ok
            if not lines:
                lines = capture_subtitle_json(cdp)
                result["mode"] = "performance_json"
                result["ok"] = len(lines) > 0
                if lines:
                    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
                    with open(args.out, "w", encoding="utf-8") as f:
                        f.write("\n".join(lines))
            result["lines"] = len(lines)
            result["out"] = args.out
            result["cc_available"] = cc_ok
        elif args.cmd == "subtitle-json":
            ok = False
            lines = []
            for attempt in range(args.max_tries):
                # 确保字幕开启（点击字幕按钮 -> 中文项），触发播放器拉取字幕 JSON
                try:
                    cdp.evaluate(
                        "var b=document.querySelector('.bpx-player-ctrl-subtitle');"
                        "if(b){b.click();}")
                    time.sleep(0.8)
                except Exception as e:
                    _log.debug("点击字幕按钮失败(第%d次): %s", attempt + 1, e)
                try:
                    body = cdp.evaluate(JS_FETCH_SUBTITLE, timeout=30)
                    if body:
                        ok = True
                        break
                except Exception as e:
                    _log.debug("JS 抓字幕失败(第%d次): %s", attempt + 1, e)
                time.sleep(1.0)
            if ok:
                os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
                with open(args.out, "w", encoding="utf-8") as f:
                    json.dump(body, f, ensure_ascii=False, indent=1)
                flines = _filter_body(body)
                if args.text:
                    os.makedirs(os.path.dirname(os.path.abspath(args.text)), exist_ok=True)
                    with open(args.text, "w", encoding="utf-8") as f:
                        for it in flines:
                            f.write(f"[{it.get('from')}-{it.get('to')}] {it.get('content')}\n")
                result = {"ok": True, "lines": len(flines), "out": args.out, "mode": "fetch_json"}
            else:
                result = {"ok": False, "error": "字幕 JSON 抓取失败(未找到字幕轨/未开启成功)", "mode": "fetch_json"}
        elif args.cmd == "screenshots":
            saved = screenshots(cdp, duration, args.outdir, args.interval, args.cap)
            result = {"ok": len(saved) > 0, "frames": len(saved),
                      "dir": args.outdir, "duration": round(duration, 1)}
    finally:
        cdp.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
