# bilibili-video-summary — B站视频总结技能

给定 **BV 号**或**视频标题**，本技能可定位 B站视频并生成总结：**优先直取 AI 字幕**（完整 JSON、精确到秒），字幕不可得或用户要求时，再用**跳帧 OCR** 补充画面信息。支持要点式、时间线、详细笔记、观点提取四种总结风格。

## 功能特性

- **视频定位**：BV 号精确匹配；仅给标题时，搜索前 5 条结果，按「标题相似度 > 时长接近度 > UP主匹配 > 播放量」打分选出最符合的一条
- **字幕直取（主手段，静默优先）**：
  1. `prepare` 一步素材包：加载登录态（cookies.txt 或 `--cookies-from-browser` 静默提取，**全程不打开浏览器**）→ 字幕接口直取整份 JSON（精确到秒）；
  2. 拿不到才打开 Chrome（9222 调试端口页面上下文直取；或经 chrome 控制开启 AI 字幕，从页面资源里找到 aisubtitle CDN 地址后直接下载整份 JSON）。
- **跳帧 OCR（附加手段 / 兜底）**：yt-dlp 或 playurl 直连下载 → ffmpeg 跳帧抽图 → RapidOCR 后台静默识别（自动剔除 UP主名、bilibili 水印等噪声）
- **总结合成**：以字幕为主框架，OCR 文本补充画面信息；按用户选择的风格输出 Markdown（默认只在对话中输出，不写文件；保存需用户明确同意）
- **轻量自校验**：总结生成后自动对照字幕/OCR 原文核验关键事实，防止编造。
- **自动清理**：总结交付后自动删除下载的视频、帧图与中间文件

## 三步上手（新用户）

1. **安装**：把 `bilibili-video-summary/` 文件夹放进 Codex 技能目录（如 `~/.codex/skills/`）。
2. **一键配置**：在终端运行

   ```bash
   python bilibili-video-summary/scripts/setup.py --install-missing --yes
   ```

   该命令会：检测 Python 依赖 / ffmpeg / yt-dlp / RapidOCR，缺失时自动安装（请确认你同意它联网安装）；并自动生成 `config.json`（自动探测本机路径，无需手填）。
3. **开用**：在 Codex 会话里说「总结这个视频 BV1xxxx」或给出视频标题；技能会先确认总结风格与是否附加 OCR，再自动执行。

> 💡 想优先拿到 AI 字幕（推荐，快且完整）：按「使用要求 3」用浏览器扩展导出 cookies.txt 放到 `data/cookies.txt`；不配置也能用（走匿名 API / Chrome 兜底）。

## 使用要求

### 1. 环境要求

| 依赖 | 用途 | 说明 |
|---|---|---|
| Python 3.9+ | 运行脚本 | 需 `requests`、`websocket-client`、`yt-dlp` |
| RapidOCR 虚拟环境 | 跳帧 OCR | `pip install rapidocr_onnxruntime`；路径填在 `config.json` 的 `ocr_python` |
| ffmpeg | 视频合成 / 抽帧 | 需支持 h264/hevc/av1 解码与 jpg 输出；路径填在 `config.json` 的 `ffmpeg` |
| yt-dlp | 视频下载 | 路径填在 `config.json` 的 `yt_dlp` |

### 2. 配置要求

- **推荐**：直接运行 `python scripts/setup.py` 自动生成 `scripts/config.json`（自动探测 ffmpeg / yt-dlp / OCR / work_dir 路径；加 `--install-missing` 可自动安装缺失依赖，安装前会询问）；
- **手动**：把 `scripts/config.example.json` **复制一份并重命名为 `config.json`**，填入本机绝对路径（`ocr_python` / `ffmpeg` / `yt_dlp` / `work_dir`）。
- `config.json` 含本机路径，已被 `.gitignore` 排除，**不要提交到仓库**。

### 3. 登录态要求（静默字幕直取的前提）

- **推荐**：用浏览器扩展（如 Get cookies.txt LOCALLY）导出已登录 B站 的 **cookies.txt**（Netscape 格式），放到 `data/cookies.txt`；
- **备选**：用 `--cookies-from-browser chrome[::<用户数据目录>]` 参数从已登录 B站 的 Chrome 静默提取（yt-dlp，不开浏览器）；
- 两者都没有 → 自动降级为「打开 Chrome 兜底」，需要 Chrome 9222 调试端口，或已安装 ChatGPT 浏览器扩展（复用已登录账号，不开无痕窗口）。

### 4. 权限要求

- 在受限环境（如沙箱）里若读不到 Chrome 的 cookies 数据库（报错 `could not find chrome cookies database`，但文件实际存在），需要在沙箱外运行相关脚本，或直接改用 `data/cookies.txt`。

### 5. 隐私与安全要求

- `data/cookies.txt` 是 **B站登录凭证**，已被 `.gitignore` 排除，**绝不提交、不外传**；
- 该文件位于技能目录内，**删除技能时随之删除**；
- 若 `cookies_file` 指向技能目录外的路径，删除技能时不会自动删除，需自行清理。

### 6. 使用行为约定

- 每次使用会先**询问**总结风格（要点式 / 时间线 / 笔记 / 观点）以及是否需要附加 OCR；
- 总结**默认只在对话中输出 Markdown，不保存文件**；保存需用户明确同意并指定路径；
- 总结完成后自动清理下载的临时文件。

## 不提交的文件与替代方案

以下文件包含本机路径或登录凭证，**一律不进版本库**；仓库中均已用示例/占位替代：

| 原文件 | 仓库内的替代 | 说明 |
|---|---|---|
| `scripts/config.json` | `scripts/config.example.json` | 示例模板；可运行 `scripts/setup.py` 自动生成 |
| `data/cookies.txt` | `data/.gitkeep`（占位） | B站登录凭证，不提供示例；按「使用要求 3」自行导出 |
| `scripts/__pycache__/`、`*.pyc` | 无 | Python 缓存，`.gitignore` 排除 |
| `bili_summary_work/`（运行时工作目录） | 无 | 运行时自动创建，`.gitignore` 排除 |

## 目录结构

```
bilibili-video-summary/
├── SKILL.md                 # 工作流主文档（Codex 读取）
├── agents/openai.yaml       # UI 元数据
├── references/api.md        # B站 API / WBI 签名 / 字幕直取 / Chrome 调试参考
├── scripts/
│   ├── bili_api.py          # 定位 / 搜索打分 / 字幕（prepare 一步素材包：视频信息+分P+字幕）
│   ├── chrome_cdp.py        # 9222 CDP：subtitle-json 直取 / 开字幕 / 跳帧截图
│   ├── download_verify.py   # yt-dlp + playurl 直连下载 + 时长校验
│   ├── extract_frames.py    # ffmpeg 跳帧抽图
│   ├── ocr_frames.py        # 调 OCR venv 静默识别 + 水印过滤
│   ├── venv_ocr_worker.py   # RapidOCR worker（在 OCR 虚拟环境内运行）
│   ├── cleanup.py           # 总结后清理临时文件
│   ├── setup.py             # 环境检查 / 自动生成 config.json / 缺依赖询问后安装
│   ├── config.example.json  # 配置示例（可运行 setup.py 自动生成 config.json）
│   └── config.json          # 本机配置（gitignore，不提交）
└── data/                    # 运行时数据（cookies.txt 在此，gitignore，随 skill 删除）
```

> 同仓库还包含 `bilibili-video-summary-phone/`（**手机简化版**：仅字幕直取、零依赖，供 Rikka 等移动端使用），见其自身 SKILL.md；其登录 cookies 需**自行获取**（仓库不含任何登录凭证）。
## 安装

1. 把 `bilibili-video-summary/` 放进 Codex 技能目录（如 `~/.codex/skills/` 或项目技能目录）；
2. 运行 `python scripts/setup.py --install-missing --yes` 自动安装依赖并生成配置（见「三步上手」）；
3. 需要静默字幕直取时，按「使用要求 3」配置 cookies.txt。

## 使用（在 Codex 会话内）

直接说「总结这个视频 BV1xxxx」或给出视频标题即可；技能会先确认总结风格与是否附加 OCR，然后自动执行。

## 开源说明

本项目基于 **MIT 许可证** 开源（见仓库根目录 `LICENSE`）。

- ✅ 你可以自由使用、复制、修改、分发（包括商用），但需保留原始版权与许可声明；
- ⚠️ 软件按「原样」提供，**无任何明示或默示担保**，因使用本项目造成的任何后果由使用者自行承担；
- 🔒 隐私声明：仓库中**不含** `data/cookies.txt`、`scripts/config.json` 等本机凭据与路径（已被 `.gitignore` 排除）；使用时请按「使用要求 3」自行配置登录态，**切勿将个人凭据提交到任何仓库**；
- 💡 意见与改进：欢迎通过 GitHub Issue / PR 交流（当前仓库为私有，公开后开放协作）。

## 通用性说明（非 Codex 使用）

- **核心能力是通用 Python CLI**：`scripts/` 下所有脚本不依赖任何 agent，可被任意程序/人直接调用；
- **Skill 文档为业界标准格式**：`SKILL.md`（frontmatter + 工作流）与 Claude Code 等主流 agent 的 skill 格式兼容，拷贝到对应技能目录即可读取；
- **浏览器兜底路径为 Codex 专属**：字幕静默直取失败后走 Chrome 的路径依赖 Codex 的 chrome 控制 / computer-use 能力；其他 agent 若有可用的浏览器自动化方式，可自行替代（见 `SKILL.md` Step 4）；
- **`agents/openai.yaml` 是 Codex 界面元数据（可选）**：仅用于 Codex 桌面端技能卡片的显示名/简介/默认提示词，**其他 agent 不需要，删除不影响任何功能**。

## 隐私说明

- `data/cookies.txt` 已被 `.gitignore` 排除，绝不提交；删除技能时随之删除；
- `scripts/config.json` 含本机绝对路径，不提交（可用 `scripts/setup.py` 自动生成）。
