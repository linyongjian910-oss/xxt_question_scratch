# 交付说明与后续工作 (HANDOFF.md)

## 1. 需用户手动完成的授权与接入步骤（集中清单）

以下操作涉及浏览器登录态与扩展权限，按安全原则未自动代操作，首次投入日常学习时仅需手动完成一次：

1. **安装只读采集脚本（ScriptCat）**：
   - 打开浏览器 ScriptCat 管理面板 → 新建脚本 → 粘贴 [`userscript/xxt_practice_collector.user.js`](userscript/xxt_practice_collector.user.js) → 保存启用。
   - 首次点击「采集本页练习题 → 本地题库」时，若 ScriptCat 弹出跨域提示，请允许访问 `127.0.0.1`。
2. **在木金网课助手中导入本地题库配置**：
   - 运行 `./start.sh` 启动服务。
   - 打开 `http://127.0.0.1:8765/`，点击 **「复制配置 JSON」**。
   - 在超星练习页面打开 **木金网课助手 → 题库配置**，粘贴 JSON 并保存；在 ScriptCat 中允许木金脚本访问 `127.0.0.1`（或将 `@connect` 设为宽松模式）。
3. **导入你的通信工程课程资料**：
   - 将本学期教材 PDF、老师发的 PPTX、复习笔记 Markdown 放入 `data/kb/` 目录，运行 `.venv/bin/mooc-agent kb-index`（或在 Web 面板点击「重建知识库索引」）。
4. **AGY CLI 登录状态确认**：
   - 本机 `/Applications/Gemini.app/Contents/Helpers/agy` 当前已登录且实测可用；若未来登录态过期，仅需在终端执行一次 `agy` 按提示重新登录即可。

---

## 2. 当前限制与已知边界

1. **受保护页面与字体混淆 (`font-cxsecret`)**：
   - 按合规原则，本项目**不实现**反字体加密破解，也不针对计分考试页面做自动采集或自动提交。
   - 若某些学习通作业页面启用了字体混淆，采集的文本可能出现乱码；建议优先从已开放复习的普通练习页、导出讲义/PDF 录入，或在 Web 审核面板人工修正。
2. **需要登录鉴权的远程图片 URL**：
   - 离线 HTML 中的本地相对路径图片与 `data:` URI 图片会自动本地化并支持 AGY 多模态读图。
   - 若超星页面中的图片 URL 带有防盗链或需要登录 Cookie 才能下载，本地服务**不会**也**不应**索取你的学习通 Cookie 去拉取；解决办法是在浏览器中 `Cmd+S` 保存「网页，全部」再通过 `mooc-agent ingest` 导入，或后续扩展采集脚本在浏览器端将已渲染 `<img>` 通过 Canvas 转为 `data:image/png;base64` 发送给本地服务。
3. **扫描版 PDF 教材**：
   - 当前 `pypdf` 仅提取含文本层的 PDF；纯图片扫描版 PDF 教材暂无内置 OCR。
4. **语义向量检索**：
   - 本地知识库当前使用中英混合 BM25（ASCII 词 + 中文双字 Bigram），零模型下载、毫秒级响应且对通信工程专有名词（香农、奈奎斯特、OFDM、PCM、dB 等）召回极佳；但对高度口语化的跨表述同义词召回弱于稠密向量 Embedding。

---

## 3. 建议的后续优化方向（按性价比排序）

1. **Userscript 浏览器端图片内联（高优先级）**：在 `xxt_practice_collector.user.js` 中对同源/已加载的题目 `<img>` 通过 `<canvas>` 转为 base64 data-URI 随题目发给本地服务，彻底解决超星远程图片鉴权下载问题，且无需传递 Cookie。
2. **学习通真实 DOM 样本回流微调**：当你首次在真实通信工程课程练习页采集后，若遇到新的 DOM 变体（如 `iframe` 嵌套、`work_do` 新版结构），可将脱敏后的 HTML 片段追加至 `eval/fixtures/` 并运行回归测试。
3. **Web 审核面板增强**：增加按课程/章节/题型筛选、仅看 `needs_attention` 题目、批量导出错题复习本（Anki CSV 格式）。
4. **本地可选 Embedding 混合检索**：当 `data/kb/` 文档超过数千页时，可叠加轻量本地向量检索与 BM25 做 RRF 融合。
5. **模型路由策略**：支持在配置中为计算题/多模态题自动路由 `gemini-3.8-flash-medium` 或 `gemini-4-neon-high`，为常规客观题使用 `gemini-3.8-flash-low`，进一步兼顾复杂微积分/信号与系统推导的精度与速度。
