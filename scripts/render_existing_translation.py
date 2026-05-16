from __future__ import annotations

import json
from pathlib import Path

from translate_ade_chunks import (
    DEFAULT_OUTPUT_DIR,
    DEFAULT_PDF_PATH,
    TERM_CONCEPT_EXPLANATIONS,
    TERM_EXPLANATIONS_PATH,
    export_pdf_previews,
    write_layout_html,
    write_markdown_report,
    write_overlay_pdf,
)


TRANSLATION_JSON_PATH = DEFAULT_OUTPUT_DIR / "test_translation.json"


def main() -> None:
    TERM_EXPLANATIONS_PATH.write_text(
        json.dumps(TERM_CONCEPT_EXPLANATIONS, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    data = json.loads(TRANSLATION_JSON_PATH.read_text(encoding="utf-8"))
    translations = data.get("chunk_translations") or []
    context = data.get("context") or {}

    md_path = DEFAULT_OUTPUT_DIR / "test_translation.md"
    html_path = DEFAULT_OUTPUT_DIR / "test_translation_layout.html"
    pdf_path = DEFAULT_OUTPUT_DIR / "test_translation_overlay.pdf"

    write_markdown_report(md_path, context, translations)
    write_layout_html(html_path, DEFAULT_PDF_PATH, translations)
    write_overlay_pdf(DEFAULT_PDF_PATH, pdf_path, translations)
    preview_paths = export_pdf_previews(pdf_path, DEFAULT_OUTPUT_DIR)

    report = {
        "json": str(TRANSLATION_JSON_PATH),
        "markdown": str(md_path),
        "layout_html": str(html_path),
        "overlay_pdf": str(pdf_path),
        "preview_images": [str(path) for path in preview_paths],
        "translated_chunks": len(translations),
        "render_only": True,
    }
    (DEFAULT_OUTPUT_DIR / "translation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
