from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RAG_DIR = PROJECT_ROOT / "data" / "rag"
DEFAULT_CHROMA_PATH = DEFAULT_RAG_DIR / "chroma_bge_m3"
RAW_PAYLOAD_PATH = DEFAULT_RAG_DIR / "payloads" / "chunks_payload.jsonl"
FILTERED_PAYLOAD_PATH = DEFAULT_RAG_DIR / "payloads" / "chunks_payload_filtered.jsonl"
RAW_MANIFEST_PATH = DEFAULT_RAG_DIR / "index_manifest.json"
FILTERED_MANIFEST_PATH = DEFAULT_RAG_DIR / "index_manifest_filtered.json"
RAW_COLLECTION = "ade_translation_chunks_bge_m3_en"
FILTERED_COLLECTION = "ade_translation_chunks_bge_m3_en_filtered"
DEFAULT_PAYLOAD_PATH = FILTERED_PAYLOAD_PATH
DEFAULT_MANIFEST_PATH = FILTERED_MANIFEST_PATH
DEFAULT_COLLECTION = FILTERED_COLLECTION
DEFAULT_MODEL_NAME = "BAAI/bge-m3"
LEGACY_ENV_PATH = Path(r"D:\python_project\ocr\class_code\L9\.env")
QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


QUERY_TRANSLATION_HINTS = {
    "诺和诺德": "Novo Nordisk",
    "司美格鲁肽": "semaglutide",
    "胰岛素": "insulin",
    "肥胖": "obesity",
    "糖尿病": "diabetes",
    "销售": "sales",
    "收入": "revenue",
    "增长": "growth",
    "一季度": "Q1 first quarter",
    "第一季度": "Q1 first quarter",
    "季度": "quarter",
    "利润": "profit earnings",
    "风险": "risk",
    "研发": "research and development R&D pipeline",
    "临床": "clinical trial",
    "处方": "prescription TRx NBRx",
    "Sezzle": "Sezzle",
    "先买后付": "Buy Now Pay Later BNPL",
    "分期": "installment payment Pay-in-4 Pay-in-5",
    "会员": "subscription membership",
    "商户": "merchant",
    "消费者": "consumer",
    "GMV": "gross merchandise value GMV",
    "信贷": "credit lending underwriting",
    "坏账": "credit loss delinquency",
}


def log(message: str) -> None:
    safe = str(message).encode("ascii", errors="backslashreplace").decode("ascii")
    print(safe, flush=True)


def safe_print(*parts: Any) -> None:
    text = " ".join(str(part) for part in parts)
    encoding = sys.stdout.encoding or "utf-8"
    sys.stdout.buffer.write(text.encode(encoding, errors="replace") + b"\n")
    sys.stdout.flush()


def load_environment() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if LEGACY_ENV_PATH.exists():
        load_dotenv(LEGACY_ENV_PATH, override=False)


def load_payloads(payload_path: Path) -> dict[str, dict[str, Any]]:
    payloads: dict[str, dict[str, Any]] = {}
    if not payload_path.exists():
        return payloads
    for line in payload_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        payloads[item["id"]] = item
    return payloads


def rewrite_query_to_english(question: str) -> str:
    hits = []
    for zh, en in QUERY_TRANSLATION_HINTS.items():
        if zh in question:
            hits.append(en)
    ascii_terms = re.findall(r"[A-Za-z][A-Za-z0-9&./+-]{1,}", question)
    hits.extend(ascii_terms)
    if hits:
        return f"{question}\nEnglish retrieval intent: {'; '.join(dict.fromkeys(hits))}"
    return question


def qwen_rewrite_query(question: str, doc_id: str | None = None) -> str:
    api_key = os.getenv("QWEN_API_KEY")
    if not api_key:
        raise RuntimeError("QWEN_API_KEY is not configured.")
    model = (
        os.getenv("QWEN_RAG_REWRITE_MODEL")
        or os.getenv("QWEN_RAG_MODEL")
        or os.getenv("QWEN_MODEL")
        or "qwen-plus"
    )
    doc_hint = ""
    if doc_id == "novo_p":
        doc_hint = (
            "Document focus: Novo Nordisk investor presentation. "
            "If the question asks sales/performance, prefer financial retrieval terms such as "
            "Q1 2026, first quarter, reported sales, adjusted sales growth, CER, DKK, "
            "pricing headwinds, volume growth, outlook. "
            "Do not add therapy areas like obesity, diabetes, or GLP-1 unless the question asks about them."
        )
    elif doc_id == "sezzle_p":
        doc_hint = (
            "Document focus: Sezzle 1Q26 presentation. "
            "If the question asks BNPL or membership growth, prefer retrieval terms such as "
            "GMV, merchants, consumers, subscribers, subscription, MODS, Anywhere, On-Demand, "
            "Pay-in-5, orders, purchase frequency, repeat usage."
        )
    elif doc_id:
        doc_hint = f"Document id: {doc_id}."

    system_prompt = (
        "You rewrite Chinese document questions into one concise English semantic retrieval query. "
        "Keep named entities, time periods, metrics, product names, and only directly relevant synonyms. "
        "Focus on the exact metric or business issue asked by the user. "
        "Do not broaden the query to adjacent topics just because they are important in the document. "
        "For sales questions, include terms like reported sales, adjusted sales growth, CER, DKK, "
        "pricing headwinds, and volume growth when appropriate. "
        "Do not answer the question. Do not add explanations. Return only the query text."
    )
    user_prompt = "\n".join(
        part
        for part in [
            doc_hint,
            f"Chinese question: {question}",
            "English retrieval query:",
        ]
        if part
    )
    client = OpenAI(api_key=api_key, base_url=QWEN_BASE_URL)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
        timeout=60,
    )
    text = (response.choices[0].message.content or "").strip()
    text = re.sub(r"^```(?:text)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text).strip()
    if not text:
        raise RuntimeError("Qwen returned an empty retrieval query.")
    return text


def build_query_text(
    question: str,
    *,
    doc_id: str | None,
    query_en: str | None,
    rewrite: str,
) -> tuple[str, str]:
    if query_en:
        return query_en, "manual"
    if rewrite == "qwen":
        try:
            return qwen_rewrite_query(question, doc_id=doc_id), "qwen"
        except Exception as exc:
            log(f"[rewrite] Qwen rewrite failed, fallback to hints: {type(exc).__name__}: {exc}")
            return rewrite_query_to_english(question), "fallback_hints"
    if rewrite == "hints":
        return rewrite_query_to_english(question), "hints"
    return question, "none"


def load_bge_model(model_name: str, use_fp16: bool):
    from FlagEmbedding import BGEM3FlagModel

    log(f"[embedding] Loading BGE-M3 model: {model_name}")
    return BGEM3FlagModel(model_name, use_fp16=use_fp16)


def embed_query(model: Any, text: str) -> list[float]:
    result = model.encode(
        [text],
        return_dense=True,
        return_sparse=False,
        return_colbert_vecs=False,
    )
    return result["dense_vecs"][0].astype("float32").tolist()


def query_chroma(
    *,
    query_vector: list[float],
    chroma_path: Path,
    collection_name: str,
    top_k: int,
    doc_id: str | None,
) -> list[dict[str, Any]]:
    import chromadb

    client = chromadb.PersistentClient(path=str(chroma_path))
    collection = client.get_collection(collection_name)
    where = {"doc_id": doc_id} if doc_id else None
    result = collection.query(
        query_embeddings=[query_vector],
        n_results=top_k,
        where=where,
        include=["metadatas", "documents", "distances"],
    )
    rows = []
    ids = result.get("ids", [[]])[0]
    metadatas = result.get("metadatas", [[]])[0]
    documents = result.get("documents", [[]])[0]
    distances = result.get("distances", [[]])[0]
    for record_id, metadata, document, distance in zip(ids, metadatas, documents, distances):
        rows.append(
            {
                "id": record_id,
                "distance": distance,
                "score": 1 - distance if isinstance(distance, (int, float)) else None,
                "metadata": metadata or {},
                "index_text_en": document,
            }
        )
    return rows


def query_milvus(
    *,
    query_vector: list[float],
    uri: str,
    collection_name: str,
    top_k: int,
    doc_id: str | None,
) -> list[dict[str, Any]]:
    from pymilvus import MilvusClient

    client = MilvusClient(uri=uri, timeout=10)
    client.load_collection(collection_name)
    filter_expr = f'doc_id == "{doc_id}"' if doc_id else ""
    results = client.search(
        collection_name=collection_name,
        data=[query_vector],
        filter=filter_expr,
        limit=top_k,
        output_fields=[
            "doc_id",
            "chunk_id",
            "chunk_index",
            "chunk_type",
            "page",
            "page_label",
            "source_preview",
            "translation_preview",
            "payload_json",
        ],
        search_params={"metric_type": "COSINE", "params": {"ef": 64}},
    )
    rows = []
    for hit in results[0]:
        entity = hit.get("entity") or {}
        row = {
            "id": hit.get("id"),
            "distance": hit.get("distance"),
            "score": hit.get("distance"),
            "metadata": entity,
            "index_text_en": "",
        }
        payload_json = entity.get("payload_json")
        if payload_json:
            try:
                row["payload"] = json.loads(payload_json)
            except json.JSONDecodeError:
                pass
        rows.append(row)
    return rows


def preflight_milvus(uri: str) -> None:
    from pymilvus import MilvusClient

    try:
        client = MilvusClient(uri=uri, timeout=3)
        client.list_collections()
    except Exception as exc:
        raise RuntimeError(
            f"Milvus is not reachable at {uri}. Start a Milvus server first, "
            "or query the existing local Chroma index with --backend chroma."
        ) from exc


def attach_payloads(rows: list[dict[str, Any]], payloads: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    enriched = []
    for row in rows:
        payload = row.get("payload") or payloads.get(row["id"]) or {}
        metadata = row.get("metadata") or {}
        enriched.append(
            {
                "id": row["id"],
                "score": row.get("score"),
                "distance": row.get("distance"),
                "doc_id": payload.get("doc_id") or metadata.get("doc_id"),
                "chunk_id": payload.get("chunk_id") or metadata.get("chunk_id"),
                "chunk_index": payload.get("chunk_index") or metadata.get("chunk_index"),
                "chunk_type": payload.get("chunk_type") or metadata.get("chunk_type"),
                "page": payload.get("page_label") or metadata.get("page_label"),
                "bbox": payload.get("bbox"),
                "source_text_en": payload.get("source_text_en") or metadata.get("source_preview"),
                "translated_text_zh": payload.get("translated_text_zh") or metadata.get("translation_preview"),
                "special_terms": payload.get("special_terms") or [],
            }
        )
    return enriched


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Query the persistent RAG index.")
    parser.add_argument("question", help="Chinese or English question.")
    parser.add_argument("--query-en", default=None, help="Optional English rewritten retrieval query.")
    parser.add_argument("--rewrite", choices=["qwen", "hints", "none"], default="qwen")
    parser.add_argument("--backend", choices=["chroma", "milvus"], default="chroma")
    parser.add_argument("--collection", default=None)
    parser.add_argument("--chroma-path", default=str(DEFAULT_CHROMA_PATH))
    parser.add_argument("--payload-path", default=None)
    parser.add_argument("--manifest-path", default=None)
    parser.add_argument("--model", default=DEFAULT_MODEL_NAME)
    parser.add_argument("--top-k", type=int, default=6)
    parser.add_argument("--doc-id", default=None)
    parser.add_argument("--milvus-uri", default="http://localhost:19530")
    parser.add_argument("--raw-index", action="store_true", help="Query the original unfiltered collection and payload.")
    parser.add_argument("--no-fp16", action="store_true")
    parser.add_argument("--json", action="store_true", help="Print raw JSON results.")
    return parser.parse_args()


def resolve_index_defaults(args: argparse.Namespace) -> tuple[str, Path, Path]:
    use_raw = args.raw_index or args.collection == RAW_COLLECTION
    collection = args.collection or (RAW_COLLECTION if use_raw else FILTERED_COLLECTION)
    payload_path = Path(args.payload_path or (RAW_PAYLOAD_PATH if use_raw else FILTERED_PAYLOAD_PATH))
    manifest_path = Path(args.manifest_path or (RAW_MANIFEST_PATH if use_raw else FILTERED_MANIFEST_PATH))
    return collection, payload_path, manifest_path


def main() -> None:
    load_environment()
    args = parse_args()
    collection, payload_path, manifest_path = resolve_index_defaults(args)
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        log(f"[manifest] backend={manifest.get('backend', {}).get('backend')} records={manifest.get('total_records')}")

    query_text, rewrite_source = build_query_text(
        args.question,
        doc_id=args.doc_id,
        query_en=args.query_en,
        rewrite=args.rewrite,
    )
    log(f"[query:{rewrite_source}] {query_text}")
    if args.backend == "milvus":
        preflight_milvus(args.milvus_uri)
    model = load_bge_model(args.model, use_fp16=not args.no_fp16)
    query_vector = embed_query(model, query_text)

    if args.backend == "chroma":
        rows = query_chroma(
            query_vector=query_vector,
            chroma_path=Path(args.chroma_path),
            collection_name=collection,
            top_k=args.top_k,
            doc_id=args.doc_id,
        )
    else:
        rows = query_milvus(
            query_vector=query_vector,
            uri=args.milvus_uri,
            collection_name=collection,
            top_k=args.top_k,
            doc_id=args.doc_id,
        )

    enriched = attach_payloads(rows, load_payloads(payload_path))
    if args.json:
        safe_print(json.dumps(enriched, ensure_ascii=False, indent=2))
        return

    for index, item in enumerate(enriched, start=1):
        safe_print("=" * 88)
        safe_print(f"#{index} score={item.get('score')} doc={item.get('doc_id')} page={item.get('page')} chunk={item.get('chunk_index')} type={item.get('chunk_type')}")
        safe_print("[EN]", item.get("source_text_en"))
        safe_print("[ZH]", item.get("translated_text_zh"))


if __name__ == "__main__":
    main()
