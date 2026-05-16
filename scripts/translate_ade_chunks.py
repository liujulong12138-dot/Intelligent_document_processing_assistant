from __future__ import annotations

import argparse
import json
import os
import re
import textwrap
import time
from html import unescape as html_unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import fitz
from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PDF_PATH = PROJECT_ROOT / "document" / "test.pdf"
DEFAULT_PARSE_JSON_PATH = PROJECT_ROOT / "data" / "parsed" / "test" / "test_parse_response.json"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "data" / "translated" / "test"
LEGACY_ENV_PATH = Path(r"D:\python_project\ocr\class_code\L9\.env")
QWEN_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
PARTIAL_TRANSLATION_PATH = DEFAULT_OUTPUT_DIR / "test_translation.partial.json"
PROGRESS_PATH = DEFAULT_OUTPUT_DIR / "translation_progress.json"
TERM_EXPLANATIONS_PATH = DEFAULT_OUTPUT_DIR / "term_explanations.json"
FONT_PATHS = [
    Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf"),
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
]
BOLD_FONT_PATHS = [
    Path(r"C:\Windows\Fonts\msyhbd.ttc"),
    Path(r"C:\Windows\Fonts\simsunb.ttf"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf"),
]

TERM_CONCEPT_EXPLANATIONS = {
    "Pay-in-5": "一种五期分期付款方案，通常允许消费者在购买时先支付一部分金额，之后按固定周期继续支付剩余款项。",
    "BNPL": "Buy Now, Pay Later 的缩写，中文常译为“先买后付”，是一种允许顾客先获得商品或服务、之后再分期或延期付款的购物和消费金融模式。",
    "Sezzle Canada Visa": "Sezzle 在加拿大场景下推出的 Visa 虚拟支付卡，用于把 Sezzle 的分期付款能力接入支持 Visa 的商户支付流程。",
    "Sezzle Mobile Plan": "Sezzle 推出的移动通信套餐产品，将无线通信服务与其会员或金融科技产品组合结合起来。",
    "AT&T": "美国主要电信运营商之一，提供移动网络、宽带和通信服务；本文中指 Sezzle 移动套餐使用的网络基础设施。",
    "Virtual Card": "虚拟卡是一种没有实体塑料卡片的数字支付卡，可添加到手机钱包或在线支付场景中使用。",
    "Enhanced Long-Term Lending": "增强型长期信贷服务，指面向较大金额或较长期限消费的分期/贷款能力，期限通常比短期 BNPL 更长。",
    "2Q26": "财务和业务披露中常用的季度缩写，表示 2026 年第二季度。",
    "Sezzle Anywhere": "Sezzle 的会员或跨场景支付服务名称，通常表示用户可在更广泛的商户或场景中使用 Sezzle 的支付能力。",
    "APR": "Annual Percentage Rate 的缩写，中文为年化利率，用来表示贷款或分期付款在一年维度上的综合利率成本。",
    "long-term lending partner": "长期信贷合作伙伴，通常指与平台合作、提供较长期贷款或分期资金支持的持牌金融机构或合作方。",
    "underwriting": "在信贷语境中指信贷审批或风险评估，即判断用户是否符合授信条件、可获得多少额度以及风险水平如何。",
    "operating leverage": "运营杠杆效应，指当业务规模增长时，固定成本被更多收入分摊，从而可能带来利润率或经营效率提升。",
    "AI Support Chatbot": "AI 客服聊天机器人，用人工智能自动回答用户问题、处理常见客服请求，并减少人工客服介入。",
    "AI Shopping Assistant": "AI 购物助手，用人工智能理解用户需求、推荐商品或辅助完成购物决策。",
    "AI Chargeback Agent": "AI 争议处理代理，用人工智能辅助处理支付拒付、退款争议或交易纠纷，提高审核效率。",
    "Sezzle Codebox": "Sezzle 内部的开发或代码协作平台，用于支持工程团队更快构建、测试和交付软件功能。",
    "Sezzle Intelligence Assistant (SIA)": "Sezzle 的智能分析助手，用于汇总业务数据、提供洞察，并帮助团队更快做出运营或管理决策。",
    "Support AutoQA Tool": "客服自动质检工具，用于自动评估客服工单或对话质量，帮助发现合规、体验和留存相关问题。",
    "Sezzle Forge": "Sezzle 的企业知识或内部协作平台，用于沉淀公司知识、流程和信息，帮助员工更快获取决策所需内容。",
}


def load_environment() -> None:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if LEGACY_ENV_PATH.exists():
        load_dotenv(LEGACY_ENV_PATH, override=False)


def strip_anchor(markdown: str) -> str:
    return re.sub(r"<a id='[^']+'></a>\s*", "", markdown).strip()


def remove_code_fence(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def parse_json_response(text: str) -> dict[str, Any]:
    cleaned = remove_code_fence(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def compact_text(text: str, limit: int = 8000) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "\n\n[内容过长，已截断用于上下文理解]"


def chunk_text(chunk: dict[str, Any]) -> str:
    return strip_anchor(chunk.get("markdown", ""))


def normalize_chunk_type(chunk_type: str | None) -> str:
    if not chunk_type:
        return "unknown"
    normalized = chunk_type.strip()
    if normalized.startswith("chunk"):
        normalized = normalized.removeprefix("chunk")
        normalized = normalized[:1].lower() + normalized[1:]
    return normalized.lower()


def get_font_path() -> Path | None:
    for path in FONT_PATHS:
        if path.exists():
            return path
    return None


def get_bold_font_path() -> Path | None:
    for path in BOLD_FONT_PATHS:
        if path.exists():
            return path
    return get_font_path()


def qwen_client() -> tuple[OpenAI, str]:
    api_key = os.getenv("QWEN_API_KEY")
    if not api_key:
        raise RuntimeError("未找到 QWEN_API_KEY。请在项目 .env 或 L9/.env 中配置。")
    model = os.getenv("QWEN_TRANSLATION_MODEL") or os.getenv("QWEN_MODEL") or "qwen-plus"
    return OpenAI(api_key=api_key, base_url=QWEN_BASE_URL), model


def call_qwen_json(client: OpenAI, model: str, system_prompt: str, user_prompt: str) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.2,
                response_format={"type": "json_object"},
                timeout=180,
            )
            content = response.choices[0].message.content or "{}"
            return parse_json_response(content)
        except (APITimeoutError, APIConnectionError, RateLimitError) as exc:
            last_error = exc
            wait_seconds = min(8 * attempt, 20)
            log_progress(
                f"[qwen] attempt {attempt}/3 failed: {type(exc).__name__}. "
                f"Retrying in {wait_seconds}s..."
            )
            time.sleep(wait_seconds)
    if last_error:
        raise last_error
    raise RuntimeError("Qwen call failed without an exception.")


def log_progress(message: str) -> None:
    print(message, flush=True)


def save_progress(
    *,
    stage: str,
    model: str,
    total_chunks: int,
    completed_chunks: int,
    current_chunk_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "stage": stage,
        "model": model,
        "total_chunks": total_chunks,
        "completed_chunks": completed_chunks,
        "current_chunk_id": current_chunk_id,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if extra:
        payload.update(extra)
    PROGRESS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def save_partial_payload(
    *,
    model: str,
    context: dict[str, Any],
    translations: list[dict[str, Any]],
) -> None:
    payload = {
        "input_pdf": str(DEFAULT_PDF_PATH),
        "parse_json": str(DEFAULT_PARSE_JSON_PATH),
        "model": model,
        "context": context,
        "chunk_translations": translations,
    }
    PARTIAL_TRANSLATION_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_partial_payload() -> dict[str, Any] | None:
    if not PARTIAL_TRANSLATION_PATH.exists():
        return None
    return json.loads(PARTIAL_TRANSLATION_PATH.read_text(encoding="utf-8"))


def load_completed_translations(model: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    partial = load_partial_payload()
    if partial and partial.get("model") == model:
        return partial.get("context"), partial.get("chunk_translations") or []
    final_path = DEFAULT_OUTPUT_DIR / "test_translation.json"
    if final_path.exists():
        final = json.loads(final_path.read_text(encoding="utf-8"))
        if final.get("model") == model:
            return final.get("context"), final.get("chunk_translations") or []
    return None, []


def build_document_context(client: OpenAI, model: str, parse_data: dict[str, Any]) -> dict[str, Any]:
    markdown = parse_data.get("markdown", "")
    chunks = parse_data.get("chunks") or []
    chunk_outline = []
    for index, chunk in enumerate(chunks, start=1):
        chunk_outline.append(
            {
                "index": index,
                "id": chunk.get("id"),
                "type": chunk.get("type"),
                "page": (chunk.get("grounding") or {}).get("page"),
                "text": chunk_text(chunk),
            }
        )

    system_prompt = (
        "你是严谨的金融科技文档翻译顾问。请先理解整份文档，再抽取翻译所需上下文。"
        "必须输出 JSON，不要输出 Markdown。"
    )
    user_prompt = f"""
请根据以下 ADE 解析出的文档内容，生成翻译前的上下文理解。

任务要求：
1. 总结文档主题、所属领域、目标读者和语气风格。
2. 判断文档中可能影响翻译的业务背景。
3. 抽取专有名词、产品名、缩写、品牌词和不宜直接意译的表达。
4. 对类似 Pay-in-5 这类专有名词，保留英文原名，提供中文试译，并标记为 special_term。
5. 输出 JSON，字段必须包含：
   - document_summary
   - domain_understanding
   - translation_style
   - glossary: 数组，每项包含 term, suggested_translation, handling, reason
   - translation_notes

文档 Markdown：
{compact_text(markdown)}

chunk 概览：
{json.dumps(chunk_outline, ensure_ascii=False)[:12000]}
"""
    return call_qwen_json(client, model, system_prompt, user_prompt)


def translate_one_chunk(
    client: OpenAI,
    model: str,
    chunk: dict[str, Any],
    index: int,
    chunks: list[dict[str, Any]],
    context: dict[str, Any],
) -> dict[str, Any]:
    source_text = chunk_text(chunk)
    before = chunk_text(chunks[index - 2]) if index >= 2 else ""
    after = chunk_text(chunks[index]) if index < len(chunks) else ""
    grounding = chunk.get("grounding") or {}

    system_prompt = (
        "你是专业的英文到中文文档翻译 Agent。翻译必须自然、连贯，并尊重整份文档上下文。"
        "必须输出 JSON，不要输出 Markdown。"
    )
    user_prompt = f"""
请翻译当前 chunk。

翻译规则：
1. 输出简体中文，保持商业演示文档的简洁、自然和专业。
2. 不要孤立翻译，要结合文档总结、术语表、前后 chunk 上下文。
3. 专有名词、产品名、品牌名、功能名需要保留英文原文。可以给中文试译，但格式建议为“英文原名（中文试译）”。
4. 对 Pay-in-5、Virtual Card、Sezzle Mobile Plan、Enhanced Long-Term Lending、AI Chargeback Agent 等独特名称，必须在 special_terms 中标出。
5. 金额、数字、百分比、脚注编号、品牌名、网络名、产品名不要改错。
6. 如果当前 chunk 是图像/截图说明，也要翻译其中识别出的文字，并保留“这是图片区域”的理解。
7. 输出 JSON，字段必须包含：
   - chunk_id
   - chunk_index
   - chunk_type
   - page
   - source_text
   - translated_text
   - bilingual_text
   - special_terms: 数组，每项包含 term, translation, note
   - translation_notes
   - quality_flags

文档级上下文：
{json.dumps(context, ensure_ascii=False)}

前一个 chunk：
{before}

当前 chunk 元信息：
{json.dumps({
    "id": chunk.get("id"),
    "index": index,
    "type": chunk.get("type"),
    "page": grounding.get("page"),
    "grounding": grounding,
}, ensure_ascii=False)}

当前 chunk 原文：
{source_text}

后一个 chunk：
{after}
"""
    result = call_qwen_json(client, model, system_prompt, user_prompt)
    result.setdefault("chunk_id", chunk.get("id"))
    result.setdefault("chunk_index", index)
    result.setdefault("chunk_type", chunk.get("type"))
    result.setdefault("page", grounding.get("page"))
    result.setdefault("source_text", source_text)
    result["grounding"] = grounding
    return result


def write_markdown_report(
    output_path: Path,
    context: dict[str, Any],
    translations: list[dict[str, Any]],
) -> None:
    lines = [
        "# test.pdf 翻译结果",
        "",
        "## 文档级理解",
        "",
        json.dumps(context, ensure_ascii=False, indent=2),
        "",
        "## Chunk 对照翻译",
        "",
    ]
    for item in translations:
        lines.extend(
            [
                f"### Chunk {item.get('chunk_index')} / Page {(item.get('page') or 0) + 1} / {item.get('chunk_type')}",
                "",
                f"**Chunk ID**: `{item.get('chunk_id')}`",
                "",
                "**原文**",
                "",
                item.get("source_text", ""),
                "",
                "**译文**",
                "",
                item.get("translated_text", ""),
                "",
            ]
        )
        special_terms = item.get("special_terms") or []
        if special_terms:
            lines.extend(
                [
                    "**专有名词处理**",
                    "",
                    json.dumps(special_terms, ensure_ascii=False, indent=2),
                    "",
                ]
            )
    output_path.write_text("\n".join(lines), encoding="utf-8")


def html_escape(text: Any) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


TABLE_FRAGMENT_RE = re.compile(r"(<table\b[\s\S]*?</table>)", re.IGNORECASE)
TABLE_ROW_RE = re.compile(r"<tr\b[^>]*>([\s\S]*?)</tr>", re.IGNORECASE)
TABLE_CELL_RE = re.compile(r"<t[dh]\b(?P<attrs>[^>]*)>(?P<body>[\s\S]*?)</t[dh]>", re.IGNORECASE)
TABLE_COLSPAN_RE = re.compile(r"colspan\s*=\s*['\"]?(\d+)", re.IGNORECASE)
HTML_TAG_RE = re.compile(r"<[^>]+>")


def has_table_markup(text: Any) -> bool:
    return bool(TABLE_FRAGMENT_RE.search(str(text or "")))


class TableHTMLSanitizer(HTMLParser):
    allowed_tags = {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption", "br"}
    allowed_attrs = {
        "table": {"id"},
        "td": {"id", "colspan", "rowspan"},
        "th": {"id", "colspan", "rowspan"},
    }
    numeric_attrs = {"colspan", "rowspan"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.parts: list[str] = []
        self.open_tags: list[str] = []

    def clean_attrs(self, tag: str, attrs: list[tuple[str, str | None]]) -> str:
        allowed = self.allowed_attrs.get(tag, set())
        cleaned: list[str] = []
        for name, value in attrs:
            name = name.lower()
            if name not in allowed or value is None:
                continue
            value = value.strip()
            if name in self.numeric_attrs:
                if not re.fullmatch(r"\d{1,2}", value):
                    continue
                value = str(max(1, min(20, int(value))))
            elif name == "id":
                value = re.sub(r"[^0-9A-Za-z_-]", "", value)[:80]
                if not value:
                    continue
            cleaned.append(f'{name}="{html_escape(value)}"')
        return (" " + " ".join(cleaned)) if cleaned else ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag not in self.allowed_tags:
            return
        if tag == "br":
            self.parts.append("<br>")
            return
        self.parts.append(f"<{tag}{self.clean_attrs(tag, attrs)}>")
        self.open_tags.append(tag)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag not in self.allowed_tags or tag == "br" or tag not in self.open_tags:
            return
        while self.open_tags:
            current = self.open_tags.pop()
            self.parts.append(f"</{current}>")
            if current == tag:
                break

    def handle_data(self, data: str) -> None:
        self.parts.append(html_escape(data))

    def handle_entityref(self, name: str) -> None:
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9]+", name):
            self.parts.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if re.fullmatch(r"x?[0-9A-Fa-f]+", name):
            self.parts.append(f"&#{name};")

    def render(self) -> str:
        while self.open_tags:
            self.parts.append(f"</{self.open_tags.pop()}>")
        return "".join(self.parts)


def sanitize_table_fragment(fragment: str) -> str:
    sanitizer = TableHTMLSanitizer()
    sanitizer.feed(fragment)
    sanitizer.close()
    rendered = sanitizer.render()
    if "<table" not in rendered or "</table>" not in rendered:
        return f"<div class='zh-text'>{html_escape(fragment)}</div>"
    return f"<div class='translated-table-wrap'>{rendered}</div>"


def render_translated_html(text: Any) -> str:
    value = str(text or "")
    if not has_table_markup(value):
        return f"<div class='zh-text'>{html_escape(value)}</div>"

    rendered: list[str] = []
    for part in TABLE_FRAGMENT_RE.split(value):
        if not part:
            continue
        if TABLE_FRAGMENT_RE.fullmatch(part):
            rendered.append(sanitize_table_fragment(part))
        elif part.strip():
            rendered.append(f"<div class='table-title'>{html_escape(part.strip())}</div>")
    return "\n".join(rendered)


def plain_text_from_html_fragment(fragment: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.IGNORECASE)
    text = HTML_TAG_RE.sub(" ", text)
    return " ".join(html_unescape(text).split())


def is_markdown_separator(line: str) -> bool:
    cells = split_markdown_cells(line)
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", cell.strip() or "") for cell in cells)


def split_markdown_cells(line: str) -> list[str]:
    stripped = line.strip()
    if not stripped:
        return []
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def has_markdown_table(text: Any) -> bool:
    lines = str(text or "").splitlines()
    for index in range(len(lines) - 1):
        if "|" in lines[index] and "|" in lines[index + 1] and is_markdown_separator(lines[index + 1]):
            return True
    return False


def parse_markdown_table(text: Any) -> dict[str, Any]:
    lines = str(text or "").splitlines()
    start = None
    for index in range(len(lines) - 1):
        if "|" in lines[index] and "|" in lines[index + 1] and is_markdown_separator(lines[index + 1]):
            start = index
            break
    if start is None:
        return {"title": "", "rows": [], "notes": ""}

    end = start + 2
    while end < len(lines) and "|" in lines[end].strip():
        end += 1

    title = "\n".join(line for line in lines[:start] if line.strip()).strip()
    notes = "\n".join(line for line in lines[end:] if line.strip()).strip()
    table_lines = [lines[start]] + lines[start + 2 : end]
    rows: list[list[dict[str, Any]]] = []
    for line in table_lines:
        cells = split_markdown_cells(line)
        if cells:
            rows.append([{"text": cell, "colspan": 1} for cell in cells])
    return {"title": title, "rows": rows, "notes": notes}


def has_tabular_text(text: Any) -> bool:
    value = str(text or "")
    return any("\t" in line and len([cell for cell in re.split(r"\t+", line.strip()) if cell.strip()]) > 1 for line in value.splitlines())


def parse_tabular_text(text: Any) -> dict[str, Any]:
    title_lines: list[str] = []
    note_lines: list[str] = []
    rows: list[list[dict[str, Any]]] = []
    in_rows = False

    for line in str(text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            if in_rows:
                note_lines.append("")
            continue
        if "\t" in line:
            cells = [cell.strip() for cell in re.split(r"\t+", stripped) if cell.strip()]
            if len(cells) > 1:
                rows.append([{"text": cell, "colspan": 1} for cell in cells])
                in_rows = True
                continue
        if in_rows:
            rows.append([{"text": stripped, "colspan": 1, "full_row": True}])
        else:
            title_lines.append(stripped)

    return {
        "title": "\n".join(title_lines).strip(),
        "rows": rows,
        "notes": "\n".join(line for line in note_lines if line.strip()).strip(),
    }


def parsed_html_table_rows(text: Any) -> list[list[dict[str, Any]]]:
    rows: list[list[dict[str, Any]]] = []
    for table in TABLE_FRAGMENT_RE.findall(str(text or "")):
        for row_html in TABLE_ROW_RE.findall(table):
            row: list[dict[str, Any]] = []
            for cell in TABLE_CELL_RE.finditer(row_html):
                attrs = cell.group("attrs") or ""
                match = TABLE_COLSPAN_RE.search(attrs)
                colspan = int(match.group(1)) if match else 1
                row.append(
                    {
                        "text": plain_text_from_html_fragment(cell.group("body") or ""),
                        "colspan": max(1, min(20, colspan)),
                    }
                )
            if row:
                rows.append(row)
    return rows


def table_model_from_text(text: Any) -> dict[str, Any]:
    value = str(text or "")
    if has_table_markup(value):
        return {
            "title": text_outside_tables(value),
            "rows": parsed_html_table_rows(value),
            "notes": "",
        }
    if has_markdown_table(value):
        return parse_markdown_table(value)
    if has_tabular_text(value):
        return parse_tabular_text(value)
    return {"title": "", "rows": [], "notes": ""}


def nonempty_text_lines(text: Any) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def merge_source_table_with_translated_labels(item: dict[str, Any]) -> dict[str, Any]:
    source_model = table_model_from_text(item.get("source_text", ""))
    source_rows = source_model.get("rows") or []
    if not source_rows:
        return {"title": "", "rows": [], "notes": ""}

    translated_lines = nonempty_text_lines(item.get("translated_text", ""))
    if len(translated_lines) < len(source_rows):
        return source_model

    labels = translated_lines[-len(source_rows) :]
    title = "\n".join(translated_lines[: -len(source_rows)]).strip() or source_model.get("title", "")
    merged_rows: list[list[dict[str, Any]]] = []
    for label, source_row in zip(labels, source_rows):
        merged_row = [dict(cell) for cell in source_row]
        if merged_row:
            merged_row[0]["text"] = label
        merged_rows.append(merged_row)
    return {"title": title, "rows": merged_rows, "notes": source_model.get("notes", "")}


def parsed_table_rows(text: Any) -> list[list[dict[str, Any]]]:
    return table_model_from_text(text).get("rows") or []


def text_outside_tables(text: Any) -> str:
    pieces = []
    for part in TABLE_FRAGMENT_RE.split(str(text or "")):
        if part.strip() and not has_table_markup(part):
            pieces.append(plain_text_from_html_fragment(part))
    return " ".join(piece for piece in pieces if piece)


def row_width(row: list[dict[str, Any]]) -> int:
    if len(row) == 1 and row[0].get("full_row"):
        return 0
    return sum(int(cell.get("colspan") or 1) for cell in row)


def table_column_count(rows: list[list[dict[str, Any]]]) -> int:
    return max((row_width(row) for row in rows), default=0)


def render_table_rows(rows: list[list[dict[str, Any]]]) -> str:
    if not rows:
        return ""
    target_columns = max(1, table_column_count(rows))
    output = ["<div class='translated-table-wrap'><table>"]
    for row_index, row in enumerate(rows):
        output.append("<tr>")
        if len(row) == 1 and row[0].get("full_row"):
            tag = "th" if row_index == 0 else "td"
            output.append(f"<{tag} colspan=\"{target_columns}\">{html_escape(row[0].get('text'))}</{tag}>")
            output.append("</tr>")
            continue
        used_columns = 0
        for cell in row:
            colspan = max(1, min(20, int(cell.get("colspan") or 1)))
            used_columns += colspan
            tag = "th" if row_index == 0 else "td"
            attr = f' colspan="{colspan}"' if colspan > 1 else ""
            output.append(f"<{tag}{attr}>{html_escape(cell.get('text'))}</{tag}>")
        if used_columns < target_columns:
            output.append(f"<td colspan=\"{target_columns - used_columns}\"></td>")
        output.append("</tr>")
    output.append("</table></div>")
    return "".join(output)


def render_table_model(model: dict[str, Any]) -> str:
    rows = model.get("rows") or []
    parts: list[str] = []
    title = str(model.get("title") or "").strip()
    notes = str(model.get("notes") or "").strip()
    if title:
        parts.append(f"<div class='table-title'>{html_escape(title)}</div>")
    parts.append(render_table_rows(rows))
    if notes:
        parts.append(f"<div class='table-note'>{html_escape(notes)}</div>")
    return "\n".join(part for part in parts if part)


def is_table_item(item: dict[str, Any]) -> bool:
    chunk_type = normalize_chunk_type(str(item.get("chunk_type") or ""))
    values = [
        item.get("translated_text", ""),
        item.get("bilingual_text", ""),
        item.get("source_text", ""),
    ]
    return (
        chunk_type == "table"
        or any(has_table_markup(value) or has_markdown_table(value) or has_tabular_text(value) for value in values)
    )


def best_table_model(item: dict[str, Any]) -> dict[str, Any]:
    translated_model = table_model_from_text(item.get("translated_text", ""))
    if translated_model.get("rows"):
        return translated_model

    merged_model = merge_source_table_with_translated_labels(item)
    if merged_model.get("rows"):
        return merged_model

    for key in ("bilingual_text", "source_text"):
        model = table_model_from_text(item.get(key, ""))
        if model.get("rows"):
            return model

    translated = str(item.get("translated_text") or "").strip()
    if translated:
        rows = [[{"text": line.strip(), "colspan": 1}] for line in translated.splitlines() if line.strip()]
        return {"title": "", "rows": rows, "notes": ""}
    return {"title": "", "rows": [], "notes": ""}


def render_item_html(item: dict[str, Any]) -> str:
    if is_table_item(item):
        model = best_table_model(item)
        if model.get("rows"):
            return render_table_model(model)
    return render_translated_html(item.get("translated_text", ""))


def short_text(text: Any, limit: int = 140) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def collect_terms_by_page(translations: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    terms_by_page: dict[int, dict[str, dict[str, Any]]] = {}
    external_explanations = {}
    if TERM_EXPLANATIONS_PATH.exists():
        external_explanations = json.loads(TERM_EXPLANATIONS_PATH.read_text(encoding="utf-8"))

    for item in translations:
        page = (item.get("grounding") or {}).get("page", item.get("page", 0)) or 0
        terms_by_page.setdefault(page, {})
        for term in item.get("special_terms") or []:
            name = str(term.get("term") or "").strip()
            if not name:
                continue
            if name not in terms_by_page[page]:
                concept_explanation = (
                    external_explanations.get(name)
                    or TERM_CONCEPT_EXPLANATIONS.get(name)
                    or term.get("concept_explanation")
                    or term.get("explanation")
                    or term.get("note")
                    or ""
                )
                terms_by_page[page][name] = {
                    "term": name,
                    "translation": term.get("translation") or "",
                    "concept_explanation": concept_explanation,
                    "note": term.get("note") or "",
                }
    return {page: list(terms.values()) for page, terms in terms_by_page.items()}


def estimate_line_count(text: str, width: float, font_size: float) -> int:
    if not text:
        return 1
    chars_per_line = max(5, int(width / max(font_size * 0.95, 1)))
    total = 0
    for segment in text.splitlines() or [text]:
        segment_length = max(1, len(segment))
        total += max(1, (segment_length + chars_per_line - 1) // chars_per_line)
    return total


def html_block_metrics(text: str, block_width: float, block_height: float) -> tuple[float, float]:
    table_rows = parsed_table_rows(text)
    if table_rows:
        available_width = max(80, block_width - 14)
        total_columns = max(sum(cell["colspan"] for cell in row) for row in table_rows)
        title_text = text_outside_tables(text)

        for font_size in (9.0, 8.4, 7.8, 7.2, 6.6, 6.0, 5.4):
            column_width = max(18, available_width / max(1, total_columns))
            needed_height = 24.0
            if title_text:
                title_lines = estimate_line_count(title_text, available_width, font_size)
                needed_height += title_lines * font_size * 1.35 + 8
            for row in table_rows:
                row_lines = 1
                for cell in row:
                    cell_width = max(16, column_width * cell["colspan"] - 10)
                    row_lines = max(row_lines, estimate_line_count(cell["text"], cell_width, font_size))
                needed_height += max(font_size * 2.35, row_lines * font_size * 1.34 + 9)
            needed_height += 12
            if needed_height <= block_height * 1.08 or font_size == 5.4:
                return font_size, max(block_height, needed_height)

    font_size = 10.0
    while font_size > 6.0:
        lines = estimate_line_count(text, max(60, block_width - 14), font_size)
        needed_height = 20 + lines * font_size * 1.36
        if needed_height <= block_height:
            break
        font_size -= 0.6

    lines = estimate_line_count(text, max(60, block_width - 14), font_size)
    needed_height = 22 + lines * font_size * 1.38
    return font_size, max(block_height, needed_height)


def terms_panel_height(terms: list[dict[str, Any]], width: float, scale: float = 1.0) -> float:
    if not terms:
        return 0
    panel_width = max(200, width * scale - 36)
    line_capacity = max(24, int(panel_width / 6.4))
    total_lines = 3
    for term in terms:
        explanation = term.get("concept_explanation") or term.get("note")
        text = f"{term.get('term', '')}: {term.get('translation', '')} - {short_text(explanation, 220)}"
        total_lines += max(1, (len(text) + line_capacity - 1) // line_capacity)
    return 36 + total_lines * 15 + max(0, len(terms) - 1) * 4


def render_terms_html(terms: list[dict[str, Any]]) -> str:
    if not terms:
        return ""
    rows = ["<div class='terms-title'>本页专有名词</div>"]
    for term in terms:
        rows.append(
            "<div class='terms-row'>"
            f"<span class='terms-name'>{html_escape(term.get('term'))}</span>"
            f"<span class='terms-translation'>{html_escape(term.get('translation'))}</span>"
            f"<span class='terms-note'>{html_escape(short_text(term.get('concept_explanation') or term.get('note'), 180))}</span>"
            "</div>"
        )
    return "\n".join(rows)


def write_layout_html(
    output_path: Path,
    pdf_path: Path,
    translations: list[dict[str, Any]],
) -> None:
    doc = fitz.open(pdf_path)
    page_sizes = [(page.rect.width, page.rect.height) for page in doc]
    doc.close()

    page_blocks: dict[int, list[dict[str, Any]]] = {}
    for item in translations:
        page = (item.get("grounding") or {}).get("page", 0)
        page_blocks.setdefault(page, []).append(item)
    terms_by_page = collect_terms_by_page(translations)

    css = """
body { margin: 0; background: #e7e4df; font-family: "Microsoft YaHei", "Noto Sans SC", Arial, sans-serif; color: #202124; }
.page { position: relative; margin: 24px auto; background: #fbfaf7; box-shadow: 0 2px 12px rgba(0,0,0,.16); overflow: visible; }
.block { position: absolute; border: 1.5px solid #8b5cf6; background: rgba(255,255,255,.92); box-sizing: border-box; padding: 5px 6px; overflow: visible; }
.table-block { border-color: #2563eb; background: rgba(255,255,255,.96); padding: 6px; }
.label { font-size: 8px; color: #6d28d9; font-weight: 700; margin-bottom: 2px; white-space: nowrap; }
.table-block .label { color: #1d4ed8; }
.zh { line-height: 1.30; overflow-wrap: anywhere; }
.zh-text { white-space: pre-wrap; }
.table-title { margin: 0 0 5px; font-weight: 800; line-height: 1.25; white-space: normal; }
.table-note { margin-top: 5px; font-size: .94em; line-height: 1.28; color: #475569; white-space: pre-wrap; }
.translated-table-wrap { white-space: normal; overflow: visible; }
.translated-table-wrap table { width: 100%; border-collapse: collapse; table-layout: fixed; background: #ffffff; font-size: inherit; line-height: 1.24; font-variant-numeric: tabular-nums; }
.translated-table-wrap td, .translated-table-wrap th { border: 1px solid #94a3b8; padding: 3px 4px; vertical-align: top; overflow-wrap: anywhere; }
.translated-table-wrap th, .translated-table-wrap tr:first-child td, .translated-table-wrap tr:first-child th { background: #e0e7ff; color: #111827; font-weight: 800; text-align: center; }
.translated-table-wrap tr:nth-child(even) td, .translated-table-wrap tr:nth-child(even) th { background: #f8fafc; }
.translated-table-wrap td:first-child, .translated-table-wrap th:first-child { text-align: left; font-weight: 700; background: #f1f5f9; }
.translated-table-wrap td:not(:first-child), .translated-table-wrap th:not(:first-child) { text-align: right; }
.translated-table-wrap tr:last-child td, .translated-table-wrap tr:last-child th { border-bottom: 1.8px solid #334155; font-weight: 800; }
.term { color: #b45309; font-weight: 700; }
h1 { max-width: 1080px; margin: 24px auto 8px; font-size: 22px; }
.terms { position: absolute; left: 18px; right: 18px; border: 1.5px solid #b45309; background: #fff7ed; padding: 8px 10px; box-sizing: border-box; overflow: visible; }
.terms-title { font-size: 12px; font-weight: 800; color: #92400e; margin-bottom: 4px; }
.terms-row { font-size: 10px; line-height: 1.42; margin: 4px 0; overflow-wrap: anywhere; }
.terms-name { color: #7c2d12; font-weight: 800; margin-right: 6px; }
.terms-translation { color: #111827; font-weight: 700; margin-right: 6px; }
.terms-note { color: #4b5563; }
"""

    html = ["<!doctype html><html><head><meta charset='utf-8'>", f"<style>{css}</style>", "</head><body>"]
    html.append("<h1>test.pdf 区域级翻译对照</h1>")
    for page_index, (width, height) in enumerate(page_sizes):
        scale = 1.25
        terms = terms_by_page.get(page_index, [])
        rendered_blocks: list[str] = []
        max_block_bottom = height * scale
        for item in page_blocks.get(page_index, []):
            box = (item.get("grounding") or {}).get("box") or {}
            left = box.get("left", 0) * width * scale
            top = box.get("top", 0) * height * scale
            block_width = max(80, (box.get("right", 0) - box.get("left", 0)) * width * scale)
            base_height = max(34, (box.get("bottom", 0) - box.get("top", 0)) * height * scale)
            label = f"{item.get('chunk_index'):02d} {item.get('chunk_type')} p{page_index + 1}"
            is_table = is_table_item(item)
            metric_text = render_table_model(best_table_model(item)) if is_table else item.get("translated_text", "")
            translated = render_item_html(item)
            block_class = "block table-block" if is_table else "block"
            font_size, block_height = html_block_metrics(metric_text, block_width, base_height)
            max_block_bottom = max(max_block_bottom, top + block_height)
            rendered_blocks.append(
                f"<div class='{block_class}' "
                f"style='left:{left}px;top:{top}px;width:{block_width}px;height:{block_height}px'>"
                f"<div class='label'>{html_escape(label)}</div>"
                f"<div class='zh' style='font-size:{font_size}px'>{translated}</div>"
                "</div>"
            )
        terms_height = terms_panel_height(terms, width, scale)
        terms_top = max(height * scale + 12, max_block_bottom + 12) if terms else max_block_bottom
        page_height = terms_top + terms_height + 18 if terms else max_block_bottom + 18
        html.append(
            f"<section class='page' style='width:{width * scale}px;height:{page_height}px'>"
        )
        html.extend(rendered_blocks)
        if terms:
            html.append(
                f"<aside class='terms' style='top:{terms_top}px;height:{terms_height}px'>"
                f"{render_terms_html(terms)}"
                "</aside>"
            )
        html.append("</section>")
    html.append("</body></html>")
    output_path.write_text("\n".join(html), encoding="utf-8")


def rect_from_normalized_box(page: fitz.Page, box: dict[str, float]) -> fitz.Rect:
    return fitz.Rect(
        box["left"] * page.rect.width,
        box["top"] * page.rect.height,
        box["right"] * page.rect.width,
        box["bottom"] * page.rect.height,
    )


def ensure_min_rect(rect: fitz.Rect, page: fitz.Page, min_width: float = 24, min_height: float = 16) -> fitz.Rect:
    fixed = fitz.Rect(rect)
    fixed.x0 = max(0, min(fixed.x0, page.rect.width - 1))
    fixed.x1 = max(0, min(fixed.x1, page.rect.width))
    fixed.y0 = max(0, min(fixed.y0, page.rect.height - 1))
    fixed.y1 = max(0, min(fixed.y1, page.rect.height))
    if fixed.x1 <= fixed.x0:
        fixed.x1 = min(page.rect.width, fixed.x0 + min_width)
    if fixed.y1 <= fixed.y0:
        fixed.y1 = min(page.rect.height, fixed.y0 + min_height)
    if fixed.width < min_width:
        fixed.x1 = min(page.rect.width, fixed.x0 + min_width)
    if fixed.height < min_height:
        fixed.y1 = min(page.rect.height, fixed.y0 + min_height)
    return fixed


def required_text_height(text: str, width: float, font_size: float, lineheight: float = 1.18) -> float:
    return estimate_line_count(text, width, font_size) * font_size * lineheight + 4


def fit_font_size_and_rect(text: str, rect: fitz.Rect, page: fitz.Page) -> tuple[float, fitz.Rect]:
    expanded = fitz.Rect(rect)
    expanded.x0 = max(0, expanded.x0 - 1)
    expanded.x1 = min(page.rect.width, expanded.x1 + 1)
    max_bottom = page.rect.height - 16

    for font_size in (6.4, 5.9, 5.4, 4.9, 4.4, 3.9, 3.4):
        needed = required_text_height(text, max(20, expanded.width - 4), font_size)
        if needed <= expanded.height:
            return font_size, expanded
        possible_bottom = min(max_bottom, expanded.y0 + needed + 12)
        if possible_bottom - expanded.y0 >= needed:
            expanded.y1 = max(expanded.y1, possible_bottom)
            return font_size, expanded

    expanded.y1 = min(max_bottom, max(expanded.y1, expanded.y0 + required_text_height(text, expanded.width, 3.2) + 12))
    return 3.2, expanded


def add_terms_pages(
    document: fitz.Document,
    terms_by_page: dict[int, list[dict[str, Any]]],
    font_path: Path | None,
) -> None:
    original_page_count = len(document)
    page_indexes = [
        page_index
        for page_index, terms in terms_by_page.items()
        if terms and 0 <= page_index < original_page_count
    ]
    for page_index in sorted(page_indexes, reverse=True):
        terms = terms_by_page.get(page_index, [])
        source_page = document[page_index]
        page_height = max(220, min(520, 90 + len(terms) * 46))
        insert_at = page_index + 1
        page = document.new_page(
            pno=insert_at if insert_at < len(document) else -1,
            width=source_page.rect.width,
            height=page_height,
        )
        margin = 28
        title_rect = fitz.Rect(margin, 22, page.rect.width - margin, 44)
        page.insert_textbox(
            title_rect,
            f"第 {page_index + 1} 页专有名词解释",
            fontsize=13,
            color=(0.48, 0.18, 0.04),
            fontfile=str(font_path) if font_path else None,
            fontname="zhfont" if font_path else "helv",
        )
        page.draw_rect(
            fitz.Rect(margin - 8, 48, page.rect.width - margin + 8, page.rect.height - 18),
            color=(0.71, 0.33, 0.04),
            fill=(1, 0.97, 0.93),
            width=0.8,
            fill_opacity=1,
        )
        y = 58
        row_gap = 8
        row_height = 36
        for term in terms:
            if y + row_height > page.rect.height - 24:
                break
            card = fitz.Rect(margin, y, page.rect.width - margin, y + row_height)
            page.draw_rect(card, color=(0.95, 0.55, 0.20), fill=(1, 0.99, 0.96), width=0.4)
            term_name = str(term.get("term") or "")
            translation = str(term.get("translation") or "")
            explanation = short_text(term.get("concept_explanation") or term.get("note"), 150)
            text = f"{term_name}：{translation}\n{explanation}"
            page.insert_textbox(
                fitz.Rect(card.x0 + 8, card.y0 + 5, card.x1 - 8, card.y1 - 4),
                text,
                fontsize=7.8,
                lineheight=1.12,
                color=(0.04, 0.03, 0.02),
                fontfile=str(font_path) if font_path else None,
                fontname="zhfont" if font_path else "helv",
            )
            y += row_height + row_gap


def write_overlay_pdf(
    pdf_path: Path,
    output_path: Path,
    translations: list[dict[str, Any]],
) -> None:
    font_path = get_font_path()
    bold_font_path = get_bold_font_path()
    by_page: dict[int, list[dict[str, Any]]] = {}
    for item in translations:
        page = (item.get("grounding") or {}).get("page", 0)
        by_page.setdefault(page, []).append(item)
    terms_by_page = collect_terms_by_page(translations)

    with fitz.open(pdf_path) as document:
        for page in document:
            for item in by_page.get(page.number, []):
                box = (item.get("grounding") or {}).get("box")
                if not box:
                    continue
                rect = ensure_min_rect(rect_from_normalized_box(page, box), page)
                translated = item.get("translated_text", "")
                label_height = 10
                text_rect_candidate = ensure_min_rect(
                    fitz.Rect(rect.x0 + 2, rect.y0 + label_height + 1, rect.x1 - 2, rect.y1 - 2),
                    page,
                    min_width=16,
                    min_height=8,
                )
                font_size, fitted_text_rect = fit_font_size_and_rect(translated, text_rect_candidate, page)
                fitted_text_rect = ensure_min_rect(fitted_text_rect, page, min_width=12, min_height=6)
                rect.y1 = max(rect.y1, fitted_text_rect.y1 + 2)
                page.draw_rect(
                    rect,
                    color=(0.49, 0.27, 0.93),
                    fill=(1, 1, 1),
                    width=0.8,
                    fill_opacity=0.90,
                    stroke_opacity=0.95,
                )
                label_rect = fitz.Rect(rect.x0, rect.y0, rect.x1, min(rect.y0 + label_height, rect.y1))
                page.draw_rect(label_rect, color=(0.49, 0.27, 0.93), fill=(0.49, 0.27, 0.93))
                label = f"{item.get('chunk_index'):02d} {item.get('chunk_type')}"
                page.insert_textbox(label_rect, label, fontsize=5.2, color=(1, 1, 1), fontname="helv")
                if bold_font_path:
                    page.insert_textbox(
                        fitted_text_rect,
                        translated,
                        fontsize=font_size,
                        lineheight=1.12,
                        color=(0.02, 0.02, 0.02),
                        fontfile=str(bold_font_path),
                        fontname="zhfont",
                    )
                else:
                    page.insert_textbox(
                        fitted_text_rect,
                        translated,
                        fontsize=font_size,
                        lineheight=1.12,
                        color=(0.08, 0.08, 0.08),
                    )
        add_terms_pages(document, terms_by_page, font_path)
        document.save(output_path, garbage=4, deflate=True)


def export_pdf_previews(pdf_path: Path, output_dir: Path) -> list[Path]:
    paths: list[Path] = []
    with fitz.open(pdf_path) as document:
        matrix = fitz.Matrix(1.5, 1.5)
        for page in document:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            path = output_dir / f"translated_page_{page.number + 1}.png"
            pix.save(path)
            paths.append(path)
    return paths


def translate_document(
    force: bool = False,
    max_new_chunks: int | None = None,
    finalize: bool = True,
) -> dict[str, Any]:
    load_environment()
    client, model = qwen_client()

    DEFAULT_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    parse_data = json.loads(DEFAULT_PARSE_JSON_PATH.read_text(encoding="utf-8"))
    chunks = parse_data.get("chunks") or []

    existing_context, existing_translations = (None, []) if force else load_completed_translations(model)
    completed_by_id = {
        item.get("chunk_id"): item
        for item in existing_translations
        if item.get("chunk_id")
    }

    log_progress(f"[0/{len(chunks)}] Translation job started. model={model}, force={force}")
    save_progress(
        stage="started",
        model=model,
        total_chunks=len(chunks),
        completed_chunks=len(completed_by_id),
    )

    if existing_context:
        context = existing_context
        log_progress("[context] Reusing existing document summary and glossary.")
    else:
        log_progress("[context] Building document summary, domain understanding, and glossary...")
        save_progress(
            stage="building_context",
            model=model,
            total_chunks=len(chunks),
            completed_chunks=len(completed_by_id),
        )
        context = build_document_context(client, model, parse_data)
        save_partial_payload(model=model, context=context, translations=existing_translations)
        log_progress("[context] Done.")

    translations: list[dict[str, Any]] = []
    new_chunks = 0
    for index, chunk in enumerate(chunks, start=1):
        if not chunk_text(chunk):
            continue
        chunk_id = chunk.get("id")
        if chunk_id in completed_by_id:
            translations.append(completed_by_id[chunk_id])
            log_progress(f"[{index}/{len(chunks)}] Reused chunk {chunk_id}")
            continue

        if max_new_chunks is not None and new_chunks >= max_new_chunks:
            continue

        source_preview = " ".join(chunk_text(chunk).split())[:80]
        log_progress(f"[{index}/{len(chunks)}] Translating chunk {chunk_id}: {source_preview}")
        save_progress(
            stage="translating",
            model=model,
            total_chunks=len(chunks),
            completed_chunks=len(translations),
            current_chunk_id=chunk_id,
            extra={"current_chunk_index": index},
        )
        translated = translate_one_chunk(client, model, chunk, index, chunks, context)
        translations.append(translated)
        new_chunks += 1
        save_partial_payload(model=model, context=context, translations=translations)
        save_progress(
            stage="translating",
            model=model,
            total_chunks=len(chunks),
            completed_chunks=len(translations),
            current_chunk_id=chunk_id,
            extra={"current_chunk_index": index},
        )
        log_progress(f"[{index}/{len(chunks)}] Done chunk {chunk_id}. completed={len(translations)}")

        if max_new_chunks is not None and new_chunks >= max_new_chunks:
            log_progress(f"[pause] Reached max_new_chunks={max_new_chunks}. Partial progress saved.")
            break

    payload = {
        "input_pdf": str(DEFAULT_PDF_PATH),
        "parse_json": str(DEFAULT_PARSE_JSON_PATH),
        "model": model,
        "context": context,
        "chunk_translations": translations,
    }

    json_path = DEFAULT_OUTPUT_DIR / "test_translation.json"
    md_path = DEFAULT_OUTPUT_DIR / "test_translation.md"
    html_path = DEFAULT_OUTPUT_DIR / "test_translation_layout.html"
    pdf_path = DEFAULT_OUTPUT_DIR / "test_translation_overlay.pdf"

    if not finalize:
        report = {
            "partial_json": str(PARTIAL_TRANSLATION_PATH),
            "progress": str(PROGRESS_PATH),
            "model": model,
            "translated_chunks": len(translations),
            "total_chunks": len(chunks),
            "new_chunks": new_chunks,
            "finalized": False,
        }
        save_progress(
            stage="paused",
            model=model,
            total_chunks=len(chunks),
            completed_chunks=len(translations),
            extra={"report": report},
        )
        return report

    log_progress("[output] Writing JSON, Markdown, layout HTML, and overlay PDF...")
    save_progress(
        stage="writing_outputs",
        model=model,
        total_chunks=len(chunks),
        completed_chunks=len(translations),
    )
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown_report(md_path, context, translations)
    write_layout_html(html_path, DEFAULT_PDF_PATH, translations)
    write_overlay_pdf(DEFAULT_PDF_PATH, pdf_path, translations)
    preview_paths = export_pdf_previews(pdf_path, DEFAULT_OUTPUT_DIR)

    report = {
        "json": str(json_path),
        "markdown": str(md_path),
        "layout_html": str(html_path),
        "overlay_pdf": str(pdf_path),
        "preview_images": [str(path) for path in preview_paths],
        "model": model,
        "translated_chunks": len(translations),
    }
    (DEFAULT_OUTPUT_DIR / "translation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    save_progress(
        stage="completed",
        model=model,
        total_chunks=len(chunks),
        completed_chunks=len(translations),
        extra={"report": report},
    )
    log_progress("[output] Done.")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Translate ADE chunks with Qwen.")
    parser.add_argument("--force", action="store_true", help="ignore existing partial/final translations")
    parser.add_argument(
        "--max-new-chunks",
        type=int,
        default=None,
        help="translate at most this many new chunks, then pause",
    )
    parser.add_argument(
        "--skip-finalize",
        action="store_true",
        help="save partial progress without writing final markdown/html/pdf outputs",
    )
    args = parser.parse_args()

    report = translate_document(
        force=args.force,
        max_new_chunks=args.max_new_chunks,
        finalize=not args.skip_finalize,
    )
    print("Translation completed")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
