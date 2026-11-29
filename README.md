# Autonomous MOOC Learning Agent (`xxt_question_scratch`)

面向超星学习通练习与复习场景（重点面向通信工程、单片机、数字电路等理工专业课程）的本地自主学习辅助系统。

- **零额外大模型 API 费用**：默认直接调用本机已登录的 **AGY CLI (`agy`)**，并行批处理解题，支持多模态直接看电路图、逻辑门图、波形图与公式图片（也保留可选 OpenAI 兼容环境变量后端）。
- **无缝对接木金网课助手 / OCS**：提供本地 `http://127.0.0.1:8765/api/mujin/search` 接口，兼容 JSON 与表单 POST/GET、乱序选项内容匹配、多选 `#` 拼接、同题干选项重叠消歧、查询缓存及**未命中时自动现场调用 AGY 求解入库**。
- **内置本地知识库 (RAG)**：支持课程教材/讲义（`.pdf`、`.pptx`、`.md`、`.txt`、历史习题 `.json`）分块索引与中英混合 BM25 检索，求解时附带教材依据。
- **跨平台一键部署**：原生支持 **macOS** 与 **Windows**，并内置初始题库 [`question_bank/mcu_comm_bank.json`](question_bank/mcu_comm_bank.json)（已收录 35 道单片机 / 数字电路 / 计组已解析习题，安装时自动导入）。

> **合规与安全声明**
> - 本项目仅用于用户在有权访问的非计分练习、复习与个人题库整理场景。
> - **严禁**用于绕过平台访问控制、登录校验、验证码、考试防切屏监控或学习时长验证；**不提供**任何自动提交计分作业或考试的功能。
> - 本地服务强制仅监听 `127.0.0.1`（`localhost`），不对外网开放；不读取或传输浏览器 Cookie；日志内置敏感信息自动脱敏。

---

## 一、环境准备（macOS & Windows 通用）

1. **Python 3.11+**（推荐 **Python 3.12**）或安装 [`uv`](https://docs.astral.sh/uv/)（安装 `uv` 后会自动管理 Python 3.12 虚拟环境，最省心）。
2. **本机已安装并登录 Antigravity CLI (`agy`)**（用于零额外 API 成本的本地模型推理）。
   - macOS：系统会自动探测 `PATH` 及 `/Applications/Gemini.app/Contents/Helpers/agy` 等路径。
   - Windows：系统会自动探测 `PATH`（`agy.exe` / `agy.cmd`）及 `%LOCALAPPDATA%\Programs\...`、`%USERPROFILE%\.gemini\antigravity\bin\`；若安装在自定义位置，可在 `config.json` 中填写 `"agy_bin"` 或设置环境变量 `MOOC_AGENT_AGY_BIN`。
3. 浏览器已安装 **ScriptCat（脚本猫）** 及 **木金网课助手**。

---

## 二、一键安装与启动

### 方式 A：macOS

打开「终端（Terminal）」，执行：

```bash
git clone https://github.com/linyongjian910-oss/xxt_question_scratch.git
cd xxt_question_scratch

# 1. 一键安装虚拟环境、依赖、导入内置初始题库并自检
chmod +x install.sh start.sh
./install.sh

# 2. 启动本地服务（使用期间保持该终端窗口开启）
./start.sh
```

### 方式 B：Windows

打开 **PowerShell**（或 Git Bash），执行：

```powershell
git clone https://github.com/linyongjian910-oss/xxt_question_scratch.git
cd xxt_question_scratch

# 1. 一键安装虚拟环境、依赖、导入内置初始题库并自检
powershell -ExecutionPolicy Bypass -File .\install.ps1

# 2. 启动本地服务（使用期间保持该窗口开启）
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

> **Windows 双击快捷方式**：克隆项目后，也可以直接双击根目录下的 `install.bat` 完成安装，之后每次双击 `start.bat` 启动服务。

启动成功后，浏览器访问本地审核与管理面板：**`http://127.0.0.1:8765/`**。

---

## 三、接入木金网课助手与只读采集脚本（首次配置一次）

### 1. 在木金网课助手中接入本地题库
1. 启动服务后，打开 **`http://127.0.0.1:8765/`**，点击 **「复制配置 JSON」**（或使用下方配置）：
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
2. 在超星页面打开 **木金网课助手 → 全局设置 / 题库配置**，将 JSON 粘贴到自定义题库列表（建议放在最前面）并保存。
3. 在 ScriptCat 中放行对 `127.0.0.1` 的跨域访问权限（弹窗点「总是允许」，或在 ScriptCat 设置中放行本地地址）。

### 2. 安装只读练习采集脚本（支持跨子域嵌套 iframe + 自动内联电路图）
1. 在 ScriptCat 管理面板点击 **「新建脚本」**，清空默认内容。
2. 复制 [`userscript/xxt_practice_collector.user.js`](userscript/xxt_practice_collector.user.js) 全部代码粘贴进去，保存并启用。
   > 若你们学校的学习通使用独立域名（非 `chaoxing.com`），请在脚本头部额外添加一行 `// @match *://你的学校域名/*`。

---

## 四、日常使用方式

### 1. 直接查题（免手动采集）
开启 `./start.sh`（macOS）或 `.\start.ps1`（Windows）后，在允许使用辅助工具的练习页直接使用木金查题：
- 本地库已有题目：**1~2 ms** 直接命中缓存（选项乱序自动按内容匹配）。
- 本地库尚未收录的题目：默认开启 `allow_live_solve_on_search: true`，后端会自动调用本机 AGY 现场求解、写入本地 SQLite 题库并返回答案；下次再遇同一题直接毫秒命中。

### 2. 复杂电路图 / 波形图题（一键自动抓图 + 高精度视觉求解）
- 点击页面右下角蓝色按钮 **「采集本页+自动解图 → 本地题库」**。
- 脚本会在浏览器内自动将题目中的电路图/逻辑门图/波形图转为 base64（不发送 Cookie），发送给本地服务后自动在后台并行求解：
  - 纯文字题自动路由高速模型 `agy_model`（默认 `gemini-3.8-flash-low`）；
  - 含电路图/图片的题目自动路由高精度视觉模型 `agy_vision_model`（默认 `gemini-3.8-flash-medium`，复杂模电/数电电路可在 `config.json` 中调为 `gemini-4-neon-high`）。

### 3. 导入本地课程教材 / PPT / 笔记（知识库增强）
把你的 `.pdf`、`.pptx`、`.md`、`.txt` 课程资料放入 `data/kb/` 目录，然后在 `http://127.0.0.1:8765/` 点击 **「重建知识库索引」**，或运行：
- macOS：`.venv/bin/mooc-agent kb-index`
- Windows：`.\.venv\Scripts\mooc-agent.exe kb-index`

### 4. 导入 / 导出题库与复习笔记
本仓库已内置初始题库：
- [`question_bank/mcu_comm_bank.json`](question_bank/mcu_comm_bank.json)（可直接导入本地数据库）
- [`question_bank/mcu_comm_bank.md`](question_bank/mcu_comm_bank.md)（可直接阅读复习的 Markdown 版）

手动导入/导出命令：
```bash
# macOS（Windows 将 .venv/bin/mooc-agent 替换为 .\.venv\Scripts\mooc-agent.exe）
.venv/bin/mooc-agent import-bank question_bank/mcu_comm_bank.json
.venv/bin/mooc-agent export --format markdown -o review_notes.md
.venv/bin/mooc-agent export --format json -o question_bank/my_bank.json
.venv/bin/mooc-agent export --format csv -o my_bank.csv
```

---

## 五、常用配置项 (`config.json`)

首次安装会由 [`config.example.json`](config.example.json) 生成本地 `config.json`（已被 `.gitignore` 忽略，切勿写入任何密钥）：

| 字段 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `host` / `port` | `127.0.0.1` / `8765` | 强制仅允许本地回环地址 |
| `solver_backend` | `"agy"` | 主后端 `agy`；可选 `openai`（需通过环境变量 `OPENAI_API_KEY` 提供） |
| `agy_bin` | `""` | 留空自动探测；Windows/macOS 若未自动找到可填绝对路径 |
| `agy_model` | `"gemini-3.8-flash-low"` | 纯文本题默认模型（快且省额度） |
| `agy_vision_model` | `"gemini-3.8-flash-medium"` | 带电路图/波形图题自动路由的视觉模型 |
| `agy_batch_size` / `agy_max_concurrency` | `6` / `3` | 批处理每批题数与并行度 |
| `allow_live_solve_on_search` | `true` | 木金查题未命中本地库时自动现场调用 AGY 求解 |

---

## 六、测试与评估命令

```bash
# macOS（Windows 将 .venv/bin/ 替换为 .\.venv\Scripts\）
.venv/bin/mooc-agent doctor                        # 检查环境与 AGY 探测状态
.venv/bin/pytest -v                                # 单元、安全、Node.js handler 与实时 HTTP 测试
.venv/bin/python eval/run_eval.py --mode mock      # 离线全链路评估
.venv/bin/python eval/run_eval.py --mode agy       # 真实 AGY CLI 多模态全链路评估
```

---

## 七、常见问题排查

1. **Windows 提示「无法加载文件 install.ps1，因为在此系统上禁止运行脚本」**：
   请使用 `powershell -ExecutionPolicy Bypass -File .\install.ps1` 或直接双击 `install.bat` / `start.bat`。
2. **`mooc-agent doctor` 显示 `agy_ready: false`**：
   请确认本机已安装并登录 `agy` CLI（在终端运行 `agy --version` 测试），或将 `agy` 的绝对路径填入 `config.json` 的 `"agy_bin"` 字段。
3. **木金搜题时终端没有任何日志**：
   检查 `./start.sh` / `start.bat` 是否在运行，并检查 ScriptCat 是否已允许访问 `127.0.0.1`。

---

## 项目文档索引

- [`RESEARCH.md`](RESEARCH.md)：技术调研、开源方案许可证审查与架构决策
- [`EVALUATION.md`](EVALUATION.md)：评估框架与最终实测指标（真实 AGY CLI 全指标 100%）
- [`EXPERIMENTS.md`](EXPERIMENTS.md)：自主迭代实验记录（批处理耗时 210s → 15.5s）
- [`AGENTS.md`](AGENTS.md)：项目长期维护规则、安全底线与测试门禁
- [`HANDOFF.md`](HANDOFF.md)：使用限制与后续可扩展方向
