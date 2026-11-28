# 自主迭代实验记录 (EXPERIMENTS.md)

遵循 `Hypothesis -> Implementation -> Evaluation -> Failure Analysis -> Improvement` 循环，使用 Git 管理每次迭代，**严禁删除困难测试样本、修改参考答案或降低评估标准**。

---

## 迭代总览对比表

| 版本 / 迭代 | Git Commit | 评估模式 & 模型 | 提取完整率 | 题型准确率 | 答案正确率 | 答案匹配率 | 缓存命中率 | 异常恢复率 | 批处理耗时 | Pytest 通过 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline v0.1.0** | `505d7d5` | `agy` (`flash-medium`) | 96.77% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 210.00 s | 9/10 ❌ |
| **Iter 1** | `22006af` | `mock` | **100.0%** | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 0.014 s | **10/10 ✅** |
| **Iter 2** | `6b72374` | `mock` + 边界压力集 | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 0.014 s | **13/13 ✅** |
| **Iter 3** | `4679c97` | `agy` (`flash-medium`) | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | 100.0% | **81.05 s** (-61%) | **14/14 ✅** |
| **Iter 4 (Final)** | *(final)* | `agy` (`flash-low`) | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **15.51 s (-92.6%)** | **15/15 ✅** |

---

## 详细迭代记录

### Baseline v0.1.0 (`505d7d5`)
- **状态**：完成 Phase 1 MVP 与 Phase 2 Evaluation Harness（15 个原始模拟学习通 DOM 块，含通信工程单选、多选、判断、填空、计算、MathJax/KaTeX/公式图、真实 PNG 电路/频谱图、重复题、不完整题与故障注入集）。
- **实测发现的问题（Failure Analysis）**：
  1. **安全测试失败 (`test_logging_filter_redacts_records`)**：`RedactingFilter` 在 `%` 格式化前处理 `record.msg`，且未覆盖裸 `token=` 字段，导致带 `%s` 参数的日志泄露 `secret_tok_999`。
  2. **提取完整率未达 100% (`96.77%`)**：`extractor.py` 先替换 `[data-latex]` 节点再扫描 `<img>`，导致 `<img data-latex="...">` 的图片资产丢失本地化；同时 `generate_fixtures.py` 未使用 raw string 导致 LaTeX 反斜杠出现 Python 转义警告。
  3. **全角标点失真**：`strip_option_prefix` 对整段选项执行 NFKC，把学习通 DOM 中的 `标准调幅（AM）` 改写为 `标准调幅(AM)`，存在木金精确文本匹配隐患。
  4. **真实 AGY CLI 耗时过高 (`210.00 s`)**：串行执行 4 个批次，且将已知不完整题也发送给 LLM 浪费 14 秒。

---

### Iteration 1 (`22006af`) — 日志脱敏修复、公式图资产保真与选项原文无损
- **Hypothesis**：
  1. 在 `RedactingFilter` 中先通过 `record.getMessage()` 渲染完整日志再执行脱敏并扩展 `token=` 规则，可修复日志泄露。
  2. 将 `extractor.py` 中 `<img>` 处理移至通用 `[data-latex]` 替换之前，可同时保留公式 LaTeX 与本地化图片文件，提取完整率升至 100%。
  3. 仅对选项前缀（`A.`/`Ａ．`）做 NFKC 匹配而不改写选项正文，可保证选项与学习通 DOM 逐字一致。
- **Implementation**：修改 `logging_utils.py`、`extractor.py`、`normalize.py`、`eval/generate_fixtures.py`。
- **Evaluation**：
  - `pytest`：`9/10` → **`10/10 PASSED`**。
  - `extraction_completeness_rate`：`0.9677` → **`1.0000`**。
  - 选项原文 `标准调幅（AM）`、全角逗号等完全保真。
- **决策**：保留改动并提交。

---

### Iteration 2 (`6b72374`) — 真实学习通分值标签、木金 `###` 选项分隔与同题干消歧
- **Hypothesis**：
  在真实学习通与木金场景中，新增 3 类高压边界场景（TDD 先写失败用例）：
  1. 题干含 `(单选题, 5.0分)` / `（5分）` / `【单选题 2.5分】` 导致去重/查题指纹不一致。
  2. 木金以 `###` 拼接选项时 `parse_options_input` 未拆分。
  3. 两道不同题目共享通用题干（如 `下列说法正确的是（ ）。`）时，`find_best_match` 仅按题型排序而误返回第一题答案。
  通过在 `normalize.py` 剥离分值后缀、支持 `###`/`||` 分隔符并在 `storage.py` 引入选项集合 Jaccard 重叠度加权消歧，可全部解决且不引入回归。
- **Implementation**：先在 `tests/test_edge_cases.py` 复现 3/3 失败，再最小化修改 `normalize.py` 与 `storage.py`。
- **Evaluation**：
  - `pytest`：`10/10` → **`13/13 PASSED`**（3 个新增边界用例全部转绿）。
  - `eval/run_eval.py --mode mock`：全部 7 项核心指标保持 **100%**。
- **决策**：保留改动并提交。

---

### Iteration 3 (`4679c97`) — 并行批处理、不完整题短路与 Node.js 木金 Handler 实测
- **Hypothesis**：
  1. 在 `BatchSolverService` 中对 `is_incomplete=True` 的题目直接走规则校验短路标记为 `needs_attention`（跳过无效 LLM 调用）。
  2. 将纯文本题与含本地图片的多模态题分桶打包（文本 6 题/批，多模态 3 题/批），使用 `ThreadPoolExecutor(max_workers=3)` 并行调用 `agy` CLI，配合线程锁保护 SQLite 检查点。
  3. 预期在保持 100% 真实 AGY 准确率的前提下，批处理耗时从 `210s` 降至 `< 90s`。
  4. 新增 `tests/test_mujin_js_compat.py` 使用本机 `node` 真实执行 `/api/mujin/config` 返回的 JS `handler` 字符串。
- **Implementation**：更新 `solver.py`、`config.py`、`server.py`、`cli.py`、`config.example.json`、`eval/run_eval.py`，新增 `tests/test_mujin_js_compat.py`。
- **Evaluation**：
  - `pytest`：**`14/14 PASSED`**（Node.js 实测单选、多选 `#` 拼接、未命中 `undefined` 全通过）。
  - 真实 AGY CLI (`gemini-3.8-flash-medium`)：
    - `batch_solve_seconds`：`210.002 s` → **`81.052 s`**（**2.59x 加速**）。
    - 全部 7 项核心指标均为 **`1.0000`**（含 2 张 PNG 电路图/频谱图真实读图计算）。
- **决策**：显著提速且零精度损失，保留改动并提交。

---

### Iteration 4 — 模型推理档位权衡实验 (`gemini-3.8-flash-low`) 与实机 TCP 集成测试
- **Hypothesis**：
  1. 在保留完整本地知识库证据与结构化 JSON Schema 的前提下，将默认批处理模型从 `gemini-3.8-flash-medium` 切换为 `gemini-3.8-flash-low`，可进一步将真实批处理延迟压缩至 `< 30s`；若准确率低于 100% 则立即回滚至 `medium`。
  2. 新增 `tests/test_live_server.py` 启动真实 `uvicorn` 子进程监听 `127.0.0.1` 临时端口，验证端到端真实 HTTP 协议链路。
- **Evaluation**：
  - 真实 AGY CLI (`gemini-3.8-flash-low`)：
    - `batch_solve_seconds`：`81.052 s` → **`15.51 s`**（相对 Baseline `210.00 s` 实现 **13.5x 总加速**，单题均摊约 `1.1s`！）。
    - **答案正确率保持 `100.0%` (12/12)**，包括香农公式计算、升余弦带宽计算、RC 低通滤波器电路图读数计算 (`1 kHz`) 与 AM 频谱图读数计算 (`10 kHz`)。
    - 全部 7 项核心指标均为 **`1.0000`**。
  - `pytest`：**`15/15 PASSED`**（含真实 localhost HTTP 服务器端到端验证）。
- **提前终止条件达成**：在初始 10 轮迭代预算内，第 4 轮已实现全部关键测试 15/15 通过、真实 AGY CLI 全套 7 项评估指标 100% 达标、批处理耗时优化 13.5 倍，按规则提前终止迭代并进入 Phase 4 交付。
