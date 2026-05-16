from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import fitz
from dotenv import load_dotenv
from landingai_ade import LandingAIADE

import parse_ade_test
import translate_ade_chunks as translator


PROJECT_ROOT = Path(__file__).resolve().parents[1]
LEGACY_ENV_PATH = Path(r"D:\python_project\ocr\class_code\L9\.env")


def log(message: str) -> None:
    safe_message = str(message).encode("ascii", errors="backslashreplace").decode("ascii")
    print(safe_message, flush=True)


def safe_log_preview(text: str, limit: int = 80) -> str:
    preview = " ".join(str(text or "").split())[:limit]
    return preview.encode("ascii", errors="backslashreplace").decode("ascii")


def load_environment() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if LEGACY_ENV_PATH.exists():
        load_dotenv(LEGACY_ENV_PATH, override=False)


def doc_id_for(pdf_path: Path, max_pages: int | None) -> str:
    if max_pages:
        return f"{pdf_path.stem}_pages_1_{max_pages}"
    return pdf_path.stem


def create_working_pdf(pdf_path: Path, output_dir: Path, max_pages: int | None) -> Path:
    if not max_pages:
        return pdf_path

    output_dir.mkdir(parents=True, exist_ok=True)
    working_pdf = output_dir / f"{pdf_path.stem}_pages_1_{max_pages}.pdf"
    with fitz.open(pdf_path) as source, fitz.open() as target:
        end_page = min(max_pages, len(source))
        target.insert_pdf(source, from_page=0, to_page=end_page - 1)
        target.save(working_pdf, garbage=4, deflate=True)
    return working_pdf


def save_parse_outputs(parse_result: Any, input_pdf: Path, output_dir: Path, doc_id: str) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_json_path = output_dir / f"{doc_id}_parse_response.json"
    markdown_path = output_dir / f"{doc_id}.md"
    chunks_path = output_dir / f"{doc_id}_chunks.json"
    summary_path = output_dir / "summary.json"

    raw_json_path.write_text(parse_result.model_dump_json(indent=2), encoding="utf-8")
    markdown_path.write_text(parse_result.markdown, encoding="utf-8")
    chunks_payload = [
        chunk.model_dump(mode="json") if hasattr(chunk, "model_dump") else dict(chunk)
        for chunk in (parse_result.chunks or [])
    ]
    chunks_path.write_text(json.dumps(chunks_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_path.write_text(
        json.dumps(parse_ade_test.build_summary(parse_result, input_pdf), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "raw_json": raw_json_path,
        "markdown": markdown_path,
        "chunks": chunks_path,
        "summary": summary_path,
    }


def parse_document(
    *,
    input_pdf: Path,
    output_dir: Path,
    doc_id: str,
    force: bool,
) -> dict[str, Path]:
    existing_raw = output_dir / f"{doc_id}_parse_response.json"
    existing_summary = output_dir / "summary.json"
    if existing_raw.exists() and existing_summary.exists() and not force:
        log(f"[parse] Reusing existing ADE output: {existing_raw}")
        return {
            "raw_json": existing_raw,
            "markdown": output_dir / f"{doc_id}.md",
            "chunks": output_dir / f"{doc_id}_chunks.json",
            "summary": existing_summary,
        }

    api_key = os.getenv("VISION_AGENT_API_KEY")
    if not api_key:
        raise RuntimeError("Missing VISION_AGENT_API_KEY.")

    log(f"[parse] Calling ADE for {input_pdf.name}...")
    started = time.time()
    client = LandingAIADE(apikey=api_key)
    parse_result = client.parse(document=input_pdf, split="page", model="dpt-2-latest")
    outputs = save_parse_outputs(parse_result, input_pdf, output_dir, doc_id)
    log(
        f"[parse] Done in {time.time() - started:.1f}s. "
        f"pages={len(parse_result.splits or [])}, chunks={len(parse_result.chunks or [])}"
    )
    return outputs


def selected_chunks(parse_data: dict[str, Any], max_pages: int | None) -> list[dict[str, Any]]:
    chunks = parse_data.get("chunks") or []
    if not max_pages:
        return chunks
    selected = []
    for chunk in chunks:
        page = ((chunk.get("grounding") or {}).get("page") or 0)
        if page < max_pages:
            selected.append(chunk)
    return selected


def collect_unique_terms(translations: list[dict[str, Any]]) -> dict[str, str]:
    terms: dict[str, str] = {}
    for item in translations:
        for term in item.get("special_terms") or []:
            name = str(term.get("term") or "").strip()
            if name and name not in terms:
                terms[name] = str(term.get("translation") or "").strip()
    return terms


def collect_unique_term_notes(translations: list[dict[str, Any]]) -> dict[str, str]:
    notes: dict[str, str] = {}
    for item in translations:
        for term in item.get("special_terms") or []:
            name = str(term.get("term") or "").strip()
            if not name or name in notes:
                continue
            note = (
                term.get("concept_explanation")
                or term.get("explanation")
                or term.get("note")
                or ""
            )
            notes[name] = str(note).strip()
    return notes


def fallback_concept_explanation(term: str, translation: str, note: str) -> str:
    cleaned_note = " ".join(str(note or "").split())
    if cleaned_note:
        for sentence in re.split(r"[。；;]", cleaned_note):
            candidate = sentence.strip(" ，,")
            if not candidate:
                continue
            for marker in ("，中文", "；中文", "，中英", "，首次", "；首次", "，不", "；不", "，须", "；须", "，需", "；需"):
                if marker in candidate:
                    candidate = candidate.split(marker, 1)[0].strip(" ，,")
            if len(candidate) >= 6:
                return candidate + "。"
    if translation:
        return f"{term}（{translation}）是本文档中的专有名称或专业术语。"
    return f"{term} 是本文档中的专有名称或专业术语。"


def generate_concept_explanations(
    *,
    client: Any,
    model: str,
    context: dict[str, Any],
    translations: list[dict[str, Any]],
) -> dict[str, str]:
    terms = collect_unique_terms(translations)
    if not terms:
        return {}
    term_notes = collect_unique_term_notes(translations)

    known = {
        term: explanation
        for term, explanation in translator.TERM_CONCEPT_EXPLANATIONS.items()
        if term in terms
    }
    unknown = {term: translation for term, translation in terms.items() if term not in known}
    if not unknown:
        return known

    if len(unknown) > 80:
        log(f"[terms] {len(unknown)} unknown terms; using local concept fallback instead of one large API call.")
        generated = {
            term: fallback_concept_explanation(term, translation, term_notes.get(term, ""))
            for term, translation in unknown.items()
        }
        return {**known, **generated}

    system_prompt = (
        "你是面向普通商业读者的术语解释助手。请解释术语本身是什么，"
        "不要解释为什么这样翻译，也不要写翻译策略。必须输出 JSON 对象。"
    )
    user_prompt = f"""
请为以下术语生成中文概念解释。

要求：
1. 每个术语一句话，说明“它是什么”。
2. 语言简单，适合用户对照阅读文档。
3. 不要写“首次出现”“根据上下文”“应保留英文”等翻译策略。
4. 输出 JSON，key 为术语原文，value 为中文概念解释。

文档理解：
{json.dumps(context, ensure_ascii=False)}

术语列表：
{json.dumps(unknown, ensure_ascii=False, indent=2)}
"""
    try:
        generated = translator.call_qwen_json(client, model, system_prompt, user_prompt)
    except Exception as exc:
        log(f"[terms] Concept explanation generation failed; using fallback explanations: {exc}")
        generated = {
            term: (
                f"{translation}是本文档中的业务或财务术语，用于指代 {term} 相关的概念。"
                if translation
                else f"{term} 是本文档中的业务或财务术语。"
            )
            for term, translation in unknown.items()
        }
    explanations = {**known}
    for term, explanation in generated.items():
        explanations[str(term)] = str(explanation)
    return explanations


def apply_term_explanations(
    translations: list[dict[str, Any]],
    explanations: dict[str, str],
) -> None:
    for item in translations:
        for term in item.get("special_terms") or []:
            name = str(term.get("term") or "")
            if name in explanations:
                term["concept_explanation"] = explanations[name]


def translate_and_render(
    *,
    working_pdf: Path,
    parse_json_path: Path,
    output_dir: Path,
    doc_id: str,
    max_pages: int | None,
    max_new_chunks: int | None,
    skip_finalize: bool,
    force: bool,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    translation_json = output_dir / f"{doc_id}_translation.json"
    partial_json = output_dir / f"{doc_id}_translation.partial.json"

    parse_data = json.loads(parse_json_path.read_text(encoding="utf-8"))
    chunks = selected_chunks(parse_data, max_pages)
    if translation_json.exists() and not force:
        log(f"[translate] Reusing existing translation: {translation_json}")
        payload = json.loads(translation_json.read_text(encoding="utf-8"))
        context = payload.get("context") or {}
        translations = payload.get("chunk_translations") or []
        model = payload.get("model") or "unknown"
    else:
        client, model = translator.qwen_client()
        if partial_json.exists() and not force:
            log(f"[translate] Resuming partial translation: {partial_json}")
            partial_payload = json.loads(partial_json.read_text(encoding="utf-8"))
            context = partial_payload.get("context") or {}
            translations = partial_payload.get("chunk_translations") or []
            if partial_payload.get("model"):
                model = partial_payload["model"]
        else:
            log(f"[translate] Building context with {model}...")
            context = translator.build_document_context(client, model, parse_data)
            translations = []

        completed_ids = {
            item.get("chunk_id")
            for item in translations
            if item.get("chunk_id")
        }
        new_chunks = 0

        for index, chunk in enumerate(chunks, start=1):
            if chunk.get("id") in completed_ids:
                log(f"[translate] {index}/{len(chunks)} reused chunk={chunk.get('id')}")
                continue
            if max_new_chunks is not None and new_chunks >= max_new_chunks:
                log(f"[translate] Reached max_new_chunks={max_new_chunks}; pausing before chunk {index}.")
                break

            text_preview = safe_log_preview(translator.chunk_text(chunk))
            log(f"[translate] {index}/{len(chunks)} chunk={chunk.get('id')} {text_preview}")
            translations.append(
                translator.translate_one_chunk(client, model, chunk, index, chunks, context)
            )
            new_chunks += 1
            completed_ids.add(chunk.get("id"))
            partial_payload = {
                "input_pdf": str(working_pdf),
                "parse_json": str(parse_json_path),
                "model": model,
                "context": context,
                "chunk_translations": translations,
                "max_pages": max_pages,
            }
            partial_json.write_text(
                json.dumps(partial_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        if len(translations) < len(chunks) or skip_finalize:
            report = {
                "doc_id": doc_id,
                "working_pdf": str(working_pdf),
                "partial_translation": str(partial_json),
                "translated_chunks": len(translations),
                "total_chunks": len(chunks),
                "max_pages": max_pages,
                "model": model,
                "finalized": False,
            }
            (output_dir / "pipeline_report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            log("[translate] Partial progress saved")
            log(json.dumps(report, ensure_ascii=False, indent=2))
            return report

        log("[terms] Generating concept explanations...")
        explanations = generate_concept_explanations(
            client=client,
            model=model,
            context=context,
            translations=translations,
        )
        apply_term_explanations(translations, explanations)
        (output_dir / "term_explanations.json").write_text(
            json.dumps(explanations, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        payload = {
            "input_pdf": str(working_pdf),
            "parse_json": str(parse_json_path),
            "model": model,
            "context": context,
            "chunk_translations": translations,
            "max_pages": max_pages,
        }
        translation_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    translator.DEFAULT_OUTPUT_DIR = output_dir
    translator.TERM_EXPLANATIONS_PATH = output_dir / "term_explanations.json"

    markdown_path = output_dir / f"{doc_id}_translation.md"
    html_path = output_dir / f"{doc_id}_translation_layout.html"
    pdf_path = output_dir / f"{doc_id}_translation_overlay.pdf"
    translator.write_markdown_report(markdown_path, context, translations)
    translator.write_layout_html(html_path, working_pdf, translations)
    translator.write_overlay_pdf(working_pdf, pdf_path, translations)
    preview_paths = translator.export_pdf_previews(pdf_path, output_dir)

    report = {
        "doc_id": doc_id,
        "working_pdf": str(working_pdf),
        "translation_json": str(translation_json),
        "translation_markdown": str(markdown_path),
        "layout_html": str(html_path),
        "overlay_pdf": str(pdf_path),
        "preview_images": [str(path) for path in preview_paths],
        "translated_chunks": len(translations),
        "max_pages": max_pages,
        "model": model,
    }
    (output_dir / "pipeline_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return report


def run_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    load_environment()
    input_pdf = Path(args.input).resolve()
    doc_id = args.doc_id or doc_id_for(input_pdf, args.max_pages)
    parsed_dir = PROJECT_ROOT / "data" / "parsed" / doc_id
    translated_dir = PROJECT_ROOT / "data" / "translated" / doc_id
    working_pdf = create_working_pdf(input_pdf, parsed_dir, args.max_pages)

    parse_outputs = parse_document(
        input_pdf=working_pdf,
        output_dir=parsed_dir,
        doc_id=doc_id,
        force=args.force_parse,
    )
    translation_report = translate_and_render(
        working_pdf=working_pdf,
        parse_json_path=parse_outputs["raw_json"],
        output_dir=translated_dir,
        doc_id=doc_id,
        max_pages=args.max_pages,
        max_new_chunks=args.max_new_chunks,
        skip_finalize=args.skip_finalize,
        force=args.force_translate,
    )
    report = {
        "doc_id": doc_id,
        "source_pdf": str(input_pdf),
        "working_pdf": str(working_pdf),
        "parsed": {key: str(value) for key, value in parse_outputs.items()},
        "translated": translation_report,
    }
    (translated_dir / "pipeline_summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log("[done] Pipeline completed")
    log(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ADE parse, Qwen translation, and layout rendering for a PDF.")
    parser.add_argument("--input", required=True, help="PDF path")
    parser.add_argument("--doc-id", default=None, help="output document id")
    parser.add_argument("--max-pages", type=int, default=None, help="only process the first N pages for smoke tests")
    parser.add_argument("--force-parse", action="store_true", help="re-run ADE even if parsed output exists")
    parser.add_argument("--force-translate", action="store_true", help="re-run Qwen translation even if output exists")
    parser.add_argument("--max-new-chunks", type=int, default=None, help="translate at most N new chunks, then save partial progress")
    parser.add_argument("--skip-finalize", action="store_true", help="do not render final outputs after translating")
    args = parser.parse_args()
    run_pipeline(args)


if __name__ == "__main__":
    main()
