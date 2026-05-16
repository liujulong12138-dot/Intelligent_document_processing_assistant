# 开发进度记录

## 最新进展：RAG filtered 索引与 Qwen query rewrite

已完成 RAG 召回质量优化：

- 新增 `scripts/rag_index.py`，从 `{doc_id}_translation.json` 构建向量索引。
- 新增 `scripts/rag_query.py`，支持中文问题检索并返回中英双语 chunk。
- 新增 `scripts/rag_answer_agent.py`，使用 LangChain ReAct agent 调用 RAG 检索 tool，并基于检索结果生成中文回答。
- `rag_index.py` 默认构建 filtered 索引，过滤 `logo`、`marginalia`、页码、来源行、官网跳转和无信息量短文本。
- `rag_query.py` 和 `rag_answer_agent.py` 默认查询 filtered 索引；可通过 `--raw-index` 对照原始索引。
- 中文问题默认通过 Qwen 改写为英文语义检索 query；Qwen 调用失败时回退到旧关键词提示式改写。
- 当前只对严格英文 `index_text_en` 生成 BGE-M3 dense embedding；`index_text_en` 由英文原文和英文术语原词组成，页码、bbox、chunk_id 等结构信息只保存在 metadata/payload 中，不再拼入 embedding 文本。
- 返回结果保留英文原文、中文译文、页码、chunk_id、chunk_type、bbox 和专有名词。
- 已将 `sezzle_p` 与 `novo_p` 写入本地持久化 Chroma 索引。
- 已重建索引，确保向量库内容和“英文向量索引 + 中英双语 payload”的设计一致。
- 已验证 `rag_answer_agent.py` 可以通过 Qwen 调用 `rag_search` tool 完成一次性问答。

当前索引输出：

```text
data/rag/chroma_bge_m3/
data/rag/payloads/chunks_payload_filtered.jsonl
data/rag/index_manifest_filtered.json
scripts/rag_answer_agent.py
docs/rag_vector_index.md
```

当前索引规模：

```text
sezzle_p: 86 chunks
novo_p: 297 chunks
total: 383 chunks
```

原始未过滤索引仍保留：

```text
data/rag/payloads/chunks_payload.jsonl
data/rag/index_manifest.json
collection: ade_translation_chunks_bge_m3_en
```

Milvus 状态：

- `pymilvus` 客户端已安装。
- 当前本机未检测到 Milvus 服务端监听 `19530`。
- 当前环境没有 Docker 命令，无法直接本地拉起 Milvus standalone。
- 脚本已预留 `--backend milvus`，后续启动 Milvus 服务后可以切换。

后续增强项：

- 对 top-k chunk 做 rerank 和相邻上下文扩展。
- 增加多轮对话记忆，让连续提问能继承前文主题、文档范围和用户偏好。
- 增加 reflection 机制，对答案是否充分、是否引用证据、是否需要重新检索进行自检。
- 为翻译流程加入受控并发，提高长文档翻译速度，同时保留限流、重试和断点续跑能力。
- 将当前脚本能力封装为 FastAPI 或 agent tool 接口。

## 1. 已完成

### 1.1 ADE 解析验证

已完成内容：

- 找到课程 notebook 中 ADE 的基础调用方式。
- 使用 `LandingAIADE().parse(document=..., split="page", model="dpt-2-latest")` 成功解析 `document/test.pdf`。
- 保存 ADE 原始返回、Markdown、chunks 和摘要。
- 基于 `grounding.box` 生成 chunk 边界标注 PDF。

关键输出：

```text
data/parsed/test/
data/parsed/test/visualized/
```

### 1.2 chunk 级翻译

已完成内容：

- 使用 Qwen OpenAI-compatible API 完成文档理解和 chunk 级翻译。
- 翻译前生成文档级上下文、领域理解和术语表。
- 翻译时为每个 chunk 提供前后文、文档理解和术语策略。
- 对 Pay-in-5、BNPL、APR 等专有名词保留英文并提供中文译名。

关键输出：

```text
data/translated/test/test_translation.json
data/translated/test/test_translation.md
```

### 1.3 术语解释

已完成内容：

- 将术语解释从“翻译策略说明”改为“概念解释”。
- 生成 `term_explanations.json`，便于后续人工维护。
- 每页渲染专有名词解释。

关键输出：

```text
data/translated/test/term_explanations.json
```

### 1.4 版面渲染

已完成内容：

- 生成区域级翻译 HTML。
- 生成译文叠加版 PDF。
- 当译文与原始区域大小冲突时，优先保证译文完整显示。
- PDF 中译文框使用更高不透明度背景和粗体中文字体，提高可读性。
- PDF 专有名词解释页已修正为紧跟对应原始页输出，避免解释页顺序错乱。
- HTML 表格渲染已升级为标准能力：支持 HTML table、Markdown pipe table、tab 分隔表格和 ADE 源表兜底，统一输出真实 `<table>`，并使用更清晰的行列分割样式。

关键输出：

```text
data/translated/test/test_translation_layout.html
data/translated/test/test_translation_overlay.pdf
data/translated/test/translated_page_*.png
```

### 1.5 通用流程入口

已新增脚本：

```text
scripts/run_document_pipeline.py
```

能力：

- 支持任意 PDF 输入。
- 支持 `--max-pages` 做前几页测试。
- 支持复用已有解析和翻译结果。
- 支持强制重跑解析或翻译。

### 1.6 RAG 检索索引

已新增脚本：

```text
scripts/rag_index.py
scripts/rag_query.py
```

能力：

- 从 `data/translated/{doc_id}/{doc_id}_translation.json` 读取翻译后的 chunk。
- 为每个 chunk 生成严格英文 `index_text_en`：清理后的 `source_text_en` 加最多 12 个英文术语原词。
- 使用 BGE-M3 为 `index_text_en` 生成 dense embedding。
- 默认写入本地持久化 Chroma filtered 集合 `ade_translation_chunks_bge_m3_en_filtered`。
- 将完整中英双语 filtered payload 保存到 `data/rag/payloads/chunks_payload_filtered.jsonl`。
- 原始未过滤集合 `ade_translation_chunks_bge_m3_en` 和 payload 仍保留，使用 `--raw-index` 查询。
- 查询时先用英文语义文本召回 chunk，再按命中 `id` 合并 payload，返回英文原文、中文译文、bbox、页码和术语。

关键输出：

```text
data/rag/chroma_bge_m3/
data/rag/payloads/chunks_payload_filtered.jsonl
data/rag/index_manifest_filtered.json
docs/rag_vector_index.md
```

当前 filtered 统计：

```text
raw: 744 chunks
filtered: 383 chunks
dropped: 361 chunks
kept types: text 214, figure 150, table 19
```

### 1.7 RAG ReAct 一次性回答

已新增脚本：

```text
scripts/rag_answer_agent.py
```

能力：

- 使用 LangChain `create_react_agent` 和 `AgentExecutor` 构建 ReAct agent。
- 将 RAG 检索封装为 `rag_search` tool。
- `rag_search` 复用现有 BGE-M3 embedding、Chroma/Milvus 查询和 payload 合并逻辑。
- Qwen 作为 ReAct agent 的 LLM，负责决定调用 tool，并基于返回 chunk 生成中文答案。
- 回答要求基于 RAG 证据，并使用 `[R1]`、`[R2]` 等引用标注来源。
- 当前版本只完成“一次提问 -> 检索 -> 回答”的主流程，不包含 rerank、相邻 chunk 扩展、多轮记忆或 reflection。

命令示例：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_answer_agent.py "Sezzle的先买后付业务和会员业务有什么增长？" --doc-id sezzle_p --top-k 4
```

## 2. 当前验证状态

`document/novo_p.pdf` 和 `document/sezzle_p.pdf` 已完成解析、翻译、渲染和 RAG 检索索引。

当前 RAG 验证结果：

- `sezzle_p` 已索引 151 个 chunk。
- `novo_p` 已索引 593 个 chunk。
- 总计 744 个 chunk。
- filtered 索引已完成：`sezzle_p` 86 个 chunk，`novo_p` 297 个 chunk，总计 383 个 chunk。
- Chroma 集合数量校验通过。
- `rag_query.py` 已验证可以返回 `source_text_en`、`translated_text_zh`、`bbox`、`special_terms` 等字段。
- `rag_answer_agent.py` 已验证可以调用 Qwen ReAct agent，并通过 `rag_search` tool 生成中文答案。
- raw 对照中，“诺和诺德的Q1销售情况如何”前排会命中 `marginalia`、官网、商标等噪声；filtered 索引已移除这些低信息量结果。
- Qwen query rewrite 已接入，默认输出英文语义检索 query；支持 `--rewrite hints` 回退测试。

当前观察：

- filtered 索引解决了低信息 chunk 污染问题，但纯向量 top-k 仍可能把“主题相关但不能直接回答问题”的 chunk 排在前面。
- 下一步需要 rerank 和相邻 chunk 扩展来进一步提升命中率。

## 3. 未完成

### 3.1 API 服务层

尚未完成 FastAPI 接口。计划接口：

```http
POST /documents
POST /documents/{doc_id}/parse
POST /documents/{doc_id}/translate
POST /documents/{doc_id}/render
GET /documents/{doc_id}
GET /documents/{doc_id}/blocks
GET /documents/{doc_id}/translations/{translation_id}
GET /documents/{doc_id}/exports
```

### 3.2 RAG 回答增强

RAG 一次性问答 MVP 已完成，后续增强计划：

- 对 top-k chunk 做 rerank。
- 根据命中 chunk 扩展同页或前后相邻 chunk。
- 增加多轮对话记忆，支持围绕同一文档连续追问。
- 增加 reflection 自检：检查答案是否回答问题、证据是否充分、引用是否对应；不充分时触发重新检索或改写问题。
- 回答中进一步规范页码、chunk_id、英文原文和中文译文引用。

### 3.3 数据模型规范化

尚未正式建立内部 `Block` 模型。当前仍直接使用 ADE chunk。

后续应将 ADE chunk 规范化为：

```json
{
  "block_id": "stable internal id",
  "source_chunk_id": "ADE chunk id",
  "doc_id": "document id",
  "page": 0,
  "type": "text",
  "text": "...",
  "markdown": "...",
  "bbox": [0, 0, 1, 1],
  "reading_order": 1
}
```

### 3.4 全文长文档翻译

长文档全文翻译会带来较高模型调用成本和耗时。后续需要：

- 加入队列任务。
- 支持受控并发翻译，提高吞吐量，同时避免触发 Qwen 限流。
- 支持断点续跑。
- 支持章节级批处理。
- 支持人工选择页码范围。

## 4. 下一步建议

1. 增加 rerank 和相邻 chunk 扩展，提升答案相关性。
2. 为 RAG agent 增加多轮记忆和 reflection 自检。
3. 为长文档翻译增加受控并发。
4. 把 `run_document_pipeline.py` 与 RAG 脚本拆成正式模块，并封装 FastAPI 或 agent tool 接口。
5. 建立 `Document`、`Block`、`TranslationBlock`、`RetrievedChunk` 的 Pydantic 模型。
