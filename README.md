# Autonomous MOOC Learning Agent

面向超星学习通练习场景（重点覆盖通信工程等理工专业课程）的本地自主学习辅助系统。支持从用户有权访问的练习页采集题目（保留题干、选项、题型、数学公式与图片）、本地去重与缓存、结合课程教材/PPT/PDF/历史习题构建本地知识库、直接调用本机 **AGY CLI (`agy`)** 实现零额外大模型 API 成本的批量结构化解析（含电路图/频谱图等多模态读图），并提供与 ScriptCat **木金网课助手** 公开自定义题库接口兼容的本地 HTTP 查询服务与 Web 审核面板。

> **合规与安全声明**
> - 仅适用于用户有权访问的非计分练习、复习与知识整理场景。
> - **不绕过**任何平台访问控制、登录验证、验证码、考试监控或学习时长验证；**不自动提交**计分作业与考试。
> - 本地服务默认且强制仅监听 `127.0.0.1`（`localhost`），禁止暴露至局域网/公网。
> - 不得在代码仓库、`config.json`、日志或模型上下文中写入账号密码、Cookie、Token 或 API Key；日志系统内置敏感信息自动脱敏。

---

## 1. 一键安装与启动

```bash
# 1. 一键安装虚拟环境、依赖并执行环境自检与测试
chmod +x install.sh start.sh
./install.sh

# 2. 启动仅监听 localhost 的本地服务（默认 http://127.0.0.1:8765）
./start.sh
```

启动后访问本地审核面板：**`http://127.0.0.1:8765/`**

---

## 2. 核心功能与使用流程

### 2.1 导入本地课程教材 / PPT / PDF（知识库）
将课程教材（`.pdf`）、课件（`.pptx`）、笔记（`.md` / `.txt`）或历史习题（`.json`）放入 `data/kb/` 目录，然后执行：

```bash
.venv/bin/mooc-agent kb-index
```
或在 Web 面板点击 **「重建知识库索引」**。

### 2.2 采集练习页面题目（两种方式）

- **方式 A（推荐）：ScriptCat 只读采集脚本**
  1. 在浏览器 ScriptCat 插件中新建脚本，粘贴 [`userscript/xxt_practice_collector.user.js`](userscript/xxt_practice_collector.user.js) 并启用。
  2. 打开用户已登录且有权访问的超星学习通练习页，手动点击右下角 **「采集本页练习题 → 本地题库」** 按钮（该脚本为纯只读采集，不发送 Cookie，不自动点击提交）。
- **方式 B：离线网页 HTML 导入**
  1. 在浏览器中将练习页另存为本地 HTML（`Cmd+S`）。
  2. 运行命令行导入：
     ```bash
     .venv/bin/mooc-agent ingest /path/to/practice.html --course "通信原理" --chapter "第3章"
     ```

### 2.3 使用 AGY CLI 批量解析题目（零额外 API 费用）

系统默认自动探测本机 `agy`（包括 `PATH` 与 `/Applications/Gemini.app/Contents/Helpers/agy`），并行分批求解未答题并自动写入 SQLite 检查点（支持断点续传）：

```bash
# 批量求解所有未答题目（默认 gemini-3.8-flash-low，6题/批，3路并行）
.venv/bin/mooc-agent solve

# 针对超高难度推导题，可临时切换更强推理模型
.venv/bin/mooc-agent solve --model gemini-3.8-flash-medium

# 若任务中断，使用相同的 job_id 断点续传
.venv/bin/mooc-agent solve --job-id job_xxxxxxxxxxxx
```

> 可选备选后端：若需改用外部 OpenAI 兼容接口，请仅通过环境变量提供凭据（**切勿写入 `config.json`**）：
> ```bash
> export OPENAI_API_KEY="sk-..."
> export OPENAI_BASE_URL="https://api.openai.com/v1"
> .venv/bin/mooc-agent solve --backend openai
> ```

### 2.4 预览、审核与导出

- 打开 **`http://127.0.0.1:8765/`** 查看每道题的答案、推导解析、知识库依据与置信度，可人工修正并点击 **「确认/保存」**（自动刷新对应查询缓存）。
- 命令行或 Web 导出：
  ```bash
  .venv/bin/mooc-agent export --format markdown -o review_notes.md
  .venv/bin/mooc-agent export --format json -o bank.json
  .venv/bin/mooc-agent export --format csv -o bank.csv
  ```

### 2.5 对接木金网课助手（自定义题库）

1. 确保本地服务运行中（`./start.sh`）。
2. 在 Web 面板点击 **「复制配置 JSON」**，或执行 `.venv/bin/mooc-agent export --format mujin` 获取 `AnswererWrapper` 配置：
   ```json
   [
     {
       "name": "本地通信工程AI题库 (MOOC Agent)",
       "homepage": "http://127.0.0.1:8765",
       "url": "http://127.0.0.1:8765/api/mujin/search",
       "method": "post",
       "type": "GM_xmlhttpRequest",
       "contentType": "json",
       "headers": {
         "Content-Type": "application/json"
       },
       "data": {
         "title": "${title}",
         "options": "${options}",
         "type": "${type}"
       },
       "handler": "return (res) => res && res.code === 1 && res.answer ? [res.question, res.answer] : undefined"
     }
   ]
   ```
3. 在 ScriptCat 中打开 **木金网课助手 → 全局设置 / 题库配置**，粘贴上述 JSON 并保存；在 ScriptCat 跨域设置中放行 `127.0.0.1`。
4. **乱序选项适配**：后端保存规范化选项文本而非单一字母，木金查询时会根据当前页面传入的 `${options}` 动态匹配并返回对应选项文本（多选题自动以 `#` 拼接）。

---

## 3. 命令行速查与测试

```bash
# 环境与 AGY CLI 健康检查
.venv/bin/mooc-agent doctor

# 运行全部单元测试、安全测试、Node.js handler 兼容测试与实时 localhost 集成测试
.venv/bin/pytest -v

# 运行自动化评估框架（离线 mock 模式 / 真实 AGY CLI 多模态模式）
.venv/bin/python eval/run_eval.py --mode mock
.venv/bin/python eval/run_eval.py --mode agy --model gemini-3.8-flash-low
```

---

## 4. 项目文档导航

- [`RESEARCH.md`](RESEARCH.md)：Phase 0 技术调研、开源方案许可证对比与架构决策。
- [`EVALUATION.md`](EVALUATION.md)：评估框架设计与最终实测指标报告。
- [`EXPERIMENTS.md`](EXPERIMENTS.md)：Phase 3 自主迭代实验记录（假设、改动、对比与结论）。
- [`AGENTS.md`](AGENTS.md)：项目长期维护规则、安全底线与测试门禁。
- [`HANDOFF.md`](HANDOFF.md)：需用户手动完成的授权步骤、当前局限与后续优化方向。
