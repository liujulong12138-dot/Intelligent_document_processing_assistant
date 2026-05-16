from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import fitz


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PDF_PATH = PROJECT_ROOT / "document" / "test.pdf"
DEFAULT_PARSE_JSON_PATH = PROJECT_ROOT / "data" / "parsed" / "test" / "test_parse_response.json"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data" / "parsed" / "test" / "visualized"

CHUNK_TYPE_COLORS = {
    "text": (40 / 255, 167 / 255, 69 / 255),
    "table": (0 / 255, 123 / 255, 255 / 255),
    "figure": (255 / 255, 0 / 255, 255 / 255),
    "marginalia": (111 / 255, 66 / 255, 193 / 255),
    "logo": (144 / 255, 238 / 255, 144 / 255),
    "card": (255 / 255, 165 / 255, 0 / 255),
    "form": (220 / 255, 20 / 255, 60 / 255),
    "unknown": (128 / 255, 128 / 255, 128 / 255),
}


def normalize_chunk_type(chunk_type: str | None) -> str:
    if not chunk_type:
        return "unknown"
    normalized = chunk_type.strip()
    if normalized.startswith("chunk"):
        normalized = normalized.removeprefix("chunk")
        normalized = normalized[:1].lower() + normalized[1:]
    return normalized.lower()


def rect_from_normalized_box(page: fitz.Page, box: dict[str, float]) -> fitz.Rect:
    width = page.rect.width
    height = page.rect.height
    return fitz.Rect(
        box["left"] * width,
        box["top"] * height,
        box["right"] * width,
        box["bottom"] * height,
    )


def chunk_label(index: int, chunk: dict[str, Any]) -> str:
    chunk_type = normalize_chunk_type(chunk.get("type"))
    chunk_id = str(chunk.get("id", ""))[:8]
    return f"{index:02d} {chunk_type} {chunk_id}"


def annotate_page(page: fitz.Page, chunks: list[dict[str, Any]]) -> int:
    annotated_count = 0
    for index, chunk in enumerate(chunks, start=1):
        grounding = chunk.get("grounding") or {}
        if grounding.get("page") != page.number:
            continue

        box = grounding.get("box")
        if not box:
            continue

        chunk_type = normalize_chunk_type(chunk.get("type"))
        color = CHUNK_TYPE_COLORS.get(chunk_type, CHUNK_TYPE_COLORS["unknown"])
        rect = rect_from_normalized_box(page, box)
        label = chunk_label(index, chunk)

        page.draw_rect(rect, color=color, width=1.6)

        label_rect = fitz.Rect(
            rect.x0,
            max(0, rect.y0 - 13),
            min(page.rect.width, rect.x0 + max(78, len(label) * 4.8)),
            rect.y0,
        )
        page.draw_rect(label_rect, color=color, fill=color)
        page.insert_textbox(
            label_rect,
            label,
            fontsize=6.5,
            color=(1, 1, 1),
            align=fitz.TEXT_ALIGN_LEFT,
        )

        annotated_count += 1
    return annotated_count


def export_page_previews(pdf_path: Path, output_dir: Path, zoom: float = 1.5) -> list[Path]:
    preview_paths: list[Path] = []
    with fitz.open(pdf_path) as document:
        matrix = fitz.Matrix(zoom, zoom)
        for page in document:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            preview_path = output_dir / f"page_{page.number + 1}_annotated.png"
            pix.save(preview_path)
            preview_paths.append(preview_path)
    return preview_paths


def create_annotated_pdf(
    pdf_path: Path = DEFAULT_PDF_PATH,
    parse_json_path: Path = DEFAULT_PARSE_JSON_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)

    parse_data = json.loads(parse_json_path.read_text(encoding="utf-8"))
    chunks = parse_data.get("chunks") or []

    output_pdf_path = output_dir / f"{pdf_path.stem}_ade_chunks_annotated.pdf"
    counts_by_page: dict[int, int] = {}

    with fitz.open(pdf_path) as document:
        for page in document:
            counts_by_page[page.number + 1] = annotate_page(page, chunks)
        document.save(output_pdf_path, garbage=4, deflate=True)

    preview_paths = export_page_previews(output_pdf_path, output_dir)

    report = {
        "input_pdf": str(pdf_path),
        "parse_json": str(parse_json_path),
        "output_pdf": str(output_pdf_path),
        "preview_images": [str(path) for path in preview_paths],
        "total_chunks": len(chunks),
        "counts_by_page": counts_by_page,
        "legend": {
            "text": "green",
            "figure": "magenta",
            "table": "blue",
            "unknown": "gray",
        },
    }
    (output_dir / "visualization_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return report


def main() -> None:
    report = create_annotated_pdf()
    print("ADE chunk visualization completed")
    print(f"Input PDF: {report['input_pdf']}")
    print(f"Output PDF: {report['output_pdf']}")
    print(f"Total chunks: {report['total_chunks']}")
    print(f"Counts by page: {report['counts_by_page']}")
    print("Preview images:")
    for path in report["preview_images"]:
        print(f"  {path}")


if __name__ == "__main__":
    main()
