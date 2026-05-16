# 智能文档识别与问答项目技术总结

## 1. 当前已实现功能

本项目已经打通了从 PDF 解析、区域级翻译、版面渲染到 RAG 问答的核心闭环。

### 1.1 PDF 解析

- 使用 ADE 对 PDF 进行文档解析。
- 将 PDF 解析为 Markdown、JSON 和 chunk 结构。
- 每个 chunk 保留 `chunk_id`、`chunk_index`、`chunk_type`、`source_text`、`grounding.box`、页码等信息。
- 支持基于 `grounding.box` 在原 PDF 上标注 chunk 边界，用于检查 ADE 解析效果。

### 1.2 文档翻译

- 使用 Qwen OpenAI-compatible API 对文档进行上下文理解和 chunk 级翻译。
- 翻译前生成文档级领域理解、摘要和术语策略。
- 翻译时结合文档上下文，不把每个 chunk 完全孤立处理。
- 对 Pay-in-5、BNPL、APR、GLP-1、CER 等专有名词保留英文原词，并生成中文译名和概念解释。
- 翻译结果保存为 JSON 和 Markdown，便于后续渲染、检索和人工检查。

### 1.3 版面渲染

- 根据 ADE 的 `grounding.box` 生成区域级翻译 HTML。
- 生成译文叠加版 PDF。
- 当译文比原区域更长时，优先保证译文完整显示。
- PDF 渲染中使用更清晰的背景和粗体中文字体，提高可读性。
- 每页可追加专有名词解释区域，解释本页出现的重要术语。
- HTML 表格渲染已升级：支持 HTML table、Markdown pipe table、tab 分隔表格和 ADE 原始表格兜底，统一渲染为真实 `<table>`。

### 1.4 RAG 检索

- 已将 `sezzle_p` 和 `novo_p` 的翻译结果写入本地持久化向量库。
- 向量索引只嵌入英文检索文本，不单独嵌入中文译文。
- 返回 payload 保留英文原文、中文译文、页码、bbox、chunk 类型和专有名词。
- 默认使用 filtered 索引，过滤低信息量 chunk：
  - 删除 `logo`。
  - 删除 `marginalia`。
  - 删除页码、来源行、官网跳转、重复短文本。
  - 删除无数字、无指标、无业务关键词的短正文。
  - 保留 `table`、大部分 `figure` 和有信息量的 `text`。
- 当前 filtered 索引规模：

```text
raw: 744 chunks
filtered: 383 chunks
sezzle_p: 86 chunks
novo_p: 297 chunks
kept types: text 214, figure 150, table 19
```

### 1.5 RAG 问答

- 使用 LangChain ReAct agent 搭建“一次提问 -> RAG 检索 -> 基于证据回答”的流程。
- RAG 检索被封装为 `rag_search` tool。
- Qwen 作为 agent 的 LLM，负责调用工具并生成中文回答。
- 回答中要求使用 `[R1]`、`[R2]` 等引用标注检索来源。
- 中文问题默认先通过 Qwen 改写为英文语义检索 query。
- 如果 Qwen query rewrite 失败，则回退到关键词提示式改写。
- 保留 `--raw-index` 参数，便于对照原始索引和 filtered 索引的召回效果。

## 2. 技术栈

### 2.1 后端与脚本

- Python
- argparse
- pathlib / json / re
- python-dotenv

### 2.2 文档解析

- LandingAI ADE
- ADE `ParseResponse`
- Markdown / JSON chunk 输出
- ADE `grounding.box` 区域定位

### 2.3 大模型

- Qwen OpenAI-compatible API
- DashScope compatible endpoint
- OpenAI Python SDK
- LangChain
- LangChain ReAct agent
- LangChain Tool

### 2.4 Embedding 与向量库

- BGE-M3
- FlagEmbedding
- Chroma PersistentClient
- Milvus / pymilvus 预留后端

当前实际使用：

```text
embedding model: BAAI/bge-m3
default vector store: Chroma
default collection: ade_translation_chunks_bge_m3_en_filtered
```

### 2.5 渲染

- PyMuPDF / fitz
- HTML / CSS
- 表格结构化渲染
- 中文字体适配

## 3. 关键技术点

### 3.1 区域级文档理解

项目不是把 PDF 当成普通纯文本处理，而是保留 ADE 的 chunk 结构和空间位置信息。这样同一个 chunk 可以同时服务于：

- 翻译。
- HTML/PDF 对照渲染。
- RAG 检索。
- 命中后的页码和区域定位。

### 3.2 语义检索文本与 payload 分离

向量库 embedding 的文本严格保持为英文语义内容：

```text
index_text_en = source_text_en + English special term names
```

不把 `doc_id`、`chunk_id`、页码、bbox、chunk 类型等定位信息拼进 embedding 文本。

这些结构字段只保存在 metadata 和 payload 中。检索时先按语义召回，命中后再通过 `id` 合并完整 payload。

这个设计可以避免位置字段污染向量语义，也方便后续切换 Milvus 或增加 rerank。

### 3.3 filtered 索引提升召回质量

原始向量库中有大量低信息量 chunk，例如：

- 页码。
- 商标。
- 页脚。
- 官网跳转。
- 来源说明。
- `Novo Nordisk?` 这类重复边栏。

这些 chunk 虽然和问题中的公司名高度相似，但不能回答问题，容易占据 top-k。

因此新增 filtered 索引，把低信息量 chunk 从召回池中移除。比如“诺和诺德的 Q1 销售情况如何”这个问题，原始索引会优先召回 marginalia、官网、商标；filtered 索引会更容易召回销售表格、图表和财务说明。

### 3.4 Qwen query rewrite

因为索引只嵌入英文，中文问题需要先转换为英文检索 query。

当前实现：

- 默认用 Qwen 做语义改写。
- 保留实体、时间、指标和关键财务术语。
- 对 Novo 文档的销售类问题，倾向补充：
  - `Q1 2026`
  - `reported sales`
  - `adjusted sales growth`
  - `CER`
  - `DKK`
  - `pricing headwinds`
  - `volume growth`
- 如果 Qwen 调用失败，回退到手写关键词提示。

### 3.5 ReAct tool 化问答

RAG 检索不是直接写死在回答逻辑里，而是封装成 LangChain tool：

```text
rag_search(question) -> retrieved bilingual chunks
```

ReAct agent 负责：

- 理解用户问题。
- 调用 `rag_search`。
- 阅读检索结果。
- 基于证据生成中文答案。
- 标注引用。

这为后续增加更多工具打下基础，例如：

- rerank tool。
- chunk expansion tool。
- document metadata tool。
- reflection/self-check tool。

## 4. 主要脚本与数据文件

### 4.1 核心脚本

```text
scripts/run_document_pipeline.py
scripts/rag_index.py
scripts/rag_query.py
scripts/rag_answer_agent.py
scripts/translate_ade_chunks.py
scripts/render_existing_translation.py
scripts/visualize_ade_chunks.py
```

### 4.2 RAG 输出

```text
data/rag/chroma_bge_m3/
data/rag/payloads/chunks_payload.jsonl
data/rag/payloads/chunks_payload_filtered.jsonl
data/rag/index_manifest.json
data/rag/index_manifest_filtered.json
```

### 4.3 默认 filtered 索引

```text
collection: ade_translation_chunks_bge_m3_en_filtered
payload: data/rag/payloads/chunks_payload_filtered.jsonl
manifest: data/rag/index_manifest_filtered.json
```

### 4.4 原始索引

```text
collection: ade_translation_chunks_bge_m3_en
payload: data/rag/payloads/chunks_payload.jsonl
manifest: data/rag/index_manifest.json
```

## 5. 当前限制与后续扩展

### 5.1 当前限制

- RAG 目前还没有 rerank，纯向量 top-k 仍可能返回主题相关但不直接回答问题的 chunk。
- 还没有自动相邻 chunk 扩展，部分答案可能缺少上下文。
- 当前问答是单轮，不具备长期记忆和多轮指代消解。
- reflection 机制尚未接入，答案质量自检仍依赖 prompt 约束。
- 长文档翻译仍是串行或近似串行，速度可以继续优化。
- Milvus 后端已预留，但当前本机主要使用 Chroma。

### 5.2 后续增强方向

- 增加 rerank，提高 top-k 结果排序质量。
- 增加相邻 chunk / 同页 chunk 扩展。
- 增加多轮对话记忆。
- 增加 reflection 自检，让 agent 判断答案是否充分、引用是否可靠。
- 翻译流程加入受控并发，提高长文档处理速度。
- 将脚本能力封装为 FastAPI 或正式 agent tools。
- 建立统一的 `Document`、`Block`、`TranslationBlock`、`RetrievedChunk` 数据模型。

