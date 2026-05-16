from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain.agents import AgentExecutor, create_react_agent
from langchain.tools import Tool
from langchain_core.prompts import PromptTemplate
from langchain_openai import ChatOpenAI

from rag_query import (
    DEFAULT_CHROMA_PATH,
    DEFAULT_COLLECTION,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_MODEL_NAME,
    DEFAULT_PAYLOAD_PATH,
    RAW_COLLECTION,
    RAW_MANIFEST_PATH,
    RAW_PAYLOAD_PATH,
    attach_payloads,
    build_query_text,
    embed_query,
    load_bge_model,
    load_payloads,
    preflight_milvus,
    query_chroma,
    query_milvus,
    rewrite_query_to_english,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEGACY_ENV_PATH = Path(r"D:\python_project\ocr\class_code\L9\.env")
QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def safe_print(text: str) -> None:
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.buffer.write(text.encode(encoding, errors="replace") + b"\n")
    sys.stdout.flush()


def load_environment() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if LEGACY_ENV_PATH.exists():
        load_dotenv(LEGACY_ENV_PATH, override=False)


def compact_text(value: Any, limit: int) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 20].rstrip() + "\n...[truncated]"


def format_terms(terms: list[dict[str, Any]], limit: int = 6) -> str:
    rows = []
    for term in terms[:limit]:
        name = str(term.get("term") or "").strip()
        translation = str(term.get("translation") or "").strip()
        explanation = str(term.get("concept_explanation") or term.get("note") or "").strip()
        if not name:
            continue
        label = name
        if translation and translation != name:
            label += f" / {translation}"
        if explanation:
            label += f": {compact_text(explanation, 160)}"
        rows.append(label)
    return "; ".join(rows)


@dataclass
class RagSearchConfig:
    backend: str
    collection: str
    chroma_path: Path
    payload_path: Path
    model_name: str
    top_k: int
    doc_id: str | None
    milvus_uri: str
    use_fp16: bool
    max_chars_per_field: int
    rewrite: str


class RagSearchTool:
    def __init__(self, config: RagSearchConfig) -> None:
        self.config = config
        self._model: Any | None = None
        self._payloads: dict[str, dict[str, Any]] | None = None

    def _load_model(self) -> Any:
        if self._model is None:
            self._model = load_bge_model(self.config.model_name, self.config.use_fp16)
        return self._model

    def _load_payloads(self) -> dict[str, dict[str, Any]]:
        if self._payloads is None:
            self._payloads = load_payloads(self.config.payload_path)
        return self._payloads

    def __call__(self, query: str) -> str:
        query = str(query or "").strip()
        if not query:
            return "RAG 检索失败：检索问题为空。"

        query_text, rewrite_source = build_query_text(
            query,
            doc_id=self.config.doc_id,
            query_en=None,
            rewrite=self.config.rewrite,
        )
        query_vector = embed_query(self._load_model(), query_text)

        if self.config.backend == "chroma":
            rows = query_chroma(
                query_vector=query_vector,
                chroma_path=self.config.chroma_path,
                collection_name=self.config.collection,
                top_k=self.config.top_k,
                doc_id=self.config.doc_id,
            )
        else:
            rows = query_milvus(
                query_vector=query_vector,
                uri=self.config.milvus_uri,
                collection_name=self.config.collection,
                top_k=self.config.top_k,
                doc_id=self.config.doc_id,
            )

        enriched = attach_payloads(rows, self._load_payloads())
        if not enriched:
            return "未检索到相关 chunk。"

        parts = [
            "下面是 RAG 检索命中的文档片段。回答必须基于这些片段，并在关键结论后引用 [R数字]。",
            f"检索 query ({rewrite_source}): {query_text}",
        ]
        for index, item in enumerate(enriched, start=1):
            source_ref = (
                f"[R{index}] doc={item.get('doc_id')} page={item.get('page')} "
                f"chunk={item.get('chunk_index')} type={item.get('chunk_type')} "
                f"score={item.get('score')}"
            )
            terms = format_terms(item.get("special_terms") or [])
            parts.extend(
                [
                    "",
                    source_ref,
                    "英文原文:",
                    compact_text(item.get("source_text_en"), self.config.max_chars_per_field),
                    "中文译文:",
                    compact_text(item.get("translated_text_zh"), self.config.max_chars_per_field),
                ]
            )
            if terms:
                parts.extend(["术语:", terms])
        return "\n".join(parts)


REACT_PROMPT = """你是一个智能文档问答 agent，负责基于已经解析、翻译并写入 RAG 的文档回答用户问题。

你可以使用下面的工具：

{tools}

必须遵守：
- 回答前必须至少调用一次 rag_search。
- 只根据 rag_search 返回的文档片段回答；如果证据不足，要明确说明不足。
- 用中文回答。
- 关键事实、数字、趋势判断后面要标注引用，例如 [R1]、[R2]。
- 不要编造没有出现在 RAG 结果中的页码、数值或结论。
- 如果检索结果同时包含英文原文和中文译文，优先综合二者回答；英文原文用于校验忠实性，中文译文用于组织表达。

请严格使用下面的 ReAct 格式，标签必须保持英文：

Question: 用户问题
Thought: 你对下一步的简短思考
Action: 工具名，必须是 [{tool_names}] 之一
Action Input: 工具输入
Observation: 工具返回结果
... 以上 Thought/Action/Action Input/Observation 可以重复
Thought: I now know the final answer
Final Answer: 最终中文回答

Question: {input}
{agent_scratchpad}"""


def build_agent(config: RagSearchConfig, *, verbose: bool, return_steps: bool) -> AgentExecutor:
    api_key = os.getenv("QWEN_API_KEY")
    if not api_key:
        raise RuntimeError("未找到 QWEN_API_KEY。请在项目 .env 或 L9/.env 中配置。")

    model = os.getenv("QWEN_RAG_MODEL") or os.getenv("QWEN_MODEL") or "qwen-plus"
    llm = ChatOpenAI(
        api_key=api_key,
        base_url=QWEN_BASE_URL,
        model=model,
        temperature=0.1,
        timeout=180,
        max_retries=2,
    )
    rag_tool = RagSearchTool(config)
    tools = [
        Tool(
            name="rag_search",
            func=rag_tool,
            description=(
                "检索已经解析和翻译过的文档向量库。输入应是一个简洁的中文或英文检索问题；"
                "工具会返回相关 chunk 的英文原文、中文译文、页码、chunk 信息和术语。"
            ),
        )
    ]
    prompt = PromptTemplate.from_template(REACT_PROMPT)
    agent = create_react_agent(llm=llm, tools=tools, prompt=prompt)
    return AgentExecutor(
        agent=agent,
        tools=tools,
        verbose=verbose,
        handle_parsing_errors=True,
        return_intermediate_steps=return_steps,
        max_iterations=4,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Answer a document question with a LangChain ReAct RAG agent.")
    parser.add_argument("question", help="用户问题，中文或英文均可。")
    parser.add_argument("--backend", choices=["chroma", "milvus"], default="chroma")
    parser.add_argument("--collection", default=None)
    parser.add_argument("--chroma-path", default=str(DEFAULT_CHROMA_PATH))
    parser.add_argument("--payload-path", default=None)
    parser.add_argument("--manifest-path", default=None)
    parser.add_argument("--embedding-model", default=DEFAULT_MODEL_NAME)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--doc-id", default=None, help="可选，限定只检索某个文档，例如 sezzle_p 或 novo_p。")
    parser.add_argument("--milvus-uri", default="http://localhost:19530")
    parser.add_argument("--rewrite", choices=["qwen", "hints", "none"], default="qwen")
    parser.add_argument("--raw-index", action="store_true", help="Query the original unfiltered collection and payload.")
    parser.add_argument("--no-fp16", action="store_true")
    parser.add_argument("--max-chars-per-field", type=int, default=1200)
    parser.add_argument("--verbose", action="store_true", help="显示 LangChain agent 的 ReAct 过程。")
    parser.add_argument("--show-steps", action="store_true", help="在最终输出后附带中间步骤摘要。")
    parser.add_argument("--json", action="store_true", help="输出 JSON。")
    return parser.parse_args()


def resolve_index_defaults(args: argparse.Namespace) -> tuple[str, Path, Path]:
    use_raw = args.raw_index or args.collection == RAW_COLLECTION
    collection = args.collection or (RAW_COLLECTION if use_raw else DEFAULT_COLLECTION)
    payload_path = Path(args.payload_path or (RAW_PAYLOAD_PATH if use_raw else DEFAULT_PAYLOAD_PATH))
    manifest_path = Path(args.manifest_path or (RAW_MANIFEST_PATH if use_raw else DEFAULT_MANIFEST_PATH))
    return collection, payload_path, manifest_path


def main() -> None:
    load_environment()
    args = parse_args()
    collection, payload_path, manifest_path = resolve_index_defaults(args)

    if manifest_path.exists() and args.verbose:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        safe_print(
            f"[manifest] backend={manifest.get('backend', {}).get('backend')} "
            f"records={manifest.get('total_records')}"
        )

    if args.backend == "milvus":
        preflight_milvus(args.milvus_uri)

    config = RagSearchConfig(
        backend=args.backend,
        collection=collection,
        chroma_path=Path(args.chroma_path),
        payload_path=payload_path,
        model_name=args.embedding_model,
        top_k=args.top_k,
        doc_id=args.doc_id,
        milvus_uri=args.milvus_uri,
        use_fp16=not args.no_fp16,
        max_chars_per_field=args.max_chars_per_field,
        rewrite=args.rewrite,
    )
    executor = build_agent(config, verbose=args.verbose, return_steps=args.show_steps)
    result = executor.invoke({"input": args.question})

    if args.json:
        safe_print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return

    safe_print(result.get("output", "").strip())
    if args.show_steps:
        steps = result.get("intermediate_steps") or []
        safe_print("\n--- intermediate steps ---")
        for index, step in enumerate(steps, start=1):
            action, observation = step
            safe_print(f"{index}. tool={action.tool} input={action.tool_input}")
            safe_print(compact_text(observation, 800))


if __name__ == "__main__":
    main()
