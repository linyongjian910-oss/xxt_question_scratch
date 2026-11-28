# AGENTS.md — 项目长期维护规则

本文件定义了 Autonomous MOOC Learning Agent 仓库的长期工程约束、安全边界与迭代规范。任何后续协作者或自主 Agent 在修改本仓库时必须严格遵守。

## 1. 合规与安全底线（不可违背）

1. **严禁绕过平台保护机制**：
   - 不得编写绕过超星学习通登录鉴权、验证码（CAPTCHA）、考试防切屏监控、学习时长/视频进度校验或反爬字体混淆对抗的代码。
   - 不得实现自动提交计分作业、测验或考试的功能。
   - `userscript/xxt_practice_collector.user.js` 必须保持**只读、手动触发、仅发送题目结构到 localhost**，严禁读取或传输 `document.cookie`、认证 Token 或自动点击提交按钮。
2. **严格仅监听本地回环地址**：
   - `AppConfig.host` 强制白名单为 `{"127.0.0.1", "localhost", "::1"}`，禁止改为 `0.0.0.0` 或暴露到局域网/公网。
3. **凭据与隐私零泄露**：
   - 严禁将账号密码、Cookie、Session Token、API Key 写入代码、Git 历史、`config.json`、日志文件或模型上下文。
   - 如使用可选外部 API 后端，仅允许通过环境变量（如 `OPENAI_API_KEY`）读取；`load_config()` 必须继续拒绝含敏感字段的配置文件。
   - 所有新增日志必须通过 `mooc_agent` logger 输出，确保经过 `RedactingFilter` 自动脱敏。
4. **开源许可合规**：
   - 严禁拷贝 GPL-3.0 或无明确 LICENSE 仓库的源码进入本 MIT 许可项目。与木金网课助手/OCS 的对接仅通过公开的 `AnswererWrapper` JSON 配置协议完成。

## 2. 评估与迭代纪律

1. **禁止篡改评估基准**：
   - 严禁通过删除困难测试样本、放宽或修改 `eval/dataset.json` 中的可信参考答案、或降低判定标准来制造指标提升。
   - 允许在 `tests/` 中新增更严格的边界测试，但不得削弱既有测试断言。
2. **提交前必跑门禁**：
   - 每次改动代码后，必须运行：
     ```bash
     .venv/bin/pytest -v
     .venv/bin/python eval/run_eval.py --mode mock
     ```
   - 涉及 `solver.py`、Prompt 或多模态改动时，还必须运行真实 AGY CLI 评估：
     ```bash
     .venv/bin/python eval/run_eval.py --mode agy
     ```
3. **回滚原则**：
   - 遵循 `Hypothesis -> Implementation -> Evaluation -> Failure Analysis -> Improvement` 循环。若新改动导致任意核心指标下降或引入回归，立即回滚并记录原因至 `EXPERIMENTS.md`。

## 3. 代码结构与职责边界

- `src/mooc_agent/config.py`：配置加载、localhost 安全校验、`agy` 路径自动探测。
- `src/mooc_agent/logging_utils.py`：日志初始化与敏感信息正则脱敏。
- `src/mooc_agent/extractor.py`：学习通练习页 HTML 解析、公式与本地图片提取、不完整题检测。
- `src/mooc_agent/normalize.py`：题干/选项规范化、去重指纹（选项顺序无关）、相似度与选项重叠度计算。
- `src/mooc_agent/matcher.py`：答案规范化、乱序选项匹配、判断题归一化、木金 `#` 多选拼接格式。
- `src/mooc_agent/storage.py`：SQLite WAL 存储、去重、查询缓存、批处理断点续传、KB 分块存储。
- `src/mooc_agent/kb.py`：本地教材（MD/TXT/PDF/PPTX/历史习题 JSON）分块与中英混合 BM25 检索。
- `src/mooc_agent/solver.py`：AGY CLI 主求解后端、可选 OpenAI 兼容后端、Mock 测试后端、并行批处理与失败隔离。
- `src/mooc_agent/server.py`：FastAPI 本地服务、木金查询 API、内置审核 Web UI。
- `src/mooc_agent/exporter.py`：JSON / Markdown / CSV / 木金配置导出。
- `src/mooc_agent/cli.py`：`mooc-agent` 命令行入口。
