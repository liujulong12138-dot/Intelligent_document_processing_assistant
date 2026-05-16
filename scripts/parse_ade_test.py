from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from landingai_ade import LandingAIADE


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = PROJECT_ROOT / "document" / "test.pdf"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data" / "parsed" / "test"
LEGACY_ENV_PATH = Path(r"D:\python_project\ocr\class_code\L9\.env")


def safe_preview(value: str, limit: int = 500) -> str:
    normalized = " ".join(value.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[:limit] + "..."


def simplify_chunk(chunk: Any) -> dict[str, Any]:
    data = chunk.model_dump(mode="json") if hasattr(chunk, "model_dump") else dict(chunk)
    return {
        "chunk_id": data.get("id") or data.get("chunk_id"),
        "chunk_type": data.get("chunk_type") or data.get("type"),
        "page": data.get("page"),
        "bbox": data.get("bbox"),
        "text_preview": safe_preview(data.get("text") or data.get("markdown") or ""),
        "keys": sorted(data.keys()),
    }


def simplify_grounding(grounding: Any) -> dict[str, Any]:
    data = grounding.model_dump(mode="json") if hasattr(grounding, "model_dump") else dict(grounding)
    return {
        "type": data.get("type"),
        "page": data.get("page"),
        "box": data.get("box"),
        "keys": sorted(data.keys()),
    }


def build_summary(parse_result: Any, input_pdf: Path) -> dict[str, Any]:
    raw = parse_result.model_dump(mode="json")
    grounding = raw.get("grounding") or {}
    chunks = getattr(parse_result, "chunks", []) or []
    splits = getattr(parse_result, "splits", []) or []

    split_summaries = []
    for index, split in enumerate(splits[:5]):
        split_data = split.model_dump(mode="json") if hasattr(split, "model_dump") else dict(split)
        split_summaries.append(
            {
                "index": index,
                "keys": sorted(split_data.keys()),
                "markdown_preview": safe_preview(split_data.get("markdown", "")),
            }
        )

    grounding_items = list((parse_result.grounding or {}).items()) if getattr(parse_result, "grounding", None) else []

    return {
        "input_pdf": str(input_pdf),
        "model_fields": sorted(raw.keys()),
        "metadata": raw.get("metadata"),
        "markdown_length": len(getattr(parse_result, "markdown", "") or ""),
        "split_count": len(splits),
        "chunk_count": len(chunks),
        "grounding_count": len(grounding),
        "first_splits": split_summaries,
        "first_chunks": [simplify_chunk(chunk) for chunk in chunks[:5]],
        "first_groundings": [
            {"id": key, **simplify_grounding(value)} for key, value in grounding_items[:5]
        ],
    }


def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if LEGACY_ENV_PATH.exists():
        load_dotenv(LEGACY_ENV_PATH, override=False)

    api_key = os.getenv("VISION_AGENT_API_KEY")
    if not api_key:
        raise RuntimeError(
            "未找到 VISION_AGENT_API_KEY。请在项目 .env 或 L9/.env 中配置 LandingAI ADE key。"
        )

    input_pdf = DEFAULT_INPUT
    output_dir = DEFAULT_OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    client = LandingAIADE(apikey=api_key)
    parse_result = client.parse(
        document=input_pdf,
        split="page",
        model="dpt-2-latest",
    )

    raw_json_path = output_dir / "test_parse_response.json"
    markdown_path = output_dir / "test.md"
    chunks_path = output_dir / "test_chunks.json"
    summary_path = output_dir / "summary.json"

    raw_json_path.write_text(parse_result.model_dump_json(indent=2), encoding="utf-8")
    markdown_path.write_text(parse_result.markdown, encoding="utf-8")
    chunks_payload = [
        chunk.model_dump(mode="json") if hasattr(chunk, "model_dump") else dict(chunk)
        for chunk in (parse_result.chunks or [])
    ]
    chunks_path.write_text(json.dumps(chunks_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path.write_text(
        json.dumps(build_summary(parse_result, input_pdf), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("ADE parse completed")
    print(f"Input: {input_pdf}")
    print(f"Output directory: {output_dir}")
    print(f"Markdown: {markdown_path}")
    print(f"Raw JSON: {raw_json_path}")
    print(f"Chunks JSON: {chunks_path}")
    print(f"Summary: {summary_path}")
    print(f"Splits: {len(parse_result.splits or [])}")
    print(f"Chunks: {len(parse_result.chunks or [])}")
    print(f"Groundings: {len(parse_result.grounding or {}) if parse_result.grounding else 0}")


if __name__ == "__main__":
    main()
