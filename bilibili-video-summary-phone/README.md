# bilibili-video-summary-phone — B站视频总结技能（手机简化版）

> 手机简化版：**仅字幕直取**（零第三方依赖，Python 标准库即可），供 Rikka 等移动端 agent 使用。
> 无 OCR / 无视频下载 / 无 ffmpeg。桌面完整版见同级 `bilibili-video-summary/`。

## 用法

```bash
python scripts/bili_mini.py subtitle --bvid BVxxx [--cid 分P的cid] [--cookies cookies.txt]
```

- 输出 JSON：`ok / info（标题/UP主/时长/pages）/ lines / text（纯文本）/ timed（带时间戳）`；
- `ok=false` → 该视频无字幕（可能需登录态），如实告知即可；
- 多 P 视频默认第一 P（`pages` 里有分 P 列表）。

## 获取 cookies（拿 AI 字幕需要；可选但强烈建议）

`cookies.txt` 是**你的 B站登录凭证，绝不提交/外传**——本文件夹不含任何 cookies。

1. **电脑导出**：装浏览器扩展（如 Get cookies.txt LOCALLY），在已登录 B站 的浏览器里导出 `cookies.txt`（Netscape 格式）；
2. **传到手机**：网盘 / USB / 聊天文件传输，放到手机任意目录（如 `/sdcard/rikka/cookies.txt`）；
3. **使用**：`--cookies /sdcard/rikka/cookies.txt`；
4. **过期**：SESSDATA 有时效，拿不到字幕时重新导出即可。

## 限制

- ⚠️ **尚未在真实手机 / Rikka 环境实测**：脚本已在桌面 Python 下测试通过（字幕直取稳定），但 Android 上的 Python 运行时、Rikka 集成、路径兼容性**未做全面验证**，如遇问题请反馈或自行调整；
- 多数视频的 AI 字幕需登录态（cookies），未配置时部分视频无字幕；
- 无 OCR / 视频下载，纯画面内容无法总结；
- B站接口可能变动导致失效。

## 隐私

- `cookies.txt` 已被 `.gitignore` 排除，绝不提交；
- 详细工作流见本文件夹 `SKILL.md`。
