# MVP 任务拆分

## 1. 第一阶段目标

先做一个可运行的最小闭环：

1. 输入 PDF。
2. 调用 ADE 解析为 Markdown 和 JSON。
3. 将 ADE 结果规范化为 Block。
4. 基于 Block/Markdown 建立 RAG 索引。
5. 支持用户对文档提问，并返回答案和引用。
6. 支持选定章节或页面进行上下文翻译。

这个阶段不急着做完整前端和译后 PDF 还原，重点验证解析质量、RAG 召回、翻译自然度和引用链路。

## 2. 推荐开发顺序

### 2.1 项目骨架

创建基础目录：

```text
app/
  api/
  core/
  models/
  parser/
  normalizer/
  indexer/
  translator/
  qa/
  storage/
data/
  raw/
  parsed/
  indexes/
  exports/
tests/
```

建议先使用本地文件存储和轻量向量库，减少工程复杂度。

### 2.2 数据模型

优先定义这些模型：

- `Document`
- `Block`
- `Chunk`
- `TranslationBlock`
- `QuestionAnswer`
- `Citation`

这些模型是后续解析、翻译和问答共享的基础，不建议让每个模块各自定义一套结构。

### 2.3 ADE 解析适配器

封装一个 `AdeParser`：

- 输入：PDF 文件路径。
- 输出：`parsed.md` 和 `parsed.json`。
- 失败时记录错误信息。
- 不在适配器内部做复杂业务逻辑，只负责调用 ADE 和保存原始结果。

### 2.4 规范化模块

封装一个 `DocumentNormalizer`：

- 读取 ADE JSON 和 Markdown。
- 生成统一 Block。
- 为每个 Block 添加 `block_id`、`page`、`type`、`text`、`bbox`、`section_path`、`reading_order`。
- 去除明显重复的页眉页脚。
- 保留表格、图片说明、公式等特殊区域。

### 2.5 RAG 索引模块

封装一个 `DocumentIndexer`：

- 按章节和段落分块。
- 每个 Chunk 绑定原始 `block_ids`。
- 写入向量库。
- 保存 chunk 元数据。

第一版可以先实现向量检索，后续再加关键词检索和 rerank。

### 2.6 问答模块

封装一个 `DocumentQAAgent`：

- 输入：`doc_id` 和用户问题。
- 查询相关 Chunk。
- 拼接回答上下文。
- 调用 Qwen3。
- 输出回答、引用位置和置信度提示。

回答生成时要约束模型：

- 只把文档中能支持的内容作为主要答案。
- 如果使用外部信息，必须单独说明。
- 找不到答案时明确说明没有直接依据。

### 2.7 翻译模块

封装一个 `DocumentTranslator`：

- 先生成文档摘要和术语表。
- 按 Block 或小窗口翻译。
- 翻译时提供相邻上下文、章节信息、术语表和保护规则。
- 再做一次译后校对。
- 输出区域级翻译 JSON 和双语 Markdown。

## 3. 第一版接口建议

```http
POST /documents
GET /documents/{doc_id}
GET /documents/{doc_id}/blocks
POST /documents/{doc_id}/index
POST /documents/{doc_id}/qa
POST /documents/{doc_id}/translate
GET /documents/{doc_id}/translations/{translation_id}
```

## 4. 第一版验收标准

### 解析

- 能解析至少 3 个不同版式的 PDF。
- 能看到每页的主要文本 Block。
- 标题、正文、表格、图片说明能大致区分。
- Block 能追踪到页码和区域。

### 问答

- 对文档摘要类问题能回答。
- 对具体事实类问题能定位引用。
- 对文档不存在的信息不会编造。
- 回答中能显示页码或 block_id。

### 翻译

- 同一术语在同一文档内保持一致。
- 数字、单位、公式、引用不被错误翻译。
- 中文表达自然，不只是逐句硬翻。
- 能输出区域级翻译结果，便于后续还原版面。

## 5. 建议暂缓的内容

以下能力有价值，但不建议第一阶段就做重：

- 完整前端工作台。
- 高保真译后 PDF 版面还原。
- 多用户权限系统。
- 大规模并发任务队列。
- 复杂外部网络搜索。
- 人工审校协同系统。

可以先把核心链路跑通，再逐步产品化。

## 6. 下一步可直接开始的任务

建议从代码层面先做三件事：

1. 搭建 FastAPI 项目骨架。
2. 定义 Pydantic 数据模型。
3. 做一个 ADE 解析结果的本地样例适配，即使暂时没有真实 ADE 调用，也先让 Markdown/JSON 到 Block 的链路跑起来。

这三件事完成后，问答和翻译都可以并行推进。
