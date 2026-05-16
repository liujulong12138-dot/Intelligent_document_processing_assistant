# 当前解析-翻译-渲染流程接口文档

## 1. 当前状态

当前项目已经打通 PDF 的基础处理闭环：

```text
PDF -> ADE 解析 -> Markdown/JSON/chunks -> Qwen 文档理解 -> chunk 级翻译 -> 术语解释 -> HTML/PDF 渲染
```

已验证样例：

- `document/test.pdf`

正在扩展验证：

- `document/novo_p.pdf`
- `document/sezzle_p.pdf`

## 2. 本地脚本接口

### 2.1 完整流程入口

脚本：

```text
scripts/run_document_pipeline.py
```

用途：

- 调用 ADE 解析 PDF。
- 保存解析结果。
- 调用 Qwen 生成文档理解和 chunk 级翻译。
- 生成术语概念解释。
- 输出 Markdown、HTML、PDF 和预览图片。

命令示例：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\run_document_pipeline.py --input .\document\sezzle_p.pdf --max-pages 3
```

参数：

| 参数 | 说明 |
| --- | --- |
| `--input` | 输入 PDF 路径。 |
| `--doc-id` | 可选，自定义输出文档 ID。 |
| `--max-pages` | 可选，只处理前 N 页，用于 smoke test。省略时处理全文。 |
| `--force-parse` | 强制重新调用 ADE。 |
| `--force-translate` | 强制重新调用 Qwen 翻译。 |

### 2.2 只重新渲染已有翻译

脚本：

```text
scripts/render_existing_translation.py
```

用途：

- 不重新调用模型。
- 读取已有翻译 JSON。
- 重新生成 Markdown、HTML、PDF 和预览图。

当前该脚本仍主要面向 `test.pdf` 的固定路径，后续可进一步参数化。

### 2.3 ADE 可视化

脚本：

```text
scripts/visualize_ade_chunks.py
```

用途：

- 读取 ADE `grounding.box`。
- 在原始 PDF 上绘制 chunk 边界。
- 输出标注 PDF 和 PNG 预览。

当前该脚本仍主要面向 `test.pdf` 的固定路径，后续可进一步参数化。

## 3. 输出目录约定

对于文档 `doc_id`，输出目录为：

```text
data/
  parsed/
    {doc_id}/
      {doc_id}.md
      {doc_id}_chunks.json
      {doc_id}_parse_response.json
      summary.json
  translated/
    {doc_id}/
      {doc_id}_translation.json
      {doc_id}_translation.partial.json
      {doc_id}_translation.md
      {doc_id}_translation_layout.html
      {doc_id}_translation_overlay.pdf
      term_explanations.json
      translated_page_*.png
      pipeline_report.json
      pipeline_summary.json
```

如果使用 `--max-pages 3`，默认 `doc_id` 会变成：

```text
{pdf_stem}_pages_1_3
```

例如：

```text
sezzle_p_pages_1_3
novo_p_pages_1_3
```

## 4. 解析结果格式

ADE `ParseResponse` 主要字段：

```json
{
  "chunks": [],
  "markdown": "...",
  "metadata": {},
  "splits": [],
  "grounding": {}
}
```

核心使用方式：

- `markdown`：用于文档级理解、摘要和翻译上下文。
- `chunks`：用于区域级翻译。
- `grounding` / `chunk.grounding`：用于保留原版面位置。
- `splits`：用于按页处理和限制测试页数。

## 5. 翻译结果格式

`{doc_id}_translation.json`：

```json
{
  "input_pdf": "path/to/pdf",
  "parse_json": "path/to/parse_response.json",
  "model": "qwen-plus",
  "context": {},
  "chunk_translations": [],
  "max_pages": 3
}
```

每个 chunk 翻译包含：

```json
{
  "chunk_id": "ade chunk id",
  "chunk_index": 1,
  "chunk_type": "text | figure | table",
  "page": 0,
  "source_text": "...",
  "translated_text": "...",
  "special_terms": [],
  "grounding": {
    "page": 0,
    "box": {
      "left": 0.0,
      "top": 0.0,
      "right": 1.0,
      "bottom": 1.0
    }
  }
}
```

## 6. 渲染策略

### 6.1 HTML

- 按 ADE `grounding.box` 生成绝对定位译文块。
- 当译文比原区域长时，优先保证显示完整。
- 表格渲染已作为标准路径：只要 chunk 类型为 `table`，或译文/双语文本/原文中包含 HTML table、Markdown pipe table、tab 分隔表格，就统一渲染为真实 HTML `<table>`。
- 表格统一使用清晰边框、表头底色、隔行底色、首列加粗、数字列右对齐和自适应高度；不再把 `<table><tr><td>` 转义成标签文本。
- 当译文没有保留表格结构时，渲染层会优先用译文中的 Markdown/table/tab 结构；如果缺失，则用原始 ADE 表格结构兜底，并尽量将中文行名与原始数值列合并。
- 专有名词解释放在每页底部。
- `term_explanations.json` 中保存概念解释。

### 6.2 PDF

- 在原 PDF 上叠加译文框。
- 译文背景使用更高不透明度，压低原文干扰。
- 中文字体优先使用粗体字体，提高可读性。
- 每个原始页面后紧跟插入“本页专有名词解释”页；实现时按原始页倒序插入，避免插页导致后续页码偏移和输出顺序混乱。

## 7. 当前限制

- 全文翻译长 PDF 会产生较多 Qwen 调用，建议先使用 `--max-pages` 做样例验证。
- 当前还没有统一 FastAPI 服务层，脚本接口先作为工程验证入口。
- `render_existing_translation.py` 和 `visualize_ade_chunks.py` 仍有固定 `test.pdf` 路径，后续应统一参数化。
- 术语解释目前先由规则和模型生成，后续应支持人工编辑与复用。

## 8. RAG 检索接口

当前已新增 RAG 检索层脚本：

```text
scripts/rag_index.py
scripts/rag_query.py
scripts/rag_answer_agent.py
```

索引策略：

- 向量库只嵌入英文语义检索文本：清理后的英文原文 `source_text_en` 加英文术语原词。
- 页码、bbox、chunk_id、chunk_type 等结构信息不拼入 embedding 文本，只保存在 metadata/payload 中；检索命中后再按 `id` 合并返回。
- 默认使用 filtered 索引，过滤 `logo`、`marginalia`、页码、来源行、官网跳转和无信息量短文本。
- 原始未过滤索引仍保留，可用 `--raw-index` 对照查询。
- 中文问题默认通过 Qwen 改写为英文语义检索 query；如果 Qwen 调用失败，会回退到旧的关键词提示式改写。
- 返回 chunk payload 时保留英文原文、中文译文、页码、bbox 和专有名词。
- 当前实际持久化后端为 Chroma：`data/rag/chroma_bge_m3`。
- Milvus 客户端已安装，但本机尚未启动 Milvus 服务端；脚本保留 `--backend milvus`。

构建索引：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_index.py --backend chroma --reset --batch-size 16
```

查询验证：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德第一季度销售增长主要来自哪里？" --doc-id novo_p --top-k 5
```

对照原始索引：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德第一季度销售增长主要来自哪里？" --doc-id novo_p --top-k 5 --raw-index
```

一次性问答：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_answer_agent.py "Sezzle的先买后付业务和会员业务有什么增长？" --doc-id sezzle_p --top-k 4
```

当前 `rag_answer_agent.py` 使用 LangChain ReAct agent，将 `rag_search` 作为 tool；第一版只完成单轮“问题 -> 检索 -> 回答”，rerank、相邻 chunk 扩展、多轮记忆和 reflection 作为后续增强。

详细说明见：

```text
docs/rag_vector_index.md
```
