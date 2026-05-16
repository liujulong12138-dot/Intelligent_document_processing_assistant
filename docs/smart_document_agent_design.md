# 智能文档识别 Agent 项目设计文档

## 1. 项目目标

本项目面向 PDF 文档的智能解析、上下文翻译和理解性问答，目标是把静态 PDF 转换为可检索、可追踪、可解释的知识对象。

核心能力包括：

1. 文档翻译：对 PDF 中的英文内容进行上下文感知翻译，目标语言建议先配置为中文，同时保留后续扩展为其他语言的能力。翻译时需要结合全文上下文、术语一致性、外部知识和版面区域信息，避免逐句直译导致表达生硬。
2. 文档问答：用户可以围绕文档提出问题，系统基于文档内容、结构化解析结果和必要的外部信息进行回答，并尽量给出引用来源。

> 说明：需求中提到“将文档中的英文翻译成英文”，这里先按“英文翻译成中文”理解，并将 `target_language` 设计为可配置项。

## 2. 典型用户流程

### 2.1 文档翻译流程

1. 用户上传 PDF。
2. 系统使用 ADE 解析 PDF，得到 Markdown 和结构化 JSON。
3. 系统清洗解析结果，建立页面、段落、标题、表格、图片说明、脚注等区域 ID。
4. 系统生成文档级摘要、术语表、章节结构和领域判断。
5. 系统将 Markdown 和 JSON 写入向量库与结构化存储。
6. 翻译 Agent 先读取全文上下文，再按区域翻译。
7. 校对 Agent 检查术语一致性、上下文连贯性、数字/单位/公式/引用是否被误改。
8. 输出翻译结果，例如双语 Markdown、区域级翻译 JSON、后续可扩展为译后 PDF。

### 2.2 文档问答流程

1. 用户对已解析文档提问。
2. 系统识别问题意图，例如事实查询、总结归纳、对比分析、解释概念、定位证据。
3. 检索模块从向量库和结构化 JSON 中召回相关内容。
4. 如问题需要背景知识，外部信息检索模块补充领域资料，但必须区分“文档内信息”和“外部补充信息”。
5. Qwen3 生成回答。
6. 回答中尽量附带引用：页码、章节、区域 ID 或原文片段。

## 3. 总体架构

```mermaid
flowchart LR
    A["PDF 输入"] --> B["ADE 文档解析"]
    B --> C["解析结果规范化"]
    C --> D["文档结构存储"]
    C --> E["RAG 索引构建"]
    D --> F["翻译 Agent"]
    E --> F
    D --> G["问答 Agent"]
    E --> G
    H["外部知识检索"] --> F
    H --> G
    F --> I["翻译结果"]
    G --> J["理解性回答"]
```

建议先采用模块化单体架构，后续再拆成服务：

- `parser`：负责 ADE 调用、结果落盘和解析失败重试。
- `normalizer`：负责 Markdown/JSON 规范化、区域 ID、阅读顺序、表格和图片说明处理。
- `indexer`：负责分块、Embedding、向量库写入和结构化元数据写入。
- `translator`：负责全文理解、术语表、区域翻译和译后校对。
- `qa`：负责问题理解、检索、重排、回答生成和引用。
- `knowledge`：负责外部信息检索、缓存和可信来源管理。
- `storage`：负责文档、区域、索引、翻译版本和问答记录。

## 4. 数据设计

### 4.1 Document

```json
{
  "doc_id": "uuid",
  "filename": "paper.pdf",
  "language": "en",
  "target_language": "zh-CN",
  "status": "parsed | indexed | translated | failed",
  "created_at": "2026-05-12T00:00:00+08:00"
}
```

### 4.2 Block

ADE 的 JSON 建议规范化为统一 Block：

```json
{
  "block_id": "doc_001_p003_b015",
  "doc_id": "doc_001",
  "page": 3,
  "type": "title | paragraph | table | figure | caption | formula | footnote | header | footer",
  "text": "original text",
  "markdown": "markdown representation",
  "bbox": [72, 144, 520, 198],
  "section_path": ["Introduction", "Related Work"],
  "reading_order": 15,
  "source": "ade"
}
```

### 4.3 TranslationBlock

```json
{
  "translation_id": "uuid",
  "doc_id": "doc_001",
  "block_id": "doc_001_p003_b015",
  "source_text": "original text",
  "translated_text": "translated text",
  "glossary_terms": ["RAG", "layout analysis"],
  "quality_flags": ["needs_human_review"],
  "model": "qwen3",
  "created_at": "2026-05-12T00:00:00+08:00"
}
```

### 4.4 Chunk

RAG 分块不建议只按固定长度切分，应结合文档结构：

```json
{
  "chunk_id": "doc_001_chunk_008",
  "doc_id": "doc_001",
  "text": "chunk text",
  "block_ids": ["doc_001_p003_b015", "doc_001_p003_b016"],
  "page_range": [3, 4],
  "section_path": ["Introduction"],
  "chunk_type": "semantic_section",
  "embedding_model": "embedding-model-name"
}
```

## 5. 文档解析设计

ADE 输出的 Markdown 适合给大模型阅读，JSON 适合保留版面、页码、区域、表格等结构信息。两者不要二选一，而是同时使用：

- Markdown：用于全文摘要、章节理解、RAG 语义检索、问答上下文。
- JSON：用于区域级翻译、页面定位、引用溯源、表格处理和未来恢复版面。

解析后需要做规范化：

1. 统一 Block ID。
2. 去除重复页眉页脚。
3. 修正阅读顺序。
4. 表格转为 Markdown 表格，同时保留单元格 JSON。
5. 图片区域保留 caption 和 OCR 文本。
6. 公式、代码、数字、单位和引用设置不可随意翻译的保护策略。

## 6. 翻译 Agent 设计

翻译不要直接“逐块翻译”。推荐四阶段流水线。

### 6.1 全文理解

输入完整 Markdown 或章节级 Markdown，让模型产出：

- 文档主题和领域。
- 文档写作风格。
- 核心术语表。
- 缩写解释。
- 需要保留原文的专有名词、公式、变量、标准编号和引用。

### 6.2 术语表构建

术语表来源包括：

- 文档内部高频术语。
- 标题、摘要、关键词、图表标题。
- 外部知识检索结果。
- 人工维护的领域词库。

术语表建议结构：

```json
{
  "term": "retrieval-augmented generation",
  "translation": "检索增强生成",
  "keep_original": false,
  "reason": "AI/NLP 领域常用译法",
  "confidence": 0.92
}
```

### 6.3 区域级翻译

翻译单位建议是 Block 或相邻 Blocks 组成的小窗口，而不是单句。每次翻译时提供：

- 当前区域原文。
- 当前区域所在章节。
- 前后若干区域上下文。
- 文档摘要。
- 术语表。
- 外部知识摘要。
- 不可改写内容规则。

输出需包含：

- `translated_text`
- `uncertain_terms`
- `notes`
- `quality_flags`

### 6.4 译后校对

校对 Agent 重点检查：

1. 术语一致性。
2. 数字、单位、公式、引用没有被改错。
3. 表格列名和单元格语义一致。
4. 跨段落指代自然。
5. 中文表达不像机器直译。
6. 不确定内容标记给人工复核。

## 7. 问答 Agent 设计

问答能力建议采用“结构化检索 + 向量检索 + 重排 + 回答生成”。

### 7.1 检索策略

- 精确检索：章节标题、页码、表格名、图名、术语。
- 向量检索：语义相关段落。
- 结构化检索：按 page、section、block_type、table、caption 定位。
- 多轮问答：保留用户问题上下文，但检索时需要把省略指代改写成完整问题。

### 7.2 回答策略

回答应区分三类信息：

- 文档明确说明的内容。
- 根据文档内容合理推断的内容。
- 外部信息补充的内容。

推荐回答格式：

```text
回答：
...

依据：
- 第 3 页 / Introduction / block_id=...
- 第 8 页 / Table 2 / block_id=...

补充说明：
...
```

如果文档中没有答案，应明确说明“文档中未找到直接依据”，不要编造。

## 8. RAG 索引设计

### 8.1 分块原则

推荐混合分块：

1. 标题层级优先，尽量不跨章节。
2. 段落过长时按语义句群切分。
3. 表格单独成块，并把表格标题、列名、页码放入上下文。
4. 图片 caption 单独成块，必要时与相关段落建立关联。
5. 每个 chunk 必须带 block_ids，方便引用回原文。

### 8.2 元数据

每个向量条目至少包含：

- `doc_id`
- `chunk_id`
- `block_ids`
- `page_range`
- `section_path`
- `chunk_type`
- `language`
- `created_at`

### 8.3 检索增强

第一版可用向量 Top-K。第二版建议加入：

- BM25/关键词检索。
- Cross-Encoder 或 LLM rerank。
- 查询改写。
- 章节约束。
- 引用聚合和去重。

## 9. 外部知识设计

外部知识适合用于翻译术语和解释背景，但不能覆盖文档原意。建议设置可信源优先级：

1. 用户提供的资料库或企业知识库。
2. 领域词典、标准文档、官方文档。
3. 开放网络搜索结果。

外部信息进入模型前应被压缩成短摘要，并标记来源。问答时如果用了外部知识，需要在回答中说明。

## 10. 技术选型建议

### 10.1 后端

- Python 作为主语言。
- FastAPI 提供 API。
- Pydantic 定义数据模型。
- SQL 数据库保存文档元数据、Block、翻译版本和问答记录。
- 对象存储或本地文件系统保存原始 PDF、Markdown、JSON、导出结果。

### 10.2 RAG

- 向量库可先用 Chroma、Milvus、Qdrant 或 pgvector。
- 如果项目初期以本地验证为主，可先用 Chroma 或 SQLite + 本地文件。
- 后续生产化建议使用 Qdrant、Milvus 或 PostgreSQL + pgvector。

### 10.3 模型

- Qwen3 用于翻译、问答、摘要、术语抽取和校对。
- Embedding 模型建议与 Qwen 系列或中文检索效果较好的模型搭配。
- 对长文档要考虑上下文窗口限制，不能假设整篇 PDF 都能一次塞进模型。

## 11. API 草案

```http
POST /documents
上传 PDF，创建文档任务

GET /documents/{doc_id}
查询文档状态

GET /documents/{doc_id}/blocks
获取解析后的区域块

POST /documents/{doc_id}/translate
启动翻译任务

GET /documents/{doc_id}/translations/{translation_id}
获取翻译结果

POST /documents/{doc_id}/qa
对文档提问

GET /documents/{doc_id}/exports
获取导出文件
```

## 12. MVP 开发路线

### 阶段 1：解析和存储

- 接入 ADE。
- 上传 PDF。
- 保存原始 PDF、Markdown、JSON。
- 规范化 Block。
- 提供查看 Block 的接口。

### 阶段 2：基础 RAG 问答

- Markdown/Block 分块。
- 建立向量索引。
- 实现文档问答。
- 回答带页码和 block_id 引用。

### 阶段 3：上下文翻译

- 生成文档摘要和术语表。
- 按区域翻译。
- 译后校对。
- 输出双语 Markdown 和翻译 JSON。

### 阶段 4：外部知识增强

- 接入可控外部知识源。
- 为术语翻译和问答提供补充依据。
- 标注外部知识来源。

### 阶段 5：产品化

- 异步任务队列。
- 翻译版本管理。
- 人工修订和术语表编辑。
- 导出译后 PDF。
- 权限、日志、监控和成本统计。

## 13. 关键风险和应对

| 风险 | 表现 | 应对 |
| --- | --- | --- |
| PDF 解析不稳定 | 阅读顺序错乱、表格错位 | 保留 ADE 原始 JSON，增加人工修正入口 |
| 逐段翻译生硬 | 术语不一致、上下文断裂 | 全文摘要 + 术语表 + 前后文窗口 + 校对 Agent |
| RAG 召回不准 | 回答偏题或漏证据 | 混合检索、重排、结构化元数据过滤 |
| 外部知识污染 | 回答偏离文档 | 明确区分文档依据和外部补充 |
| 长文档成本高 | Token 和时间开销大 | 分章节处理、缓存摘要、增量索引 |
| 表格/公式误译 | 数值、单位、变量错误 | 对数字、公式、引用设置保护规则 |

## 14. 推荐的初始目录结构

```text
translate_analy/
  main.py
  docs/
    smart_document_agent_design.md
  app/
    api/
    core/
    models/
    parser/
    normalizer/
    indexer/
    translator/
    qa/
    knowledge/
    storage/
  data/
    raw/
    parsed/
    indexes/
    exports/
  tests/
```

## 15. 下一步建议

建议下一步先实现“解析到 Block + RAG 问答”的最小闭环，因为问答能力能快速验证 ADE 解析质量、分块策略和引用链路。翻译功能可以在这个基础上复用同一套 Block、Chunk 和上下文检索能力。

第一版最小闭环目标：

1. 上传一个 PDF。
2. 使用 ADE 得到 Markdown 和 JSON。
3. 规范化为 Block。
4. 建立向量索引。
5. 用户提问后能返回答案和引用位置。
6. 选取一个章节或前几页做上下文翻译验证。
