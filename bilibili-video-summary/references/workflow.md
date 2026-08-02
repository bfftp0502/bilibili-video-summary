# 完整工作流（SKILL.md 的详细执行版）

> 本文档是 `SKILL.md` 的配套参考：SKILL.md 给出触发条件、边界与主流程骨架，本文档给出每一步的命令、判定与兜底。两者信息保持一致，改动时需同步。

## 概述

给定 BV 号或视频标题，定位视频后优先抽取字幕；无字幕则跳帧 OCR。

**字幕直取（AI字幕完整JSON）为主手段**：`prepare` 一步素材包（匿名 → cookies 静默 → 字幕接口直取整份 JSON）；拿不到再走 9222 CDP / chrome控制 pageAssets → DOM逐行兜底（⚠️ 浏览器兜底为 **Codex 专属**集成，其他 agent/环境可用自身浏览器自动化方式替代）；
字幕不可得或用户要求附加时，用**跳帧OCR**（API下载→抽帧 或 网页截帧）补充画面信息。
最终按用户选择的总结语义生成 Markdown 总结（默认仅输出到对话，是否保存文件必须询问用户）。

**快速路径（性能优化）**：用户给出 **BV 号 + 明确总结意图 + 单 P** 时，直接
`python scripts/bili_api.py prepare --bvid BVxxx --segments` 一步拿全素材（stdout 含
`title/owner/pages/pubdate_str/text/segments/lines`，segments 为带 from/to 的字幕行），
**不落盘、不单独 locate、不读文件、不转日期、不 cleanup**——一次命令即可开始总结合成。
标准路径（标题搜索 / 多 P / OCR / Chrome）仍按下方完整流程。

## 首次使用配置（只在未配置时询问，确认后写入 config.json 保存）

- 前置：先按「前置检查」用 `python scripts/setup.py` 生成 `config.json`（自动探测本机路径），再进行以下登录态询问。
- 💡 **使用建议**：定位请**优先提供 BV 号**（精确可靠、直接命中）；**标题搜索存在不稳定性**——同标题系列多集、同 UP主、联合投稿合作者、机翻标题等场景，自动打分可能选中非目标结果；仅给标题时，skill 会搜索前 5 条并展示确认卡请你确认。
- 🔧 **首次安装验证（可选）**：配置完成后，**询问用户**"是否用内置的两个 BV 号跑一次回归验证？"
  - 用户同意 → 按「回归自检」跑：`BV1gJVY61EXG` 预期 `lines=0`（纯音乐过滤）、`BV1YXL36hEG5 --pid 1` 预期 `lines=102`（AI 字幕直取）；
  - **双向互证**：两项必须同时成立——纯音乐 `lines=0`（证明「该过滤的过滤了」）+ 有字幕视频 `lines=102`（证明「该拿到的拿到了」）；若两个都是 0，可能是接口/cookies 全挂的**假通过**，需排查而非判定过滤成功；
  - 两项均符 → 提示环境就绪；不符 → 按「回归自检」排查（cookies / 音乐过滤 / 字幕轨）；
  - 用户不需要 → 跳过，直接进入使用。
- **询问用户**：是否需要静默获取 B站登录态以便字幕直取？
  - 推荐：用浏览器扩展导出 **cookies.txt**（Netscape 格式，需含已登录 B站的 Cookie），
    放到 `<skill>/data/cookies.txt`（默认位置，或用户指定路径后写入 `config.json` 的 `cookies_file`）；
  - 备选：提供已登录 B站的 Chrome 用户目录，用 `--cookies-from-browser chrome[::<用户数据目录>]` 静默提取（yt-dlp，不开浏览器）；
  - 都不需要 → 保持为空，后续字幕直取走匿名/开 Chrome 兜底。
- 已配置（`cookies_file` 文件存在）→ 不再询问，直接用。
- ⚠️ **删除本 skill 时**：`data/cookies.txt` 位于 skill 目录内，随目录删除而删除；
  若 `cookies_file` 指向 skill 外路径，删除 skill 不会删除该文件，请用户自行清理。

## 前置检查（每次开始前）

1. **快速门卫**：运行 `python scripts/setup.py --quick` —— config.json 存在且关键路径有效即打印 OK（约 1 秒），**每次总结前用它**，避免完整检查的启动开销。
2. 快速门卫失败（无 config.json / 路径无效 / 依赖缺失）→ 运行 `python scripts/setup.py` 自动生成或检查；**依赖缺失时先询问用户是否需要安装**，用户同意后运行 `python scripts/setup.py --install-missing --yes` 自动安装（pip 依赖 / ffmpeg / RapidOCR venv），装完自动写回 `config.json`。
3. `python scripts/chrome_cdp.py probe`（或直接请求 `http://127.0.0.1:9222/json/version`）探测 Chrome 9222 是否可用——**仅标准路径需要**（走 Chrome 兜底 / 网页截帧时）。
4. `work_dir` 可写性：受限环境（沙箱）若 `config.json` 的 `work_dir` 不可写（报 Permission denied / 无法创建目录）→ 先确认当前会话可写目录（如 `%USERPROFILE%\Documents\Codex\...`），用 `--out` / `--work-dir` 临时覆盖，不要用失败试错。

## 工作流

### Step 1 解析输入

- 正则 `BV[0-9A-Za-z]{10}` 提取 BV 号；否则提取标题（引号内优先）。
- 识别总结语义：要点式 / 时间线 / 详细笔记 / 观点提取（未识别默认要点式）。
- 两者都无 → 向用户追问，不猜。

### Step 2 定位视频（展示确认卡）

> 💡 有 BV 号请**优先用 BV 号**（精确）；标题搜索有不确定性，结果以确认卡为准。

- 有 BV 号：`python scripts/bili_api.py locate --bvid BVxxx` → 直接命中，展示 标题/UP主/时长/播放量。
- 只有标题：`python scripts/bili_api.py pick --keyword "标题" [--expect-duration 秒] [--author UP主]`
  → 取搜索结果前 5 条，按 标题相似度>时长接近>UP主匹配>播放量 打分选最优，把 5 条和选中项展示给用户确认。
- 搜索 API 被风控(-412)：改用 Chrome（见 Step 4 的 chrome 路径）在 B站搜索页取前 5 结果对比。
- **联合投稿识别**：视频可能是多人联合投稿（主 UP主 + 合作者，如 后期/设计）。用户给的 UP主 名可能是**合作者**：`pick` 的 `--author` 只匹配搜索返回的主 UP主（搜索 API 不暴露合作者），未命中不代表视频不存在——用 `prepare`/`locate` 输出的 `staff` 字段校验合作者，或让用户从前 5 条确认。
- **分数接近时让用户选**：`pick` 输出 `close_top=true`（最高分与第二名差 <20，或最高分 <60 表示标题匹配弱）时，**必须展示前 5 条让用户选择**，不得静默按 best 继续；分数悬殊时展示确认卡即可。
- **同标题系列多集**：当搜索结果的标题高度相似 / 同一 UP主（如同一剧集系列）时，AI 应识别为「系列视频」，**展示集数清单让用户指定是哪一集**，不得只取打分最高的一条静默继续。
- **多 P 检查**：定位后若视频为多 P（view API 的 `pages.length > 1`），**必须询问用户**：总结哪一 P（默认第一 P）还是全部/逐 P，确认后再进 Step 3；不得静默只取第一 P。
- **一步素材包（prepare，快速路径的核心）**：单 P 或已确认 P 时，直接
  `python scripts/bili_api.py prepare --bvid BVxxx [--pid N] [--cookies cookies.txt] [--segments]`
  ——一次拿到 视频信息 + 分P列表 + 字幕全文（输出 JSON 含 `title/owner/staff/pages/text/lines/pubdate_str` 等）；
  - 加 `--segments`：stdout 额外输出带 from/to 的字幕行 `segments`，**不落盘**（快速路径用，省掉读文件/转日期/清理）；
  - 不加 `--segments` 时若需留档可加 `--out <json> --text <txt>` 落盘（标准路径 / 需保留素材时）；
  - `--cookies` 省略时自动用 `<skill>/data/cookies.txt`；`multi_p=true` 时先确认 P 再指定 `--pid`。

### Step 3 询问总结方式与抽取手段

- **快速路径（BV号 + 明确总结意图 + 单 P）**：**跳过本步**，直接按默认（要点式 + 仅字幕直取）进 Step 4；仅输出前说明保存询问。
- 标准路径展示确认卡后询问：
  1. 是否总结？总结方法（要点式/时间线/详细笔记/观点提取），默认要点式；
  2. **抽取手段**：字幕直取是默认主手段；询问是否需要附加手段——
     - **仅字幕直取**（默认，快且全）
     - **字幕直取 + 跳帧OCR补充**（画面花字/PPT文字/水印信息）
     - **仅跳帧OCR**（用户指定/字幕不可得时自动切换）
- 用户确认后才继续；**总结只在对话内输出 Markdown，不要保存文件；是否保存由用户提出后另行询问保存路径**。

### Step 4 字幕直取（主手段，静默优先——能不开 Chrome 就不开）

**顺序**：静默（匿名 → cookies.txt → Chrome profile 静默提取）→ 仍无才开 Chrome。

1. **静默阶段（全程不开浏览器）——一步素材包 prepare**：
   `python scripts/bili_api.py prepare --bvid BVxxx [--pid N] [--cookies cookies.txt] [--segments]`
   - 输出 JSON 含 `title/owner/pages/multi_p/pid/text/lines/source/pubdate_str` 等（定位信息+字幕一次拿全）；
   - 字幕链路：加载 cookies（`--cookies` 或默认 `<skill>/data/cookies.txt`）→ 字幕接口 player_api（wbi 签名）→ 空则 v2 兜底（`x/v2/subtitle/web/view`）→ 直下完整 JSON；仅显式传 `--cookies-from-browser` 时才做 Chrome profile 静默提取（yt-dlp，不开浏览器）；
   - `--cookies` 省略时自动用 `<skill>/data/cookies.txt`（配置见"首次使用配置"的 `cookies_file`）；
   - **字幕全文读取（快速路径）**：加 `--segments` 后 stdout JSON 自带 `segments`（带 from/to 的行），**无需落盘/读文件**；bili_api.py 已对 stdout 做 UTF-8 reconfigure，捕获即用。需要留档时才加 `--out/--text` 落盘（读文件用 `Get-Content <file> -Encoding UTF8`）。
   - 成功 → 完整字幕 JSON（精确到秒）→ **字幕主框架**。
      - 用户选"仅字幕直取" → 直接 Step 6；
      - 用户选"字幕直取 + OCR补充" → 继续 Step 5 做 OCR 补充。

2. **静默失败（无 cookies 可用 / 接口仍空）→ 才开 Chrome**（复用已登录账号，不新开无痕）——⚠️ 本节为 **Codex 专属**（依赖其 chrome 控制 / computer-use 能力），其他 agent 可用自身浏览器自动化方式替代：
   - 有 9222：`python scripts/chrome_cdp.py subtitle-json --url "https://www.bilibili.com/video/BVxxx" --out <work_dir>/subtitle_full.json --text <work_dir>/subtitle_text.txt`
     → 页面上下文 fetch `x/v2/subtitle/web/view`（自动带登录 Cookie）→ aisubtitle CDN 完整 body。
   - 无 9222 → chrome 控制（control-chrome 技能）：
     ① 打开视频页 → 开启 AI 字幕（cua 点击 `.bpx-player-ctrl-subtitle` 按钮 → `.bpx-player-ctrl-subtitle-language-item`"中文"项，坐标实时取 rect，验证 `bpx-state-active`）；
     ② `(await tab.capabilities.get("pageAssets")).list()` 过滤 `url` 含 `aisubtitle` → 得到 CDN URL；
        ⚠️ **保留完整 URL**（auth_key 尾部的 `-0-...` 不能截断，否则 403）；
     ③ Python `requests.get(url, headers={"Referer": "<视频页>"})` 直下 JSON（auth_key 限时，抓到即下）。
   - 兜底（pageAssets 拿不到/下载失败）：**DOM 逐行抽取**——暂停视频，循环按 `ArrowRight`（5s/次）seek，
     读 `.bpx-player-subtitle-wrap` innerText 去重（chrome 控制 evaluate 只读，只能真实按键）。

3. 拿到完整字幕 → **字幕主框架**。
   - 字幕确实不可得（无 AI 轨）→ 自动转 Step 5 纯 OCR。

### Step 5 跳帧OCR（附加手段 / 字幕不可得时）

1. **API 下载优先**：`python scripts/download_verify.py --bvid BVxxx --outdir <work_dir>/video --expected-duration <时长>`
   （下载链：yt-dlp 无cookie → yt-dlp chrome登录态 → **playurl 直连 480p**，时长校验失败判为不可用）
2. 下载成功 → `python scripts/extract_frames.py --video <下载文件> --outdir <work_dir>/frames`
   （<10min 每10s、>=10min 每30s、上限120帧，自动拉大间隔）
   → `python scripts/ocr_frames.py --frames <work_dir>/frames --out <work_dir>/ocr.json --text <work_dir>/ocr_text.txt`
   （后台静默，无窗口；自动剔除UP主名/bilibili水印等常驻噪声）
3. 下载失败/时长不符 → 网页截帧 OCR：9222 `chrome_cdp.py screenshots` 或 chrome 控制逐段 seek + `tab.screenshot()`，
   存 `<work_dir>/frames` 后同上调 `ocr_frames.py`。
4. OCR 文本记为**补充材料**（若有字幕）或**主框架**（纯 OCR 时）。

### Step 6 总结合成

- **有字幕（主手段）**：以完整字幕 JSON 为主框架（含时间戳），OCR 文本（若做）补充字幕未覆盖的画面信息；
- 无字幕：以 OCR 文本为主框架，按时间/帧序组织。
- 按用户选择的语义生成 Markdown 总结：
  - 要点式：分条核心结论 + 每个结论的来源片段
  - 时间线：按时间戳列出关键节点
  - 详细笔记：结构化完整笔记（可含小节标题）
  - 观点提取：作者论点、论据、态度
- **标题/描述/标签作为补充信息源**：总结时结合定位阶段的 标题/UP主/描述/标签 作为上下文；当字幕为歌词/无意义轨（翻唱、二创、音乐视频）或纯 OCR 画面字时，描述与标签是主要信息源，并在总结中注明信息来源（字幕/描述/OCR）。
- **字幕质量判断**：字幕疑似机翻低质量（英文人名/专有名词错乱、语序不通、明显机翻腔）时，如实标注「字幕为机翻，质量低」，**不得据其硬编内容**；优先用标题/描述等可靠信息源，并建议用户附加 OCR 兜底（画面信息）。
- **时间戳可用性**：时间线风格依赖字幕 JSON 的 `from/to`。B站 AI 字幕标准格式均含 `from/to`（默认可用，此前视频均正常出时间线）；**只有当确认 `body` 条目确实无 `from/to`**（如部分 CC/歌词轨）时，才自动降级为要点式/笔记式并说明原因，不得编造时间戳。
- **时间戳格式**：总结中的时间引用统一用 `分:秒`（不足 1 小时，如 `2:04-2:11`）或 `时:分:秒`（≥1 小时，如 `1:02:11`）；**不输出原始秒数**（如 124.93）。字幕 JSON 的 from/to 为秒，输出前换算。
- **轻量自校验（生成后必做，防幻觉）**：把总结中的关键事实句（时间线、数字、结论、引用）对照已到手的字幕/OCR 文本逐条核验：有依据的保留（可附时间戳）；无依据或与原文冲突的修正/删除，不得编造；全部核验完再输出最终版。若用户赶时间可跳过，但需说明「未做自校验」。
  - 字幕识别错误的修正措辞统一用「B站 AI 字幕识别误差」（字幕本身是 B站 语音识别产物）；**不得写成「ASR 误识别」**——本 skill 无 ASR 模块。
- **清理与输出顺序**：总结文本生成并自校验完成后——**有落盘**（--out/--text/OCR/下载）先执行 Step 7 清理，再输出最终 Markdown；**无落盘**（--segments 一步流）直接输出，无需清理。

### Step 7 清理临时文件（输出最终总结前必做）

- **仅当本流程有落盘时执行**（快速路径 --segments 不落盘 → 跳过本步）。
- 总结文本已生成并自校验完成后、**向用户输出最终总结之前**，执行 `python scripts/cleanup.py --bvid BVxxx`，
  删除 `<work_dir>/BVxxx` 下的下载视频、帧图、OCR/字幕中间结果，避免磁盘占用。
- 脚本仅删除 work_dir 的直接子目录并校验路径；若用户稍后要用其他总结方法重跑，
  重新抓取/下载即可（字幕直取分钟级、playurl 直连通常 10 秒内）。
- 清理完成后，再向用户输出最终 Markdown 总结，并按 Step 3 处理保存询问。

## 脚本速查

| 脚本 | 作用 |
|---|---|
| `bili_api.py` | locate / search / pick / **prepare（一步素材包：视频信息+分P列表+字幕，`--segments` 输出时间戳行不落盘）** |
| `download_verify.py` | yt-dlp 下载 + 时长校验 |
| `extract_frames.py` | ffmpeg 跳帧抽图 |
| `ocr_frames.py` | 调 venv 静默 OCR + 聚合文本（`venv_ocr_worker.py` 为其 worker） |
| `chrome_cdp.py` | probe / open / subtitle（DOM逐行） / subtitle-json（JSON直取） / screenshots（9222） |
| `cleanup.py` | 总结后删除指定 BV 的临时产物 |
| `setup.py` | 环境检查 / 自动生成 config.json / 缺依赖询问后安装 |

## 回归自检（改代码后快速验证主链路）

用两个**已知结果**的视频各跑一次 `prepare`，确认字幕直取与音乐过滤未退化：

| 检验点 | BV 号 | 预期 |
|---|---|---|
| 纯音乐过滤 | `BV1gJVY61EXG`（Solar5 MV） | `lines=0`、`text` 为空（音乐标记被过滤） |
| AI 字幕直取 | `BV1YXL36hEG5 --pid 1`（李林880 P1） | `lines=102`、`text` 非空（字幕完整） |

```bash
python scripts/bili_api.py prepare --bvid BV1gJVY61EXG --cookies data/cookies.txt --segments
python scripts/bili_api.py prepare --bvid BV1YXL36hEG5 --pid 1 --cookies data/cookies.txt --segments
```

- **双向互证**：两项必须同时成立（纯音乐=0 且 有字幕>0），否则可能是接口全挂的假通过；
- 结果与预期不符 → 检查最近改动：`body_to_lines` 音乐过滤、字幕轨选择、cookies 链路；
- 诊断开启：设 `BILI_LOG_LEVEL=DEBUG` 后日志走 **stderr**（重试/接口失败细节），**stdout 仍是纯 JSON**，Agent 解析不受影响。

## 常见问题

- 搜索 `-412`：加 `--cookies cookies.txt`，仍失败走 Chrome。
- yt-dlp 提示 Chrome 锁库：无 cookie 低清晰度下载即可，OCR 不受影响。
- 9222 探测失败且 chrome 控制不可用：明确告知用户，请其按 `references/api.md` 启动调试端口或登录 Chrome。
- 多 P 视频：定位时 `pages.length > 1` 必须询问总结哪一 P / 全部（见 Step 2）；未指定时默认第一 P（`pages[0].cid`）。
