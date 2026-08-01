#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OCR venv 内运行的静默识别 worker（由 ocr_frames.py 调用，无窗口）。

用法:
  venv_ocr_worker.py --input DIR [--input img1.jpg ...] --out result.json

对每张图输出 {文件名: [识别文本行]} 写入 JSON。抑制 RapidOCR 日志输出。
"""
import argparse
import json
import os
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-len", type=int, default=2, help="丢弃过短文本")
    args = ap.parse_args()

    files = []
    for item in args.input:
        if os.path.isdir(item):
            files += sorted(
                os.path.join(item, f) for f in os.listdir(item)
                if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
        elif os.path.isfile(item):
            files.append(item)

    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR()

    result = {"frames": {}, "total_texts": 0}
    for path in files:
        name = os.path.basename(path)
        try:
            r, _ = ocr(path)
            texts = []
            if r:
                for box, text, score in r:
                    t = (text or "").strip()
                    if len(t) >= args.min_len:
                        texts.append(t)
            result["frames"][name] = texts
            result["total_texts"] += len(texts)
        except Exception as e:
            result["frames"][name] = []
            result["frames"][name + "_error"] = str(e)

    if args.out and os.path.dirname(os.path.abspath(args.out)):
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    print(f"OCR_DONE frames={len(result['frames'])} texts={result['total_texts']}")


if __name__ == "__main__":
    main()
