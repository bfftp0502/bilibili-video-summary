#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup.py — bilibili-video-summary 环境检查与自动配置

用法:
  python scripts/setup.py                            # 检查环境 + 自动生成/补齐 config.json（不安装）
  python scripts/setup.py --install-missing          # 检查 + 逐项询问后安装缺失依赖
  python scripts/setup.py --install-missing --yes    # 检查 + 直接安装缺失依赖（不逐项询问）
  python scripts/setup.py --force                    # 重新探测并覆盖 config.json 中的占位值

行为:
  - config.json 不存在时，自动从 config.example.json 复制，并填入自动探测到的本机路径；
  - 已有的有效路径不会被覆盖（除非 --force）；
  - 默认只检查不安装；带 --install-missing 且用户同意（或 --yes）才会 pip install / winget / 建 venv。
"""

import argparse
import datetime
import importlib.util
import json
import os
import shutil
import subprocess
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
CONFIG = os.path.join(HERE, "config.json")
EXAMPLE = os.path.join(HERE, "config.example.json")

# pip 包名 -> import 模块名
PIP_DEPS = {"requests": "requests", "websocket-client": "websocket", "yt-dlp": "yt_dlp"}

# 常见 ffmpeg 安装位置（Windows 兜底探测）
FFMPEG_CANDIDATES = [
    r"C:\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
]


def is_placeholder(v):
    """判断是否为模板占位值（未填写的路径）"""
    if not v:
        return True
    s = str(v).lower()
    return "path\\to" in s or "path/to" in s or "<" in s


def is_valid_path(v):
    return bool(v) and os.path.isfile(v)


def detect_ffmpeg(cfg_value=None):
    if is_valid_path(cfg_value):
        return cfg_value
    p = shutil.which("ffmpeg")
    if p:
        return p
    for c in FFMPEG_CANDIDATES:
        if os.path.isfile(c):
            return c
    return None


def detect_ytdlp(cfg_value=None):
    if is_valid_path(cfg_value):
        return cfg_value
    return shutil.which("yt-dlp")


def detect_ocr(cfg_value=None):
    if is_valid_path(cfg_value):
        return cfg_value
    # 常见位置：skill 同级 rapidocr/venv，或 skill 内 data/ocr-venv
    bases = [SKILL_DIR, os.path.join(SKILL_DIR, "data")]
    if os.name == "nt":
        rels = [
            os.path.join("rapidocr", "venv", "Scripts", "python.exe"),
            os.path.join("ocr-venv", "Scripts", "python.exe"),
        ]
    else:
        rels = [
            os.path.join("rapidocr", "venv", "bin", "python"),
            os.path.join("ocr-venv", "bin", "python"),
        ]
    for b in bases:
        for rel in rels:
            cand = os.path.join(b, rel)
            if os.path.isfile(cand):
                return cand
    return None


def check_pip_deps():
    return [pkg for pkg, mod in PIP_DEPS.items() if importlib.util.find_spec(mod) is None]


def confirm(q):
    if not sys.stdin.isatty():
        print("  （非交互环境，已跳过安装；如需自动安装请加 --yes）")
        return False
    try:
        return input(q + " [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def run_pip_install(pkgs):
    print("  执行: %s -m pip install %s" % (sys.executable, " ".join(pkgs)))
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install"] + pkgs,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0:
            print("  [完成] 依赖安装成功")
            return True
        print("  [失败] " + (r.stderr or "")[-500:])
    except Exception as e:
        print("  [失败] " + str(e))
    return False


def install_ffmpeg():
    w = shutil.which("winget")
    if w:
        print("  使用 winget 安装 FFmpeg（Gyan.FFmpeg）...")
        try:
            r = subprocess.run([w, "install", "--id", "Gyan.FFmpeg", "-e",
                                "--accept-source-agreements", "--accept-package-agreements"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode == 0:
                print("  [完成] ffmpeg 已安装（新开终端后生效）")
                return True
            print("  [失败] " + (r.stderr or "")[-500:])
        except Exception as e:
            print("  [失败] " + str(e))
    print("  未找到 winget，请手动安装 ffmpeg（https://www.gyan.dev/ffmpeg/builds/），")
    print("  或下载后把路径填进 config.json 的 ffmpeg 字段。")
    return False


def create_ocr_venv():
    target = os.environ.get("OCR_VENV") or os.path.join(SKILL_DIR, "data", "ocr-venv")
    venv_py = os.path.join(target, "Scripts", "python.exe") if os.name == "nt" else os.path.join(target, "bin", "python")
    print("  创建虚拟环境: %s" % target)
    try:
        subprocess.run([sys.executable, "-m", "venv", target], check=True,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    except Exception as e:
        print("  [失败] venv 创建失败: %s" % e)
        return None
    print("  安装 rapidocr_onnxruntime（约数百 MB，请耐心等待）...")
    try:
        subprocess.run([venv_py, "-m", "pip", "install", "--upgrade", "pip"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        r = subprocess.run([venv_py, "-m", "pip", "install", "rapidocr_onnxruntime"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        if r.returncode == 0:
            print("  [完成] RapidOCR 环境就绪")
            return venv_py
        print("  [失败] rapidocr_onnxruntime 安装失败: %s" % (r.stderr or "")[-500:])
    except Exception as e:
        print("  [失败] %s" % e)
    return None


def default_work_dir():
    return os.path.join(os.path.dirname(SKILL_DIR), "bili_summary_work")


def check_cookies(cfg):
    """检查 cookies.txt 里的 B站 登录态（SESSDATA / bili_jct 是否有效）。返回 0=有效，1=无效。"""
    rel = cfg.get("cookies_file") or "data/cookies.txt"
    path = rel if os.path.isabs(rel) else os.path.join(SKILL_DIR, rel)
    print("\n[cookies 检查] %s" % path)
    if not os.path.isfile(path):
        print("  - cookies 文件不存在（静默字幕直取不可用，将走匿名/Chrome 兜底）")
        return 1
    now = datetime.datetime.now().timestamp()
    n = 0
    sess = None
    has_jct = False
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        name, value = parts[5], parts[6]
        try:
            expires = int(parts[4])
        except ValueError:
            expires = 0
        n += 1
        if name == "SESSDATA":
            sess = (expires, value[:6] + "..." if value else "")
        elif name == "bili_jct":
            has_jct = True
    print("  - cookie 数量: %d" % n)
    if sess:
        exp = sess[0]
        if exp and exp <= now:
            print("  - SESSDATA 已过期（%s）" % datetime.datetime.fromtimestamp(exp).strftime("%Y-%m-%d %H:%M"))
            print("  建议：用浏览器扩展重新导出已登录 B站 的 cookies.txt")
            return 1
        print("  - SESSDATA: 有效" + ("（%s 过期）" % datetime.datetime.fromtimestamp(exp).strftime("%Y-%m-%d") if exp else "（会话型）"))
        print("  - bili_jct(csrf): %s" % ("存在" if has_jct else "缺失"))
        return 0 if has_jct else 1
    print("  - 未找到 SESSDATA（cookies 无效或格式不对）")
    print("  建议：用 Get cookies.txt LOCALLY 扩展导出已登录 B站 的 cookies")
    return 1


def main():
    ap = argparse.ArgumentParser(description="bilibili-video-summary 环境检查与自动配置")
    ap.add_argument("--install-missing", action="store_true", help="缺失依赖时询问并安装")
    ap.add_argument("--yes", action="store_true", help="配合 --install-missing：跳过逐项确认")
    ap.add_argument("--force", action="store_true", help="重新探测并覆盖 config.json 中的占位值")
    ap.add_argument("--check-cookies", action="store_true", help="检查 data/cookies.txt 登录态是否有效（SESSDATA 过期检测）")
    ap.add_argument("--quick", action="store_true",
                    help="快速检查：config.json 存在且关键路径有效即通过（不重新探测，供每次总结前调用）")
    args = ap.parse_args()

    if args.quick:
        # 快速路径：只验证 config.json 可解析且关键路径有效，不做任何探测/安装。
        # 用于每次总结前的环境门卫；不满足则落回下方完整检查。
        cfg = None
        if os.path.isfile(CONFIG):
            try:
                cfg = json.load(open(CONFIG, encoding="utf-8-sig"))
            except Exception:
                cfg = None
        if cfg and all(is_valid_path(cfg.get(k)) for k in ("ffmpeg", "yt_dlp", "ocr_python")):
            print("OK: config.json 存在且关键路径有效")
            sys.exit(0)
        print("config.json 缺失或关键路径无效，转完整检查")

    print("===== bilibili-video-summary 环境检查 =====")
    print("skill 目录: %s" % SKILL_DIR)

    # 1. Python
    py_ok = sys.version_info >= (3, 9)
    print("\n[Python] %s (>=3.9: %s)" % (sys.executable, "是" if py_ok else "否"))

    # 2. Python 依赖
    missing_deps = check_pip_deps()
    print("\n[依赖] requests / websocket-client / yt-dlp")
    print("  %s" % ("完整" if not missing_deps else "缺失: " + ", ".join(missing_deps)))

    # 3. 配置与工具探测
    cfg = None
    if os.path.isfile(CONFIG):
        try:
            cfg = json.load(open(CONFIG, encoding="utf-8-sig"))
        except Exception as e:
            print("\n[配置] %s 解析失败(%s)，将按模板重建" % (CONFIG, e))
    created = cfg is None
    if cfg is None:
        if not os.path.isfile(EXAMPLE):
            print("\n[错误] 找不到 %s，请确认脚本位于 scripts/ 目录内" % EXAMPLE)
            sys.exit(2)
        cfg = json.load(open(EXAMPLE, encoding="utf-8-sig"))

    ffmpeg = detect_ffmpeg(cfg.get("ffmpeg"))
    ytdlp = detect_ytdlp(cfg.get("yt_dlp"))
    ocr = detect_ocr(cfg.get("ocr_python"))

    print("\n[工具探测]")
    print("  ffmpeg    : %s" % (ffmpeg or "未找到"))
    print("  yt-dlp    : %s" % (ytdlp or "未找到"))
    print("  OCR venv  : %s" % (ocr or "未找到（跳帧 OCR 不可用，字幕直取不受影响）"))

    # 4. 补齐/生成 config.json（已有有效路径不覆盖，除非 --force）
    changed = False

    def fill(key, val):
        nonlocal changed
        if not val:
            return
        cur = cfg.get(key)
        if args.force or is_placeholder(cur) or not is_valid_path(cur):
            if cur != val:
                cfg[key] = val
                changed = True

    fill("ffmpeg", ffmpeg)
    fill("yt_dlp", ytdlp)
    fill("ocr_python", ocr)
    if args.force or is_placeholder(cfg.get("work_dir")):
        cfg["work_dir"] = default_work_dir()
        changed = True

    if created or changed:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print("\n[配置] %s %s" % (CONFIG, "已生成" if created else "已补齐"))
    else:
        print("\n[配置] config.json 已存在且路径有效，未修改")

    if args.check_cookies:
        sys.exit(check_cookies(cfg))

    # 5. 缺失项汇总
    problems = []
    if not py_ok:
        problems.append("Python 版本过低（需 3.9+）")
    if missing_deps:
        problems.append("Python 依赖缺失: " + ", ".join(missing_deps))
    if not ffmpeg:
        problems.append("未找到 ffmpeg（跳帧 OCR 需要）")
    if not ocr:
        problems.append("未找到 RapidOCR 环境（跳帧 OCR 需要；仅字幕直取可忽略）")

    if problems:
        print("\n[缺失项]")
        for p in problems:
            print("  - " + p)
    else:
        print("\n[结果] 全部就绪")

    # 6. 安装（仅 --install-missing；非交互且无 --yes 时自动跳过安装）
    if args.install_missing:
        installed = False
        if missing_deps:
            if args.yes or confirm("是否用 pip 安装缺失依赖 (%s)？" % ", ".join(missing_deps)):
                installed = run_pip_install(missing_deps) or installed
        if not ffmpeg:
            if args.yes or confirm("是否尝试安装 ffmpeg（Windows 用 winget）？"):
                if install_ffmpeg():
                    ffmpeg = "ffmpeg"  # winget 装到 PATH
                    installed = True
        if not ocr:
            if args.yes or confirm("是否创建 RapidOCR 虚拟环境并安装（约数百 MB）？"):
                new_ocr = create_ocr_venv()
                if new_ocr:
                    ocr = new_ocr
                    installed = True
        if installed:
            fill("ffmpeg", ffmpeg)
            fill("yt_dlp", ytdlp)
            fill("ocr_python", ocr)
            with open(CONFIG, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            print("\n[配置] 已更新 %s" % CONFIG)

    # 7. 收尾
    print("\n===== 完成 =====")
    print("ffmpeg    : %s" % cfg.get("ffmpeg"))
    print("yt_dlp    : %s" % cfg.get("yt_dlp"))
    print("ocr_python: %s" % cfg.get("ocr_python"))
    print("work_dir  : %s" % cfg.get("work_dir"))
    print("\n下一步：在 Codex 会话中说「总结这个视频 BV1xxxx」即可。")
    print("如需静默字幕直取（推荐），按 README「使用要求 3」配置 data/cookies.txt，或用 --cookies-from-browser 静默提取 Chrome 登录态。")

    if (not py_ok) or missing_deps or not ffmpeg:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
