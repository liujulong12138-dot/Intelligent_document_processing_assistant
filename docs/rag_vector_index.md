# RAG 向量索引说明

## 1. 当前设计

当前 RAG 检索层采用“英文向量索引 + 中英双语 payload”的方案：

```text
中文问题
  -> Qwen 语义改写或手动提供英文检索 query
  -> BGE-M3 生成 query dense embedding
  -> 在英文 chunk 向量库中检索
  -> 按命中的 id 合并 chunks_payload.jsonl
  -> 返回英文原文、中文译文、页码、bbox、术语等信息
```

核心取舍：

- 向量库只嵌入英文检索文本，不为中文译文单独建向量。
- 返回结果保留中英文，方便后续中文回答生成和人工核对。
- 英文检索文本不是裸 `source_text_en`，而是 `index_text_en`。
- `index_text_en` 只承担语义召回职责，不写入页码、bbox、chunk_id 等定位字段。
- 默认查询过滤后的索引，原始索引用 `--raw-index` 保留为对照。

## 2. index_text_en 如何生成

`index_text_en` 由 `scripts/rag_index.py` 中的 `build_index_text()` 生成。

当前生成规则为：

```text
{source_text_en}
Special terms: {term_1}; {term_2}; ...
```

其中：

- `source_text_en` 来自 `{doc_id}_translation.json` 中每个 chunk 的 `source_text`。
- `source_text_en` 会先去掉 ADE markdown anchor，例如 `<a id='...'></a>`。
- `Special terms` 只加入英文术语原词，不加入中文译名。
- 最多加入当前 chunk 的前 12 个术语。
- 如果当前 chunk 没有术语，则 `index_text_en` 就是清理后的英文原文。
- `doc_id`、`chunk_id`、`chunk_index`、`chunk_type`、`page`、`bbox` 等结构字段不进入 `index_text_en`，只保存在 metadata 和 payload 中。

这样设计的原因：

- 向量检索要匹配的是“问题语义”和“原文内容语义”，位置字段本身没有语义贡献，反而会稀释 embedding。
- 页码、bbox、chunk 类型、ID 更适合做过滤、定位、展示和回连原始 JSON。
- 检索返回命中的 `id` 后，再用 `id` 合并 `chunks_payload.jsonl`，即可补齐页码、bbox、译文、术语解释等信息。
- 如果未来需要限定文档、页码或类型，应使用向量库 metadata filter，而不是把这些字段拼进 embedding 文本。

注意：早期版本曾把中文文档摘要、中文术语译名和轻量结构字段拼入 `index_text_en`。现在已改为严格英文语义索引文本，并已重建索引。

示例：

```text
<::logo: Sezzle
Sezzle
The Responsible Way to Pay
...::>
Special terms: Sezzle; The Responsible Way to Pay
```

## 3. 向量库中实际写入什么

### Chroma

当前实际后端是 Chroma。

路径：

```text
data/rag/chroma_bge_m3
```

默认过滤集合名：

```text
ade_translation_chunks_bge_m3_en_filtered
```

原始集合名：

```text
ade_translation_chunks_bge_m3_en
```

每条 Chroma 记录：

```text
id         = payload["id"]
embedding  = BGE-M3(index_text_en)
document   = payload["index_text_en"]
metadata   = 轻量结构字段和短 preview
```

其中只有 `embedding` 和 `document` 使用 `index_text_en`。metadata 字段用于过滤、定位和预览，不参与 BGE-M3 embedding。

Chroma metadata 字段：

```json
{
  "doc_id": "sezzle_p",
  "chunk_id": "163eec10-5aef-453d-97e5-ed99a0ec46b5",
  "chunk_index": 1,
  "chunk_type": "logo",
  "page": 0,
  "page_label": 1,
  "bbox_left": 0.3847,
  "bbox_top": 0.2072,
  "bbox_right": 0.6179,
  "bbox_bottom": 0.3622,
  "source_preview": "...",
  "translation_preview": "..."
}
```

### Milvus

`pymilvus` 客户端已安装，脚本已预留：

```powershell
--backend milvus --milvus-uri http://localhost:19530
```

但当前本机没有 Milvus 服务端监听 `19530`，Docker 命令也不可用，所以实际索引先落在 Chroma。Milvus 后端预期写入字段包括 `id`、`vector`、轻量 metadata 和 `payload_json`。

## 4. filtered 索引过滤策略

默认构建的是 filtered 索引，目标是减少低信息量 chunk 对召回的污染。

默认输出：

```text
data/rag/payloads/chunks_payload_filtered.jsonl
data/rag/index_manifest_filtered.json
```

当前过滤结果：

| 指标 | 数量 |
| --- | ---: |
| 原始 chunks | 744 |
| filtered chunks | 383 |
| 删除 chunks | 361 |

保留类型：

| chunk_type | 数量 |
| --- | ---: |
| `text` | 214 |
| `figure` | 150 |
| `table` | 19 |

删除规则：

- 删除全部 `logo`。
- 删除全部 `marginalia`。
- 删除纯页码、来源行、官网跳转、重复短文本。
- 删除无数字、百分比、金额、Q1、CER、sales/growth/profit 等信息信号的短正文。
- 保留全部 `table`。
- 保留绝大多数 `figure`，只删除明显装饰性短图。

如果需要重建原始索引用于对照：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_index.py --raw-index --backend chroma --reset --batch-size 16
```

## 5. chunks_payload.jsonl 真实结构

完整 payload 存在：

```text
data/rag/payloads/chunks_payload_filtered.jsonl
```

原始未过滤 payload 仍保留在 `data/rag/payloads/chunks_payload.jsonl`。

每行是一条 chunk JSON。当前真实字段如下：

```json
{
  "id": "sezzle_p_00001_5335814c4c1c682f",
  "doc_id": "sezzle_p",
  "chunk_id": "163eec10-5aef-453d-97e5-ed99a0ec46b5",
  "chunk_index": 1,
  "chunk_type": "logo",
  "page": 0,
  "page_label": 1,
  "bbox": {
    "left": 0.3847082853317261,
    "top": 0.2072257250547409,
    "right": 0.6178793907165527,
    "bottom": 0.3622267246246338
  },
  "source_text_en": "English source text after anchor cleanup",
  "translated_text_zh": "中文译文",
  "bilingual_text": "中英混排对照文本",
  "special_terms": [
    {
      "term": "Sezzle",
      "translation": "Sezzle",
      "note": "术语说明",
      "concept_explanation": "概念解释"
    }
  ],
  "translation_notes": "翻译说明",
  "quality_flags": [
    "flag"
  ],
  "index_text_en": "真正送入 embedding 模型的英文检索文本",
  "source_preview": "英文原文短预览",
  "translation_preview": "中文译文短预览",
  "source_pdf": "D:\\python_project\\ocr\\translate_analy\\document\\sezzle_p.pdf",
  "translation_json": "D:\\python_project\\ocr\\translate_analy\\data\\translated\\sezzle_p\\sezzle_p_translation.json"
}
```

字段说明：

| 字段 | 说明 |
| --- | --- |
| `id` | RAG 内部稳定 ID，由 `doc_id + chunk_id + chunk_index` 的 SHA1 摘要生成；用于命中后回连完整 payload 或原始 JSON。 |
| `doc_id` | 文档 ID，例如 `sezzle_p`、`novo_p`。 |
| `chunk_id` | ADE 原始 chunk ID。 |
| `chunk_index` | 文档内 chunk 顺序，从 1 开始。 |
| `chunk_type` | ADE/翻译流程中的 chunk 类型，例如 `text`、`figure`、`table`、`logo`。 |
| `page` | 0-based 页码。 |
| `page_label` | 1-based 页码，给用户展示用。 |
| `bbox` | ADE grounding box，归一化坐标。 |
| `source_text_en` | 英文原文，是回答忠实性的主要依据。 |
| `translated_text_zh` | 中文译文，是中文回答和对照阅读的主要依据。 |
| `bilingual_text` | 翻译模型生成的中英混排文本。 |
| `special_terms` | 当前 chunk 的术语数组，包含原词、译名、说明和概念解释。 |
| `translation_notes` | 当前 chunk 的翻译备注。 |
| `quality_flags` | 当前 chunk 的质量标记。 |
| `index_text_en` | 真正用于 embedding 和向量检索的英文语义文本，由 `source_text_en` 和英文术语原词组成。 |
| `source_preview` | 英文原文短预览，主要放入向量库 metadata。 |
| `translation_preview` | 中文译文短预览，主要放入向量库 metadata。 |
| `source_pdf` | 来源 PDF 路径。 |
| `translation_json` | 来源翻译 JSON 路径。 |

## 6. 已索引文档

当前索引规模记录在：

```text
data/rag/index_manifest_filtered.json
```

当前 filtered 状态：

| doc_id | chunk 数 |
| --- | ---: |
| `sezzle_p` | 86 |
| `novo_p` | 297 |
| 合计 | 383 |

## 7. 构建索引

默认构建 filtered 索引：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_index.py --backend chroma --reset --batch-size 16
```

指定文档：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_index.py --doc-id novo_p --backend chroma --reset
```

未来 Milvus 服务可用后：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_index.py --backend milvus --milvus-uri http://localhost:19530 --reset
```

## 8. 查询验证

默认使用 Qwen 将中文问题语义改写为英文检索 query。如果 Qwen 调用失败，会回退到旧的关键词提示式改写。

查询全部文档：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德第一季度销售增长主要来自哪里？" --top-k 5
```

限定文档：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "Sezzle的先买后付业务和会员业务有什么增长？" --doc-id sezzle_p --top-k 5
```

手动提供英文检索 query：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德第一季度销售增长主要来自哪里？" --query-en "Novo Nordisk Q1 sales growth drivers GLP-1 volume growth pricing headwinds" --doc-id novo_p
```

输出 JSON：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德第一季度销售增长主要来自哪里？" --doc-id novo_p --top-k 3 --json
```

对照原始索引：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德的Q1销售情况如何" --doc-id novo_p --top-k 8 --raw-index --json
```

关闭 Qwen 改写，仅使用旧关键词提示：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_query.py "诺和诺德的Q1销售情况如何" --doc-id novo_p --top-k 8 --rewrite hints --json
```

## 9. ReAct 问答验证

一次性问答脚本：

```text
scripts/rag_answer_agent.py
```

当前流程：

```text
用户问题
  -> LangChain ReAct agent
  -> 调用 rag_search tool
  -> rag_search 检索英文向量库并合并中英双语 payload
  -> Qwen 基于检索结果生成中文答案和引用
```

命令示例：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_answer_agent.py "Sezzle的先买后付业务和会员业务有什么增长？" --doc-id sezzle_p --top-k 4
```

调试 ReAct 过程：

```powershell
D:\useful_tool\anaconda\install\envs\ml_stable\python.exe .\scripts\rag_answer_agent.py "诺和诺德第一季度销售增长主要来自哪里？" --doc-id novo_p --top-k 5 --verbose --show-steps
```

当前版本是最小可用链路，目标是先完成“一次提问、一次检索、一次回答”。如果 top-k 没有命中直接证据，回答层会保守说明证据不足。

## 10. 下一步

1. 加 rerank，避免纯向量召回把“主题相关但不能直接回答问题”的 chunk 排在前面。
2. 增加相邻 chunk 扩展，例如命中 chunk 之后自动取前后 1 个 chunk 或同页 chunk。
3. 增加多轮对话记忆，让连续追问继承文档范围和上下文。
4. 增加 reflection 自检，让 agent 判断答案证据是否充分，必要时重新检索。
