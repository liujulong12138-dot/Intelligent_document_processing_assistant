from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DOC_IDS = ["sezzle_p", "novo_p"]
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


INFORMATION_PATTERN = re.compile(
    r"(\d|%|\$|DKK|mDKK|bDKK|Q[1-4]|YoY|QoQ|CER|sales|growth|revenue|profit|cash|margin)",
    re.IGNORECASE,
)
PAGE_NUMBER_PATTERN = re.compile(r"^\d{1,3}$")
SOURCE_OR_URL_PATTERN = re.compile(r"^(source:|for further company information|www\.)", re.IGNORECASE)
BRAND_ONLY_PATTERN = re.compile(r"^(Novo Nordisk\??|Sezzle|sezzle)$", re.IGNORECASE)


def log(message: str) -> None:
    safe = str(message).encode("ascii", errors="backslashreplace").decode("ascii")
    print(safe, flush=True)


def stable_id(doc_id: str, chunk_id: str, chunk_index: int) -> str:
    raw = f"{doc_id}:{chunk_id}:{chunk_index}"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return f"{doc_id}_{chunk_index:05d}_{digest}"


def compact_space(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def clean_source_text(text: Any) -> str:
    value = str(text or "")
    value = re.sub(r"<a id='[^']+'></a>\s*", "", value)
    return value.strip()


def short_text(text: Any, limit: int = 500) -> str:
    value = compact_space(text)
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "..."


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def load_translation(doc_id: str) -> dict[str, Any]:
    path = PROJECT_ROOT / "data" / "translated" / doc_id / f"{doc_id}_translation.json"
    if not path.exists():
        raise FileNotFoundError(f"Missing translation file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def build_index_text(doc_id: str, item: dict[str, Any]) -> str:
    source = clean_source_text(item.get("source_text"))
    terms = item.get("special_terms") or []
    term_lines = []
    for term in terms[:12]:
        name = compact_space(term.get("term"))
        if name:
            term_lines.append(name)

    parts = [source]
    if term_lines:
        parts.append("Special terms: " + "; ".join(term_lines))
    return "\n".join(part for part in parts if compact_space(part))


def build_payload(doc_id: str, translation_data: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    grounding = item.get("grounding") or {}
    box = grounding.get("box") or {}
    chunk_index = int(item.get("chunk_index") or 0)
    chunk_id = str(item.get("chunk_id") or "")
    record_id = stable_id(doc_id, chunk_id, chunk_index)
    page = int((grounding.get("page", item.get("page", 0)) or 0))
    source_text = clean_source_text(item.get("source_text"))
    translated_text = str(item.get("translated_text") or "").strip()
    index_text = build_index_text(doc_id, item)

    return {
        "id": record_id,
        "doc_id": doc_id,
        "chunk_id": chunk_id,
        "chunk_index": chunk_index,
        "chunk_type": str(item.get("chunk_type") or ""),
        "page": page,
        "page_label": page + 1,
        "bbox": {
            "left": float(box.get("left", 0.0) or 0.0),
            "top": float(box.get("top", 0.0) or 0.0),
            "right": float(box.get("right", 0.0) or 0.0),
            "bottom": float(box.get("bottom", 0.0) or 0.0),
        },
        "source_text_en": source_text,
        "translated_text_zh": translated_text,
        "bilingual_text": str(item.get("bilingual_text") or "").strip(),
        "special_terms": item.get("special_terms") or [],
        "translation_notes": item.get("translation_notes") or "",
        "quality_flags": item.get("quality_flags") or [],
        "index_text_en": index_text,
        "source_preview": short_text(source_text, 320),
        "translation_preview": short_text(translated_text, 320),
        "source_pdf": translation_data.get("input_pdf"),
        "translation_json": str(PROJECT_ROOT / "data" / "translated" / doc_id / f"{doc_id}_translation.json"),
    }


def filter_record(record: dict[str, Any], text_frequencies: Counter[str]) -> tuple[bool, str]:
    text = compact_space(record.get("source_text_en"))
    chunk_type = str(record.get("chunk_type") or "").lower()
    if not text:
        return False, "empty"
    if PAGE_NUMBER_PATTERN.fullmatch(text):
        return False, "page_num"
    if SOURCE_OR_URL_PATTERN.search(text):
        return False, "source_or_url"
    if BRAND_ONLY_PATTERN.fullmatch(text):
        return False, "brand_only"
    if chunk_type == "logo":
        return False, "logo"
    if chunk_type == "marginalia":
        return False, "marginalia"
    if text_frequencies[text] >= 3 and len(text) < 180:
        return False, "repeated_short"
    if chunk_type == "text" and len(text) < 80 and not INFORMATION_PATTERN.search(text):
        return False, "short_text_no_info"
    if chunk_type == "figure" and len(text) < 150 and not INFORMATION_PATTERN.search(text):
        return False, "decorative_short_figure"
    return True, "keep"


def build_records(doc_ids: list[str], *, apply_filter: bool) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for doc_id in doc_ids:
        data = load_translation(doc_id)
        for item in data.get("chunk_translations") or []:
            payload = build_payload(doc_id, data, item)
            if payload["source_text_en"]:
                records.append(payload)

    raw_count = len(records)
    if not apply_filter:
        return records, {
            "filter_mode": "raw",
            "raw_record_count": raw_count,
            "filtered_record_count": raw_count,
            "dropped_records": 0,
            "drop_reasons": {},
        }

    text_frequencies = Counter(compact_space(record.get("source_text_en")) for record in records)
    filtered_records: list[dict[str, Any]] = []
    drop_reasons: Counter[str] = Counter()
    for record in records:
        keep, reason = filter_record(record, text_frequencies)
        if keep:
            filtered_records.append(record)
        else:
            drop_reasons[reason] += 1

    filter_info = {
        "filter_mode": "medium",
        "raw_record_count": raw_count,
        "filtered_record_count": len(filtered_records),
        "dropped_records": raw_count - len(filtered_records),
        "drop_reasons": dict(drop_reasons),
        "kept_counts_by_type": dict(Counter(record["chunk_type"] for record in filtered_records)),
    }
    return filtered_records, filter_info


def load_bge_model(model_name: str, use_fp16: bool):
    from FlagEmbedding import BGEM3FlagModel

    log(f"[embedding] Loading BGE-M3 model: {model_name}")
    return BGEM3FlagModel(model_name, use_fp16=use_fp16)


def embed_texts(model: Any, texts: list[str], batch_size: int) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = texts[start : start + batch_size]
        result = model.encode(
            batch,
            batch_size=batch_size,
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        dense = result["dense_vecs"]
        vectors.extend([vector.astype("float32").tolist() for vector in dense])
        log(f"[embedding] {min(start + len(batch), len(texts))}/{len(texts)} embedded")
    return vectors


def write_payload_jsonl(records: list[dict[str, Any]], payload_path: Path) -> None:
    payload_path.parent.mkdir(parents=True, exist_ok=True)
    payload_path.write_text(
        "\n".join(json_dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )


def chroma_upsert(
    *,
    records: list[dict[str, Any]],
    embeddings: list[list[float]],
    chroma_path: Path,
    collection_name: str,
    reset: bool,
) -> dict[str, Any]:
    import chromadb

    chroma_path.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_path))
    if reset:
        try:
            client.delete_collection(collection_name)
            log(f"[chroma] Deleted existing collection: {collection_name}")
        except Exception:
            pass
    collection = client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )

    batch_size = 128
    for start in range(0, len(records), batch_size):
        batch_records = records[start : start + batch_size]
        batch_embeddings = embeddings[start : start + batch_size]
        collection.upsert(
            ids=[record["id"] for record in batch_records],
            embeddings=batch_embeddings,
            documents=[record["index_text_en"] for record in batch_records],
            metadatas=[
                {
                    "doc_id": record["doc_id"],
                    "chunk_id": record["chunk_id"],
                    "chunk_index": record["chunk_index"],
                    "chunk_type": record["chunk_type"],
                    "page": record["page"],
                    "page_label": record["page_label"],
                    "bbox_left": record["bbox"]["left"],
                    "bbox_top": record["bbox"]["top"],
                    "bbox_right": record["bbox"]["right"],
                    "bbox_bottom": record["bbox"]["bottom"],
                    "source_preview": record["source_preview"],
                    "translation_preview": record["translation_preview"],
                }
                for record in batch_records
            ],
        )
        log(f"[chroma] {min(start + len(batch_records), len(records))}/{len(records)} upserted")

    return {
        "backend": "chroma",
        "path": str(chroma_path),
        "collection": collection_name,
        "count": collection.count(),
    }


def milvus_upsert(
    *,
    records: list[dict[str, Any]],
    embeddings: list[list[float]],
    collection_name: str,
    uri: str,
    reset: bool,
) -> dict[str, Any]:
    from pymilvus import DataType, MilvusClient

    client = MilvusClient(uri=uri, timeout=10)
    dimension = len(embeddings[0])
    if reset and client.has_collection(collection_name):
        client.drop_collection(collection_name)
        log(f"[milvus] Dropped existing collection: {collection_name}")
    if not client.has_collection(collection_name):
        schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
        schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=128)
        schema.add_field("vector", DataType.FLOAT_VECTOR, dim=dimension)
        schema.add_field("doc_id", DataType.VARCHAR, max_length=128)
        schema.add_field("chunk_id", DataType.VARCHAR, max_length=128)
        schema.add_field("chunk_index", DataType.INT64)
        schema.add_field("chunk_type", DataType.VARCHAR, max_length=64)
        schema.add_field("page", DataType.INT64)
        schema.add_field("page_label", DataType.INT64)
        schema.add_field("source_preview", DataType.VARCHAR, max_length=1024)
        schema.add_field("translation_preview", DataType.VARCHAR, max_length=1024)
        schema.add_field("payload_json", DataType.VARCHAR, max_length=65535)

        index_params = client.prepare_index_params()
        index_params.add_index(
            field_name="vector",
            index_type="HNSW",
            metric_type="COSINE",
            params={"M": 32, "efConstruction": 200},
        )
        client.create_collection(collection_name=collection_name, schema=schema, index_params=index_params)
        log(f"[milvus] Created collection: {collection_name}")

    batch_size = 128
    for start in range(0, len(records), batch_size):
        rows = []
        for record, vector in zip(records[start : start + batch_size], embeddings[start : start + batch_size]):
            rows.append(
                {
                    "id": record["id"],
                    "vector": vector,
                    "doc_id": record["doc_id"],
                    "chunk_id": record["chunk_id"],
                    "chunk_index": record["chunk_index"],
                    "chunk_type": record["chunk_type"],
                    "page": record["page"],
                    "page_label": record["page_label"],
                    "source_preview": record["source_preview"],
                    "translation_preview": record["translation_preview"],
                    "payload_json": json_dumps(record),
                }
            )
        client.upsert(collection_name=collection_name, data=rows)
        log(f"[milvus] {min(start + len(rows), len(records))}/{len(records)} upserted")

    client.load_collection(collection_name)
    return {
        "backend": "milvus",
        "uri": uri,
        "collection": collection_name,
        "count": len(records),
    }


def preflight_milvus(uri: str) -> None:
    from pymilvus import MilvusClient

    try:
        client = MilvusClient(uri=uri, timeout=3)
        client.list_collections()
    except Exception as exc:
        raise RuntimeError(
            f"Milvus is not reachable at {uri}. Start a Milvus server first, "
            "or use --backend chroma for the current local persistent index."
        ) from exc


def write_manifest(
    *,
    path: Path,
    backend_info: dict[str, Any],
    doc_ids: list[str],
    records: list[dict[str, Any]],
    model_name: str,
    payload_path: Path,
    started: float,
    filter_info: dict[str, Any],
) -> None:
    counts_by_doc: dict[str, int] = {}
    for record in records:
        counts_by_doc[record["doc_id"]] = counts_by_doc.get(record["doc_id"], 0) + 1

    manifest = {
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_seconds": round(time.time() - started, 2),
        "embedding_model": model_name,
        "embedding_scope": "Strict English index_text_en: source_text_en + English term names only; ids and grounding stay in metadata/payload",
        "payload_scope": "English source text + Chinese translation + grounding metadata",
        "filter": filter_info,
        "doc_ids": doc_ids,
        "counts_by_doc": counts_by_doc,
        "total_records": len(records),
        "payload_jsonl": str(payload_path),
        "backend": backend_info,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a persistent RAG vector index from translated ADE chunks.")
    parser.add_argument("--doc-id", action="append", dest="doc_ids", help="Document id to index. Repeatable.")
    parser.add_argument("--backend", choices=["chroma", "milvus"], default="chroma")
    parser.add_argument("--collection", default=None)
    parser.add_argument("--chroma-path", default=str(DEFAULT_CHROMA_PATH))
    parser.add_argument("--payload-path", default=None)
    parser.add_argument("--manifest-path", default=None)
    parser.add_argument("--model", default=DEFAULT_MODEL_NAME)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--milvus-uri", default="http://localhost:19530")
    parser.add_argument("--reset", action="store_true", help="Drop the existing target collection before indexing.")
    parser.add_argument("--raw-index", action="store_true", help="Build the original unfiltered index.")
    parser.add_argument("--no-filter", action="store_true", help="Disable chunk filtering for a custom collection.")
    parser.add_argument("--no-fp16", action="store_true", help="Disable fp16 model inference.")
    return parser.parse_args()


def resolve_index_defaults(args: argparse.Namespace) -> tuple[str, Path, Path, bool]:
    explicit_raw_collection = args.collection == RAW_COLLECTION
    apply_filter = not args.raw_index and not args.no_filter and not explicit_raw_collection
    collection = args.collection or (FILTERED_COLLECTION if apply_filter else RAW_COLLECTION)
    payload_path = Path(args.payload_path or (FILTERED_PAYLOAD_PATH if apply_filter else RAW_PAYLOAD_PATH))
    manifest_path = Path(args.manifest_path or (FILTERED_MANIFEST_PATH if apply_filter else RAW_MANIFEST_PATH))
    return collection, payload_path, manifest_path, apply_filter


def main() -> None:
    args = parse_args()
    started = time.time()
    doc_ids = args.doc_ids or DEFAULT_DOC_IDS
    collection, payload_path, manifest_path, apply_filter = resolve_index_defaults(args)
    records, filter_info = build_records(doc_ids, apply_filter=apply_filter)
    if not records:
        raise RuntimeError("No records to index.")
    if args.backend == "milvus":
        preflight_milvus(args.milvus_uri)

    log(f"[records] Prepared {len(records)} records from {', '.join(doc_ids)}")
    log(f"[filter] {json.dumps(filter_info, ensure_ascii=False)}")
    write_payload_jsonl(records, payload_path)
    model = load_bge_model(args.model, use_fp16=not args.no_fp16)
    embeddings = embed_texts(model, [record["index_text_en"] for record in records], args.batch_size)

    if args.backend == "chroma":
        backend_info = chroma_upsert(
            records=records,
            embeddings=embeddings,
            chroma_path=Path(args.chroma_path),
            collection_name=collection,
            reset=args.reset,
        )
    else:
        backend_info = milvus_upsert(
            records=records,
            embeddings=embeddings,
            collection_name=collection,
            uri=args.milvus_uri,
            reset=args.reset,
        )

    write_manifest(
        path=manifest_path,
        backend_info=backend_info,
        doc_ids=doc_ids,
        records=records,
        model_name=args.model,
        payload_path=payload_path,
        started=started,
        filter_info=filter_info,
    )
    log(f"[done] Indexed {len(records)} records")
    log(json.dumps(backend_info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
