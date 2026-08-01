# B站 API 与 Chrome 调试参考

## 端点一览（基址 https://api.bilibili.com）

| 用途 | 端点 | 说明 |
|---|---|---|
| 视频信息 | `GET /x/web-interface/view?bvid=BVxxx` | 无需登录。返回 aid/cid/title/duration/owner/stat |
| 搜索视频 | `GET /x/web-interface/search/type?search_type=video&keyword=K&page=1` | 无 cookie 可能被风控(-412)。结果 `data.result[]`，title 含 HTML 标签需剥离 |
| 字幕轨 | `GET /x/player/wbi/v2?bvid=&cid=` | 需 WBI 签名。返回 `data.subtitle.subtitles[]`，字段 `lan`(如 zh-CN)、`subtitle_url`、`ai_status` |
| 字幕轨(兜底) | `GET /x/player/v2?bvid=&cid=` | 旧端点，无需 WBI，部分情况仍可用 |
| WBI keys | `GET /x/web-interface/nav` | `data.wbi_img.img_url/sub_url`，文件名去掉 `.png` 即 img_key/sub_key |
| 下载直链 | `GET /x/player/playurl?bvid=&cid=&qn=64&fnval=16` | 高清晰度需登录 cookie，故优先用 yt-dlp |

## 字幕 JSON 结构（subtitle_url 返回体）

```json
{"font_size":0.4,"font_color":"#FFFFFF","background_alpha":0.5,"body":[
  {"from":10.24,"to":13.5,"location":2,"content":"这是字幕内容"}
]}
```

`ai_status`：0=无 AI 字幕，1=有 AI 字幕，2=生成中。AI 字幕(subtitle_url 含 `aisubtitle`)与投稿字幕同样走 body 数组。

## WBI 签名要点（bili_api.py 已内置）

1. 从 nav 接口取 img_key、sub_key；
2. mixin_key = 按 MIXIN_KEY_ENC_TAB 重排 (img_key+sub_key) 取前 32 字符；
3. 参数剔除 `w_rid/wts`，value 过滤 `!'()*` 字符，按 key 字典序 urlencode；
4. 加 `wts=当前秒`，`w_rid=md5(query+mixin_key)`。

## 搜索风控与登录态

- 无 cookie 搜索偶发 `-412`/`-403`；有 cookie 文件时：`bili_api.py ... --cookies cookies.txt`（Netscape 格式）。
- 风控仍失败 → 用 Chrome 兜底：在 B站搜索页搜索关键词，取页面前 5 个视频结果对比（标题/UP主/时长）。
- yt-dlp 用 Chrome 登录态：`--cookies-from-browser chrome`（Chrome 运行时可能锁库失败，则先无 cookie 下载低清晰度，OCR 足够）。

## Chrome 9222 调试端口

启动（复用登录态，需先退出普通 Chrome 或用独立 profile 登录一次 B站）：
```powershell
chrome.exe --remote-debugging-port=9222 --user-data-dir="<你的Chrome用户目录或独立profile>"
```
- 探测：`http://127.0.0.1:9222/json/version`
- 列标签页：`http://127.0.0.1:9222/json/list`
- 新建标签页：`PUT /json/new?url=...`（Chrome 111+ 必须 PUT）
- 驱动走 websocket（`webSocketDebuggerUrl`）：Page.navigate / Runtime.evaluate / Page.captureScreenshot
- 9222 不可用时 → 改用 chrome 控制技能（control-chrome，`agent.browsers.get("chrome")`），复用已登录 Chrome，同样做：开 CC 字幕、seek 截图、保存帧图后调 ocr_frames.py。

## 播放器 DOM 选择器（新播放器）

- CC 按钮：`.bpx-player-ctrl-cc`
- 字幕文本：`.bpx-player-subtitle-text`
- 视频：`video`（设置 `muted=true` 避免自动播放被拦截，`currentTime` seek，`pause()`）


## AI 字幕直取（登录态，核心链路）

**原理**：匿名 API 拿不到 AI 字幕（返回 0 条）；必须让已登录的播放器"主动"加载字幕，
再抓字幕 CDN URL 直接下载整个 JSON 文件。

### 1. 字幕轨列表接口（播放器实际调用的）
`GET https://api.bilibili.com/x/v2/subtitle/web/view`
参数：`oid=<aid>&pid=<aid>&context_ext={"video_type":1}&type=1&cur_production_type=0&preferred_language=ai-zh&playlist_switch=0`
- 需登录 Cookie（浏览器页面上下文 fetch 自动携带；普通 requests 不带 cookie 会 412/返回非 JSON）。
- 返回 `data.subtitle.subtitles[]`，取 `lan=ai-zh` 的 `subtitle_url`。

### 2. 字幕 CDN URL（aisubtitle）
`https://aisubtitle.hdslb.com/bfs/ai_subtitle/prod/<aid><cid><内容hash>?auth_key=<时间戳>-<签名>-0-<校验>`
- 域名 `aisubtitle.hdslb.com` 是 B 站 AI 字幕专用 CDN；
- **auth_key 限时有效**（分钟级），抓到 URL 后必须尽快下载；
- ⚠️ **URL 不能截断**：auth_key 尾部还有 `-0-<32位hex>`，显示/截取时丢失会导致 403。

### 3. 下载字幕 JSON
```python
requests.get(url, headers={"Referer": "https://www.bilibili.com/video/<BV号>", "User-Agent": UA})
```
返回体：
```json
{"body": [{"from": 41.16, "to": 42.9, "content": "字幕内容"}, ...]}
```

### 4. 获取 CDN URL 的两种途径
- **chrome 控制（pageAssets）**：开字幕 → `(await tab.capabilities.get("pageAssets")).list()` → 过滤 `url` 含 `aisubtitle`。
- **9222 CDP**：`chrome_cdp.py subtitle-json`（页面上下文 fetch 字幕轨接口+JSON，一步到位）。

### 5. 播放器字幕 DOM（新播放器）
- 字幕按钮：`.bpx-player-ctrl-subtitle`（旧版 `.bpx-player-ctrl-cc`）
- 语言项：`.bpx-player-ctrl-subtitle-language-item`（激活态 class 含 `bpx-state-active`，`data-lan="ai-zh"`）
- 渲染文本：`.bpx-player-subtitle-wrap`
- 验证开启：`.bpx-player-ctrl-subtitle-language-item.bpx-state-active` 存在

## 静默取登录态（不开 Chrome）

- 字幕直取默认**静默优先**：匿名 → cookies.txt → Chrome profile 静默提取（yt-dlp `extract_cookies_from_browser`，不开浏览器）。
- 本机若 Chrome 用户目录不在默认路径（`C:\Users\<用户>\AppData\Local\Google\Chrome\User Data`），
  需在 `scripts/config.json` 配 `chrome_user_data_dir`（形如 `...\User Data`），
  或在 `cookies_file` 配 Netscape 格式 cookies.txt（可用浏览器扩展导出）。
- 所有静默方式都拿不到字幕时，才打开 Chrome（9222 CDP `subtitle-json` 或 chrome 控制 pageAssets 流程）。
- yt-dlp 的 cookies-from-browser 同样支持 `chrome::<用户数据目录>` 语法。

## 导出 cookies.txt（浏览器扩展）

- 推荐扩展：**Get cookies.txt LOCALLY**（Chrome 应用商店），导出格式选 **Netscape**。
- 步骤：登录 bilibili.com → 扩展里对 `https://www.bilibili.com` 域导出 cookies → 存为 cookies.txt。
- 放到 `<skill>/data/cookies.txt`（默认路径，随 skill 删除而删除），
  或在 `scripts/config.json` 的 `cookies_file` 指定其他路径（相对 skill 根目录解析）。
- 验证：`bili_api.py subtitles-v2 --bvid ... --cid ...` 输出含 `cookies_file_count` 即生效。

## 常见错误码

| code | 含义 |
|---|---|
| -412 | 请求被风控（搜索/播放接口）→ 换 cookies 或走 Chrome |
| -352 | 登录态校验失败 → 刷新 cookie |
| -404 | 视频不存在/已删除/仅会员可见 |
| 403 | 字幕接口拒绝 → 走 Chrome 页面开启 CC |
