---
name: bilibili-video-summary-phone
description: 手机版B站视频总结（仅字幕直取）。用户给出BV号时使用；拿不到字幕如实告知（手机版无OCR）。输出要点式总结，默认不落盘。
---
# B站视频总结（手机简化版）

## 边界
- 仅**字幕直取**（零第三方依赖，Python 标准库即可）；**无 OCR / 无视频下载 / 无 ffmpeg**。
- 匿名优先；拿 AI 字幕需登录态 → 可放 `cookies.txt`（Netscape 格式）后用 `--cookies` 指定。

## 获取登录 cookies（拿 AI 字幕需要；可选但强烈建议）

`cookies.txt` 是**你的 B站登录凭证，绝不提交/外传**——本仓库不含任何 cookies。

1. **电脑导出**：装浏览器扩展（如 Get cookies.txt LOCALLY），在已登录 B站 的浏览器里导出 `cookies.txt`（Netscape 格式）；
2. **传到手机**：网盘 / USB / 聊天文件传输，放到手机任意目录（如 `/sdcard/rikka/cookies.txt`）；
3. **使用**：`python scripts/bili_mini.py subtitle --bvid BVxxx --cookies /sdcard/rikka/cookies.txt`；
4. **过期**：SESSDATA 有时效，拿不到字幕时重新导出即可。

> 没有 cookies 也能跑，但多数视频的 AI 字幕需登录态 → 会如实返回"无字幕轨"。

## 流程
1. 定位+拉字幕：
   `python scripts/bili_mini.py subtitle --bvid BVxxx [--cid 分P的cid] [--cookies cookies.txt]`
   → 输出 JSON：`ok / info（标题/UP主/时长/pages）/ lines / text（纯文本）/ timed（带时间戳）`
2. 判断：
   - `ok=false` → **如实告知**"该视频无字幕（可能需登录态）"，不硬编内容；
   - `ok=true` → 用 `text`（要点式）或 `timed`（时间线）总结。
3. 总结规则：
   - 时间引用用 `分:秒`（如 `2:04-2:11`），不输出原始秒数；
   - 字幕为机翻/歌词/无意义时如实说明，不硬编；
   - 多 P 视频默认第一 P（`pages` 里有分 P 列表，可让用户选）；
   - 总结默认只在对话输出，不保存文件（保存需用户明确同意）。