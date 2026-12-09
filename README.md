# BookmarkClearup

BookmarkClearup 是一个使用 Python 编写的本地桌面与命令行工具，用于安全合并、去重、归类与 AI 整理 Chrome、Edge 和 Safari 书签。项目当前版本为 `0.1.0`，支持 Chromium JSON、Netscape Bookmark HTML 与 Safari `Bookmarks.plist` 三种格式的混合输入与相互转换。

工具默认只执行 dry-run 并输出统计，不会修改任何书签文件。只有显式指定输出位置或确认原地覆盖时才会写入；原地覆盖前会自动创建带完整时间戳的 `.bak` 备份。

## 当前能力

| 能力 | 支持情况 |
| --- | --- |
| Chrome / Edge Chromium JSON | 支持 |
| Safari `Bookmarks.plist` | 支持 |
| Netscape Bookmark HTML | 支持 |
| JSON / HTML / Plist 混合合并与格式转换 | 支持 |
| Windows / macOS / Linux 常见 Profile 路径与本机浏览器自动识别 | 支持 |
| 精确 URL 与归一化 URL 去重、跨目录去重 | 支持 |
| 按域名归类与同域名不同后缀对比/手动筛选 | 支持 |
| 多协议 AI 书签智能分类（OpenAI / Claude / Gemini） | 支持 |
| PySide6 现代极简桌面工作台（含树形/平铺实时筛选预览） | 支持 |
| Firefox Profile 直接读取 | 暂不支持 |

JSON 会独立处理 `bookmark_bar`、`other`、`synced` 三个根节点；Safari `Bookmarks.plist` 将 `BookmarksBar` 与 `BookmarksMenu` 分别映射为 `bookmark_bar` 与 `other`；HTML 没有对应的多根结构，因此统一映射到 `bookmark_bar`。

## 环境与安装

- Python 3.11 或更高版本
- [uv](https://docs.astral.sh/uv/)

在项目根目录安装运行和开发依赖：

```powershell
uv sync
```

查看全部命令行参数：

```powershell
uv run python main.py --help
```

## 桌面界面

启动 PySide6 桌面界面：

```powershell
uv run python gui_main.py
```

界面采用现代极简侧边栏布局，包含四个工作区：

- **合并书签**：支持一键自动识别本机 Chrome / Edge / Safari 书签，或手动选择本地文件与浏览器 Profile；支持精确/归一化 URL 去重、跨目录去重与按域名归类；支持仅预览、保存单一结果、生成独立结果或确认后覆盖基准文件；右侧提供合并统计、书签预览（树形/平铺双视图 + 实时筛选）、操作摘要与运行记录。
- **AI 分类**：支持直接读取本机浏览器书签、本地文件或「合并书签」页的预览结果；内置 OpenAI、Claude、Gemini、DeepSeek、通义千问、智谱 GLM、Ollama（本地）及自定义预设，兼容 OpenAI / Anthropic Claude / Google Gemini 三种协议，支持一键拉取可用模型列表、测试连接、并发分批分类、原/新目录对比预览，以及安全另存为或覆盖原文件（配置持久化至 `~/.bookmarkclearup/ai_config.json`）。
- **同域名对比**：扫描相同域名但路径或参数不同的书签，支持「仅保留每组最新」「全部保留」、逐条勾选去留以及按组勾选归入域名文件夹，最后安全导出为新文件。
- **备份管理**：扫描指定目录并按起止时间筛选、清理本工具生成的 `*_bookmark_backup.bak` 备份文件。

GUI 默认使用仅预览模式；覆盖书签和删除备份均需弹窗二次确认。详细设计见 [`doc/ai/GUI功能设计.md`](doc/ai/GUI功能设计.md)。

## 快速开始

### 预览合并结果

命令必须指定一个基准文件和至少一个来源文件。默认只打印统计，不创建或修改文件：

```powershell
uv run python main.py --base .\chrome.json --source .\edge.json
```

可以一次合并多个来源，并启用归一化去重、跨目录去重或按域名归类：

```powershell
uv run python main.py --base .\chrome.json --source .\edge.json .\archive.html .\Bookmarks.plist `
  --strategy normalized-url --cross-folder --group-by-domain 3
```

输出格式类似：

```text
base=120 sources=80 new=15 result=135
```

### 检查同域名不同后缀书签

使用 `--inspect-domains` 输出同域名多条不同 URL 的分组报告（可单独传 `--base` 检查单个文件）：

```powershell
uv run python main.py --base .\chrome.json --inspect-domains
```

### 写入新文件

使用 `--output` 创建单一结果。目标文件必须尚不存在，格式默认根据目标扩展名判断：

```powershell
uv run python main.py --base .\chrome.json --source .\edge.json --output .\merged.json
```

通过目标扩展名或 `--output-format` 可以转换格式（支持 `json` / `html` / `plist`）：

```powershell
uv run python main.py --base .\chrome.json --source .\edge.html --output .\merged.html
uv run python main.py --base .\bookmarks.html --source .\edge.json --output .\merged.json --output-format json
uv run python main.py --base .\chrome.json --source .\edge.json --output .\Bookmarks.plist --output-format plist
```

使用 `--output-dir` 为每个输入生成一个采用其各自外壳和格式的独立结果：

```powershell
uv run python main.py --base .\chrome.json --source .\edge.json --output-dir .\merged
```

基准结果使用 `{基准文件名}_merged`，来源结果依次使用 `source_1_merged`、`source_2_merged`。任一目标已存在时，整组输出会被拒绝，且中途失败会自动回滚已创建文件。

## 浏览器 Profile 与自动发现

一键发现本机已安装的 Chrome、Edge、Safari 书签来源：

```powershell
uv run python main.py --detect-browsers
```

查看单个浏览器的本地 Profile：

```powershell
uv run python main.py --list-profiles chrome
uv run python main.py --list-profiles edge
uv run python main.py --list-profiles safari
```

使用 Profile 路径执行合并：

```powershell
uv run python main.py `
  --base-browser chrome --base-profile Default `
  --source-browser edge --source-profile Default `
  --output-dir .\merged
```

Profile 模式与 `--base`、`--source` 显式路径模式互斥。当前支持 Windows、macOS、Linux 的常见 Chrome / Edge 路径，以及 macOS / Windows 的 Safari 路径。

## 安全写回与备份

只有 `--in-place` 会覆盖基准文件。交互运行时必须输入 `yes`：

```powershell
uv run python main.py --base .\base.json --source .\edge.json --in-place
```

自动化场景必须同时传入 `--yes`：

```powershell
uv run python main.py --base .\base.json --source .\edge.json --in-place --yes
```

写回过程会在同一目录创建临时文件，完成序列化和格式验证后再原子替换原文件。覆盖前生成一份备份，命名格式如下：

```text
原文件名.YYYYMMDD_HHMMSS_bookmark_backup[_序号].bak
```

恢复前应先关闭浏览器，再将备份复制回原始路径：

```powershell
Copy-Item .\base.json.20260902_120000_bookmark_backup.bak .\base.json -Force
```

### 清理备份

备份不会自动删除。`--clean-backups` 默认只列出匹配文件，可用起止时间缩小范围：

```powershell
uv run python main.py --clean-backups .\bookmarks --start 20260901_000000 --end 20260930_235959
```

确认列表无误后增加 `--yes` 执行删除：

```powershell
uv run python main.py --clean-backups .\bookmarks --start 20260901_000000 --end 20260930_235959 --yes
```

清理命令只识别本工具生成的备份文件名，时间范围包含起止时刻。

## 合并规则

- 默认策略为 `exact-url`，可选 `normalized-url`（忽略 `http`/`https` 差异、`www.`、默认端口、末尾斜杠、Fragment，并对查询参数排序及剥离 `utm_*`、`fbclid`、`gclid`、`spm`、`ref` 等常见追踪参数）。
- 默认按书签根节点和目录路径分别去重，相同 URL 位于不同目录时会保留多份；传入 `--cross-folder` 后可启用跨目录全局去重。
- 同一去重键发生冲突时依次比较 `date_last_used` 和 `date_added`，保留时间较新的记录；非法时间按 `0` 处理。
- 合并保持稳定顺序，不修改输入对象，并确保输出树内节点 ID 全局唯一。
- 来源中缺失的受支持根节点会从其他输入补入。

Chromium JSON 输出会保留对应输入的 checksum、未知顶层字段和未知 roots。checksum 当前原样保留，不会重新计算，浏览器可能在加载后自行重建。

## HTML 与 Safari 工作流

- **HTML**：按 Netscape Bookmark 格式以 UTF-8 读写，保留 H1/TITLE 根名称、目录层级、标题、URL、`ADD_DATE` 和 `LAST_MODIFIED`。HTML 使用 Unix 秒，Chromium JSON 使用 WebKit 微秒，工具会在两种时间格式之间自动转换。HTML 输入统一映射为 `bookmark_bar`，导出时只输出 `bookmark_bar`。
- **Safari Plist**：通过 `plistlib` 以二进制 Plist 读写 `Bookmarks.plist`，将 `BookmarksBar` 与 `BookmarksMenu` 分别映射为 `bookmark_bar` 与 `other`，写回时保留原有 Plist 外壳与其他节点。

## 项目结构

![项目 UML 与结构示意](asset/uml_structure.excalidraw.png)

```text
BookmarkClearup/
├── main.py                     # CLI 入口
├── gui_main.py                 # GUI 入口
├── src/
│   ├── cli.py                  # 参数解析与工作流调度
│   ├── entity.py               # 书签树模型（__slots__ + 惰性 path/guid）
│   ├── functional.py           # 解析、遍历、索引化合并与目录插入
│   ├── bookmark_io.py          # Chromium JSON 读写与备份清理
│   ├── html_io.py              # Netscape HTML 单次遍历解析与导出
│   ├── safari_io.py            # Safari Bookmarks.plist 读写
│   ├── domain_ops.py           # URL 归一化、域名归类与同域名对比
│   ├── ai_classify.py          # 多协议 AI 书签分类、模型拉取与并发分批
│   ├── safe_file.py            # 安全原子写入与备份
│   ├── chromium.py             # Chrome/Edge/Safari 路径与自动发现
│   ├── gui.py                  # PySide6 桌面主窗口与四页工作流
│   └── ui/
│       ├── theme.py            # Linear/Apple 极简 QSS 主题与缓存 SVG 图标
│       └── widgets.py          # 通用布局构建器与 BookmarkPreviewWidget
├── bench/
│   └── benchmark.py            # 解析/合并/序列化性能基准脚本
├── test/                       # pytest 单元测试、GUI 测试、Hypothesis 属性测试与 fixture
├── asset/                      # 项目结构图
└── doc/ai/                     # 开发计划、性能方案、GUI 设计与预览图
```

## 测试

运行完整自动化测试：

```powershell
uv run pytest -q
```

当前基线包含 **121 项测试**，覆盖核心合并规则、JSON/HTML/Safari Plist 往返、URL 归一化与域名归类、三浏览器自动识别、多协议 AI 分类与模型拉取、安全写入与失败回滚、备份清理、Hypothesis 属性与不变量测试，以及 GUI 参数映射、预览筛选与确认流程。

测试使用脱敏的 Chrome-like 与 Edge-like fixture 及模拟请求，不读取本机真实浏览器数据。

## 已知限制

- 尚未在隔离账号下完成真实 Chrome / Edge / Safari 打开、同步和再次保存的人工验证。
- Chromium checksum 只保留原值，不重新计算。
- Firefox 尚未适配。
- AI 分类目前主要通过桌面端提供，尚未暴露 CLI 命令行入口；API Key 当前保存在本地 `~/.bookmarkclearup/ai_config.json`，尚未接入系统钥匙串。
- 项目尚未配置静态检查（ruff/mypy）、覆盖率、CI 和正式打包发布流程。
- 当前版本定位为经过自动化测试的本地开发工具，不应视为已完成发布验收的正式产品。

## 开发感想与演进记录

### 2025-03-25：从 Chromium JSON 开始

项目最初计划合并浏览器导出的 HTML 书签。Netscape Bookmark HTML 允许部分标签不闭合，结构更像宽松的树形交换格式，当时没有找到足够稳妥的解析方式，因此先转向结构明确的 Chromium 本地 JSON 文件。

JSON 更容易解析和合并，但直接修改浏览器配置也带来了新的顾虑：checksum、同步以及浏览器重新保存时的行为都需要验证。这些顾虑后来成为 dry-run、备份和原子写入设计的起点。

### 2026-09-02：补齐安全性与完整工作流

这一轮开发重新建立了自动化测试基线，明确了 URL 去重和较新记录胜出的规则，并把原来的脚本整理为默认 dry-run 的 CLI。写回现在需要显式确认，并通过同目录临时文件、格式验证、备份和原子替换降低数据损坏风险。

项目也重新处理了最初放弃的 HTML 工作流。借助 `lxml` 解析 Netscape 格式后，已经可以保留主要层级和时间信息，并支持 JSON/HTML 混合合并。Chrome 和 Edge 的常见 Profile 路径也扩展到了 Windows、macOS、Linux。

### 2026-09-22：新增桌面界面

项目新增基于 PySide6 的桌面工作台，将文件选择、浏览器 Profile、输出方式、格式转换、合并统计和运行日志集中到同一界面。备份扫描和按时间范围清理也有独立页面。GUI 复用现有 CLI 与安全写入逻辑，自动化测试扩充到 78 项。

### 2026-12-08：性能优化、不变量修复与三浏览器/域名能力

- **性能与正确性双升级**：通过基准脚本定位并线性化三大热点（HTML 解析提速 25.7x、合并冲突索引 68.8x、多目录插入 453.3x），实体改用 `__slots__` 与惰性 `path`/`guid`，删除死代码 `constant.py` 与 `metaclasses.py`，修复 8 项隐含不变量反例并引入 Hypothesis 属性测试。
- **核心能力扩展**：新增 URL 归一化去重、跨目录去重、按域名归类、同域名不同后缀对比与手动合并；新增 Safari `Bookmarks.plist` 读写和 Chrome/Edge/Safari 自动发现。
- **UI 全面焕新**：重构为 Linear / Apple 现代极简侧边栏风格，内置 SVG 图标，新增「同域名对比」页与合并结果树形/平铺双视图实时筛选预览。

### 2026-12-09：多协议 AI 书签分类与模块精简重构

- **AI 智能分类**：集成 OpenAI 兼容、Anthropic Claude、Google Gemini 三种 API 协议与 8 组服务商预设，支持一键拉取可用模型列表、连接测试、4 路并发分批分类、原/新目录对比预览与安全另存为/覆盖。
- **架构瘦身**：将 QSS 主题、SVG 图标缓存与通用预览组件抽离至 `src/ui/theme.py` 和 `src/ui/widgets.py`，全面精简重构核心与 UI 模块（`src/` 总计 1,621 行），在大幅扩充功能的同时保持代码紧凑清晰，全量测试提升至 121 项并全部通过。
