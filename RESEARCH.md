# Phase 0 技术调研与方案选择 (RESEARCH.md)

> 调研日期：2026-11-29  
> 目标场景：面向通信工程专业课程的超星学习通练习题目采集、Agent 批量解析、本地知识库增强及与 ScriptCat「木金网课助手」公开自定义题库接口的合规对接。

---

## 1. 环境探查结果

本机已就绪的核心运行环境：
- **OS**: macOS (Apple Silicon / aarch64)
- **Python**: 系统 Homebrew Python 3.15.2，且 `uv` 已安装并缓存 `CPython 3.12.14`（`/Users/allphata/.local/share/uv/python/cpython-3.12-macos-aarch64-none/bin/python3.12`）。选择 **Python 3.12** 作为项目虚拟环境版本，可确保 FastAPI、Pydantic、BeautifulSoup4、lxml、pypdf、python-pptx、Pillow 等依赖的预编译 wheel 稳定兼容。
- **Node.js**: v26.7.0 / npm（可用于可选的脚本检查或 Playwright 测试）
- **Git**: 已安装
- **AGY CLI (`agy`)**: 已在本地发现并验证 `/Applications/Gemini.app/Contents/Helpers/agy` (v1.5.5)！
  - 支持非交互无头批处理模式：`agy --disable-slash-commands --output-format json --json-schema '<schema>' --print-timeout 60s -p '<prompt>'`
  - **实测验证**：在本地执行单题香农公式测试，返回 `status: "SUCCESS"`，耗时 `5.94s`，直接输出符合 JSON Schema 的 `structured_output`，并自动包含 token 统计与耗时元数据。
  - 支持 `--add-dir <dir>` 将本地图片目录注入上下文，便于 Agent 原生读取电路图、波形图和公式图片（多模态能力），**无需额外申请或支付独立大模型 API 费用**。

---

## 2. 木金网课助手公开自定义题库接口

木金网课助手（发布于 ScriptCat / 油猴平台，作者 `xiamo123`）沿用并兼容 **OCS 网课助手（OCSJS）** 的公开 `AnswererWrapper` 自定义题库配置规范。

### 2.1 接口配置规范 (`Array<AnswererWrapper>`)
木金/OCS 在「题库配置」面板中支持用户粘贴 JSON 数组来添加外部或本地 HTTP 题库：
- `name`: 题库名称
- `homepage`: 题库主页（如 `http://127.0.0.1:8765`）
- `url`: 查询接口地址（如 `http://127.0.0.1:8765/api/mujin/search`）
- `method`: `"get"` 或 `"post"`
- `type`: `"GM_xmlhttpRequest"`（推荐，借助 ScriptCat 管理器处理跨域，需放行 `127.0.0.1`）或 `"fetch"`
- `contentType`: `"json"`
- `data`: 支持占位符模板：
  - `${title}`：题干文本
  - `${options}`：选项文本（通常以换行符分隔）
  - `${type}`：题型标识（`single` / `multiple` / `judgement` / `completion` 等）
- `handler`: 字符串形式的 JS 解析函数，将服务端 JSON 响应映射为 `[question, answer]` 或 `[[question, answer]]`；未命中返回 `undefined`。
  - **关键约定**：多选题答案必须使用 `#` 拼接为字符串（例如 `"选项A文本#选项B文本"` 或 `"A#B"`），不可直接返回 JS 数组。

### 2.2 合规边界
- 仅提供本地 HTTP 题库查询与题目辅助分析能力，供用户在允许使用辅助工具的练习/复习场景中使用。
- **严禁**自动提交计分作业/考试，**严禁**绕过平台登录、验证码、学习时长校验或考试监控。

---

## 3. 超星学习通练习页面 DOM 结构调研

基于公开文档与开源导出工具分析，超星学习通作业与章节测验页面（用户已登录且有权访问的页面）常见 DOM 结构特征如下：

| 区域 | 常见 CSS 选择器 / 属性 | 备注 |
| :--- | :--- | :--- |
| 题目容器 | `.questionLi`, `.TiMu`, `.newTiMu`, `.singleQuesId` | 容器属性常见 `data` (题目 ID)、`typename` / `type` |
| 题型标签 | `.newZy_TItle .colorShallow`, `.Zy_TItle .type`, `input[name^="answertype"]` | 如 `【单选题】`、`(多选题)`、`answertype=0/1/2/3` |
| 题干内容 | `.mark_name`, `.Zy_TItle .clearfix`, `.Zy_TItle > div` | 可能包含文本、`<p>`、`<img>`、MathJax/KaTeX 节点 |
| 选项列表 | `.mark_letter li`, `.stem_answer .answer_p`, `.Zy_ulTop li` | 选项前缀多为 `A.`、`B.`、`A、` 或 `<span>A</span>` |
| 数学公式 | `.MathJax`, `script[type^="math/tex"]`, `.katex`, `math` (MathML), `img[data-latex]` / `img.formula` | 需同时保留原始 LaTeX、MathML 文本及公式图片 `src`/`alt` |
| 图片附件 | 题干与选项内的 `img[src]` | 通信工程课程高频出现电路图、频谱图、框图、公式图片 |
| 已有解析/参考答案（复习页） | `.mark_answer .rightAnswerContent`, `.Py_answer`, `.analysis` | 已批阅练习页可直接作为本地知识库历史习题来源 |

> **关于字体混淆 (`font-cxsecret`) 的合规处理**：本项目不实现针对受保护考试页面的反爬/绕过逻辑；仅对用户有权访问的普通练习页面进行结构化 DOM 提取，并在页面文本异常或含公式/图片时保留原始内容、截图/图片附件并交由人工复核或 Agent 结合视觉解析。

---

## 4. 开源方案对比与许可证审查

| 项目 / 工具 | 定位 | 许可证 | 维护状态 | 主要依赖 | 优势 | 局限性与合规风险 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **ocsjs/ocsjs** | 网课助手与 `AnswererWrapper` 规范 | **MIT** | 活跃 | Node.js / TypeScript | 公开标准题库协议，与木金高度兼容 | 本身是浏览器脚本，不含本地 RAG 或 AGY 批处理 |
| **itihey/tikuAdapter** | 本地/远程题库聚合转发服务 | **MIT** | 维护中 | Go | 轻量、支持多题库源聚合与缓存 | 偏题库路由，缺乏面向通信工程的教材 RAG、多模态与 AGY CLI 集成 |
| **suyu-ops/chaoxing-question-exporter** | 学习通试卷导出油猴脚本 | **GPL-3.0** | 较活跃 | 浏览器 Userscript | 支持导出 JSON/MD/DOCX | **GPL-3.0 强传染性**，不可直接拷贝代码进 MIT/私有模块；包含字体解密逻辑 |
| **chenhuilin2/chaoxing-work-export** | 学习通作业导出脚本 | **GPL-3.0** | 一般 | 浏览器 Userscript | DOM 提取简洁 | **GPL-3.0**，仅负责静态导出，无 Agent 解题与本地题库 API |
| **Guo-Chenxu/ocs-tiku** | OCS 本地 LLM 答题后端 | **无明确 LICENSE** | 一般 | Python / Flask / OpenAI SDK | 实现简单 | **无许可证（默认保留所有权利）**，不可直接复用代码；需独立付费 LLM API |
| **Zephyr-Lyu/OCSLLMAnswerer** | OCS + OpenAI/DeepSeek 后端 | **无明确 LICENSE** | 一般 | Python / Flask | 接口简洁 | **无许可证**；无本地知识库、无批量调度与评测框架 |

### 许可证与复用策略决策
1. **严格遵守开源许可**：不拷贝任何 GPL-3.0 或无明确 LICENSE 仓库的源码。
2. **仅对接公开协议**：基于木金/OCS 公开的 `AnswererWrapper` JSON 配置规范，从零编写清晰、模块化、无许可证冲突的 Python 后端与只读采集 Userscript。

---

## 5. Agent 通信方式对比

| 方案 | 成本 | 结构化输出 | 多模态支持 | 实现复杂度 | 结论 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **AGY CLI (`agy -p --output-format json --json-schema`)** | **零额外 API 费用**（复用本机已登录 AGY） | 原生 JSON Schema 强制校验 | 支持 `--add-dir` 读取本地图片/电路图 | 低（标准子进程调用） | **首选主后端**；通过批量打包（5-10 题/批）摊薄单次 ~8.5k token 与 ~5s 启动开销 |
| **Antigravity Python SDK (`google-antigravity`)** | 零额外 API 费用 | 需自行约束 JSON | 支持 | 中（需额外安装 SDK 与独立运行时 wheel） | 备选方案，若 CLI 不足时可升级 |
| **独立大模型 API (OpenAI / Gemini API)** | 需单独付费与管理 API Key | 支持 | 视模型而定 | 低 | 作为可选插件后端保留（仅从环境变量读取 Key） |

---

## 6. 浏览器采集与自动化方案对比

| 方案 | 适用场景 | 优点 | 缺点 / 风险 | 结论 |
| :--- | :--- | :--- | :--- | :--- |
| **只读 ScriptCat 采集脚本 + 本地 HTTP 接收** | 用户日常在已登录浏览器中手动触发采集练习页 | 零额外登录、不触碰 Cookie/密码、不触发自动化检测、一键推送到 `127.0.0.1` | 需用户点击「采集本页题目」按钮 | **首选生产采集方式** |
| **离线 HTML 导入 (`mooc-agent ingest`)** | 用户保存练习网页（Cmd+S）或本地模拟页测试 | 完全离线可复现、易做单元测试与回归 | 需手动保存 HTML | **核心解析与测试入口** |
| **Playwright / Chrome DevTools MCP** | 端到端集成测试（本地模拟页面） | 真实浏览器渲染 DOM 验证 | 若直接驱动线上学习通易涉登录态托管与风控 | **用于本地模拟页集成测试，不用于线上自动登录/刷课** |

---

## 7. 多模态题目（公式、图片、电路图）处理方案

通信工程课程包含大量公式（香农公式、奈奎斯特准则、傅里叶变换、误码率公式、分贝换算）以及图片（滤波器电路、AM/FM 调制解调框图、星座图、眼图）：
1. **公式保真**：
   - DOM 提取阶段优先抽取 `<script type="math/tex">`、`data-latex`、`alt` 属性及 MathML 内容，并标准化为 `$...$` 形式。
   - 若公式以图片呈现（如 `formula.png`），同时保留 `alt` 文本和本地图片路径。
2. **图片本地化与去重**：
   - 采集端支持抓取图片 URL 或 data-URI，保存到 `data/assets/` 并记录 SHA-256 哈希。
3. **Agent 多模态分析**：
   - 对包含本地图片文件的题目，调用 `agy` 时通过 `--add-dir <assets_dir>` 授权其只读读取指定图片路径，并在 Prompt 中明确提供绝对路径与题干上下文，使其能直接看图读数、分析电路/频谱图并给出推导过程。

---

## 8. 最终 MVP 架构选择

采用 **Python 3.12 + FastAPI + SQLite + AGY CLI 批处理 + 本地混合检索 KB + 只读 ScriptCat 采集脚本** 的最小可行方案：
- **单进程本地服务**（仅监听 `127.0.0.1:8765`），零外部数据库依赖（SQLite WAL 模式）。
- **核心流水线**：`采集 (HTML/Userscript) -> 标准化与去重入库 -> 本地 KB 检索证据 -> AGY CLI 批量结构化求解 (含断点续传) -> 人工预览/校验 -> 导出 / 木金自定义题库接口查询`。
- **防错与高匹配设计**：答案存储同时保存「规范化答案文本」「选项内容列表」「原选项字母」「公式/数值等价形式」，在木金查询时通过**选项内容语义/规范化匹配**自动适配选项顺序打乱，彻底避免仅靠 `A/B/C/D` 字母错配的问题。
