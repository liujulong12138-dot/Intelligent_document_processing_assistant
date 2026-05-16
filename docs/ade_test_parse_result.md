# ADE 解析测试结果

## 1. 测试对象

- 输入文件：`document/test.pdf`
- 调用方式：`LandingAIADE().parse(document=..., split="page", model="dpt-2-latest")`
- 实际运行环境：`D:\useful_tool\anaconda\install\envs\ml_stable\python.exe`

当前项目默认 Python 环境中没有安装 `landingai_ade`，因此本次使用已有的 `ml_stable` 环境运行。

## 2. 运行结果

ADE 解析成功。

解析元数据：

```json
{
  "credit_usage": 6.0,
  "duration_ms": 20473,
  "filename": "test.pdf",
  "job_id": "b3298b5f492e4d84bab6d3fb2228e4f0",
  "page_count": 2,
  "version": "dpt-2-20260410",
  "failed_pages": []
}
```

统计信息：

- 页数：2
- Markdown 长度：5039
- splits 数量：2
- chunks 数量：18
- grounding 数量：18

## 3. 输出文件

解析结果已保存到：

```text
data/parsed/test/
  summary.json
  test.md
  test_chunks.json
  test_parse_response.json
```

文件说明：

- `test.md`：ADE 合并后的 Markdown 文本。
- `test_parse_response.json`：完整 ParseResponse 原始结构。
- `test_chunks.json`：只提取 chunks 列表，便于后续做 Block 规范化和 RAG 分块。
- `summary.json`：本次解析结果摘要，便于快速查看结构。

## 4. ADE 返回结构

ParseResponse 顶层字段：

```json
[
  "chunks",
  "grounding",
  "markdown",
  "metadata",
  "splits"
]
```

字段含义：

- `markdown`：整份文档的 Markdown 文本。
- `chunks`：按版面区域拆出来的内容块。
- `grounding`：每个 chunk 对应的页码和版面坐标。
- `splits`：按照 `split="page"` 生成的分页结果。
- `metadata`：任务元信息，如页数、耗时、模型版本、失败页等。

## 5. chunk 样例

```json
{
  "id": "6d7a8dbf-27c4-4807-9820-a6deac8abc78",
  "grounding": {
    "box": {
      "bottom": 0.19718724489212036,
      "left": 0.2102183997631073,
      "right": 0.7932978868484497,
      "top": 0.12740695476531982
    },
    "page": 0
  },
  "markdown": "<a id='6d7a8dbf-27c4-4807-9820-a6deac8abc78'></a>\n\nDelivering More for Consumers",
  "type": "text"
}
```

可以看到，chunk 中已经包含：

- `id`：区域唯一 ID。
- `type`：区域类型，例如 `text`、`figure`。
- `markdown`：区域对应的 Markdown 内容。
- `grounding.page`：页码，从 0 开始。
- `grounding.box`：归一化坐标，范围通常是 0 到 1。

## 6. grounding 样例

```json
{
  "id": "6d7a8dbf-27c4-4807-9820-a6deac8abc78",
  "type": "chunkText",
  "page": 0,
  "box": {
    "bottom": 0.19718724489212036,
    "left": 0.2102183997631073,
    "right": 0.7932978868484497,
    "top": 0.12740695476531982
  }
}
```

`grounding` 对后续非常关键，可以支撑：

- 区域级翻译。
- 回答引用定位。
- 页面截图高亮。
- 未来译后 PDF 的版面还原。

## 7. 初步结论

ADE 函数可以正常运行，并且输出结构适合我们之前设计的 Block 规范化流程。

下一步建议：

1. 将 `test_chunks.json` 转换成项目内部统一的 `Block` 结构。
2. 保留 `id` 作为原始 ADE ID，同时生成项目内稳定 `block_id`。
3. 将 `grounding.page` 和 `grounding.box` 写入 Block，作为后续引用和翻译定位依据。
4. 用 `test.md` 做第一版 RAG 索引验证。
