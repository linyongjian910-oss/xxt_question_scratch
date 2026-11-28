# 最终评估报告 (EVALUATION.md)

> 评估日期：2026-11-29  
> 测试基准：`eval/dataset.json`（通信工程专业《通信原理》独立可信参考集，15 个原始模拟学习通 DOM 块 / 14 道去重后独立题目 + 4 道乱序复测页题目 + 4 项故障注入恢复场景）

---

## 1. 核心评估指标汇总（真实 AGY CLI 端到端实测）

| 评估指标 | 目标 | 真实 AGY CLI (`gemini-3.8-flash-low`) | 真实 AGY CLI (`gemini-3.8-flash-medium`) | 离线 Mock 模式 | 说明 |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **题目提取完整率** (`extraction_completeness_rate`) | ≥ 95% | **100.0%** | **100.0%** | **100.0%** | 15 块全提取、去重准确、公式与图片本地化完整 |
| **题型识别准确率** (`question_type_accuracy`) | ≥ 95% | **100.0%** | **100.0%** | **100.0%** | 单选/多选/判断/填空/计算全准确 |
| **不完整题检测率** (`incomplete_detection_accuracy`) | ≥ 95% | **100.0%** | **100.0%** | **100.0%** | 缺选项、空题干、损坏图片 100% 检出并短路标黄 |
| **答案正确率** (`answer_accuracy`) | ≥ 90% | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** | 含数学计算题及真实 PNG 电路图/频谱图读图 |
| **答案匹配准确率** (`answer_matching_accuracy`) | ≥ 95% | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** | 乱序选项、全角标点保真、多选 `#` 拼接 |
| **缓存命中率** (`cache_hit_rate`) | ≥ 95% | **100.0% (12/12)** | **100.0% (12/12)** | **100.0% (12/12)** | 重复查询直接命中 SQLite `query_cache` |
| **异常恢复能力** (`recovery_rate`) | 100% | **100.0% (4/4)** | **100.0% (4/4)** | **100.0% (4/4)** | 超时重试、畸形 JSON 重试、单题故障隔离、断点续传 |

---

## 2. 运行耗时指标

| 环节 | 实测耗时 (`gemini-3.8-flash-low`) | 备注 |
| :--- | :---: | :--- |
| HTML 提取 + 去重入库（15 题 + 图片本地化） | **135.95 ms** | ~9 ms/题 |
| 本地知识库全量索引（MD + PPTX + PDF 共 3 文件 7 分块） | **119.13 ms** | 含真实 `pypdf` 与 `python-pptx` 解析 |
| **AGY CLI 并行批量求解（14 题，含 2 张 PNG 多模态读图）** | **15.51 s** | 较 Baseline `210.00 s` 提速 **13.5x**，约 `1.1s/题` |
| 木金查题 API 延迟（冷查询 / 热缓存命中） | **2.65 ms / 1.70 ms** | 本地回环毫秒级响应 |

---

## 3. 十大必测场景覆盖矩阵

| # | 测试类别 | 对应样本 / 测试 | 实测结果 |
| :---: | :--- | :--- | :---: |
| 1 | 单选题 | `eval_q01` (PCM步骤), `eval_q02` (2PSK抗噪声) | ✅ 100% |
| 2 | 多选题 | `eval_q03` (相干解调), `eval_q04` (OFDM特性), 木金 `#` 拼接 + Node.js `handler` 实测 | ✅ 100% |
| 3 | 判断题 | `eval_q05` (DSB-SC包络检波→正确), `eval_q06` (香农无限带宽陷阱→错误) | ✅ 100% |
| 4 | 填空题 | `eval_q07` (PCM速率 64 kbps), `eval_q08` (多空汉明距离 `4#2`) | ✅ 100% |
| 5 | 数学计算题 | `eval_q09` (香农公式 `16 kbps`), `eval_q10` (升余弦滚降带宽 `1500 Hz`) | ✅ 100% |
| 6 | 带图片及公式的题目 | `eval_q09`(MathJax), `eval_q10`(KaTeX+`data-latex`), `eval_q11`(公式图+`rc_lowpass.png`→`1 kHz`), `eval_q12`(`am_spectrum.png`→`10 kHz`) | ✅ 100% |
| 7 | 选项顺序变化 | `mock_chaoxing_shuffled.html` 去重入库(0重复) + 全部选择题乱序选项木金查询 | ✅ 100% |
| 8 | 重复题目 | `eval_q13_dup`（题号、全角空格、标点与选项顺序全部不同）自动去重合并至 `eval_q01`；分值标签 `(单选题, 5.0分)` 一致性测试 | ✅ 100% |
| 9 | 不完整题目 | `eval_q14_incomplete`（缺选项）, `eval_q15_broken`（损坏图片+空题干）自动检出并标为 `needs_attention` | ✅ 100% |
| 10 | 网络及模型调用异常 | 连续 2 次超时重试恢复、畸形 JSON 重试恢复、批次内单题异常自动降级单题隔离、`job_id` 断点续传 | ✅ 100% |

---

## 4. 知识库与集成/安全验证结果

- **多格式本地知识库验证**：
  - `comm_principles_notes.md` (Markdown)：命中 ✅
  - `digital_comm_slides.pptx` (PowerPoint)：命中 ✅
  - `channel_coding_summary.pdf` (PDF)：命中 ✅
- **自动化测试套件 (`pytest -v`)**：**15/15 全部通过**，覆盖：
  - 本地回环强制校验（拒绝 `0.0.0.0` / 公网 IP）
  - 配置文件敏感字段拒绝加载
  - 日志敏感信息（Bearer Token、API Key、密码、超星 Cookie `UID`/`uf`/`vc3`/`_d`）自动脱敏
  - 只读 Userscript 合规性静态检查（无 `document.cookie`、无 `.submit(`）
  - 真实 Node.js 执行木金 `AnswererWrapper` `handler` 函数测试
  - 真实 `uvicorn` 子进程监听 `127.0.0.1` 端到端 HTTP 集成测试

---

## 5. 复现评估命令

```bash
# 1. 全量单元测试与安全/集成测试
.venv/bin/pytest -v

# 2. 离线快速评估（约 1 秒）
.venv/bin/python eval/run_eval.py --mode mock

# 3. 真实 AGY CLI 全链路评估（含多模态读图，约 16 秒）
.venv/bin/python eval/run_eval.py --mode agy --model gemini-3.8-flash-low
```
