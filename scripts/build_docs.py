"""Build searchable Lua API documentation index from TI-Nspire PDF guides.

Usage:
    python scripts/build_docs.py [--pdf-dir DIR] [--output PATH] [--force-download]

Downloads the official TI-Nspire Lua Scripting API Reference Guide and
Writing Lua Scripts Guide (or reads local copies `api.pdf` and `writing.pdf`
from `--pdf-dir`), strips repeated running headers/footers, splits into
TOC sections (leaf entries plus non-leaf entries that have intro body text
before their first child), and writes `docs/generated/sections.json`.
"""

from __future__ import annotations

import argparse
import collections
import json
import logging
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

import pymupdf

LOGGER = logging.getLogger("build_docs")

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PDF_DIR = REPO_ROOT / "docs" / "generated" / "pdf"
DEFAULT_OUTPUT = REPO_ROOT / "docs" / "generated" / "sections.json"

PDF_SOURCES: dict[str, tuple[str, str]] = {
    "api": (
        "api.pdf",
        "https://education.ti.com/download/en/ed-tech/"
        "59108CCE54484B76AF68879C217D47B2/"
        "C637693253EA4B8A9655453E7F07721A/"
        "TI-Nspire%20Lua%20Scripting%20API%20Reference%20Guide.pdf",
    ),
    "writing": (
        "writing.pdf",
        "https://education.ti.com/download/en/ed-tech/"
        "59108CCE54484B76AF68879C217D47B2/"
        "A9F5464C2BE94707B8C251A326669F65/"
        "TI-Nspire%20Writing%20Lua%20Scripts%20Guide.pdf",
    ),
}

_CHAPTER_PREFIX_RE = re.compile(r"^(?:chapter|appendix|section)\s+[a-z0-9]+[\s.:—–-]*", re.IGNORECASE)
_NUM_PREFIX_RE = re.compile(r"^\d+(?:\.\d+)*[\s.:—–-]+")
_NON_SLUG_RE = re.compile(r"[^a-z0-9]+")
_WS_RE = re.compile(r"\s+")


def _slugify_segment(text: str) -> str:
    """Convert a TOC path segment into a stable lowercase slug without leading numbering."""
    cleaned = text.strip()
    stripped = _CHAPTER_PREFIX_RE.sub("", cleaned)
    stripped = _NUM_PREFIX_RE.sub("", stripped).strip()
    candidate = stripped if stripped else cleaned
    slug = _NON_SLUG_RE.sub("-", candidate.lower()).strip("-")
    if not slug:
        slug = _NON_SLUG_RE.sub("-", cleaned.lower()).strip("-")
    return slug or "section"


def make_section_slug(doc_name: str, path: list[str], seen: set[str]) -> str:
    """Build a unique, deterministic slug id from doc name and TOC path."""
    parts = [doc_name.lower()]
    for seg in path:
        parts.append(_slugify_segment(seg))
    base = "/".join(parts)
    if base not in seen:
        seen.add(base)
        return base
    counter = 2
    while f"{base}-{counter}" in seen:
        counter += 1
    unique = f"{base}-{counter}"
    seen.add(unique)
    return unique


def _normalize_ws(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def _extract_pages_and_strip_chrome(doc: pymupdf.Document) -> list[str]:
    """Extract text per page (0-indexed) and strip headers/footers repeating on >50% of pages."""
    raw_pages: list[list[str]] = []
    for page_idx in range(len(doc)):
        text = doc[page_idx].get_text("text") or ""
        lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        raw_pages.append(lines)

    num_pages = len(raw_pages)
    if num_pages < 4:
        return ["\n".join(lines).strip() for lines in raw_pages]

    # Count normalized lines appearing in top/bottom edge slots across distinct pages.
    # Restricting frequency counting to top/bottom lines avoids stripping common body lines
    # such as Lua's `end` or recurring subsection labels like `Parameters` / `Example`.
    edge_counts: collections.Counter[str] = collections.Counter()
    edge_window = 3
    for lines in raw_pages:
        non_empty = [_normalize_ws(ln) for ln in lines if ln.strip()]
        if not non_empty:
            continue
        edge_lines = set(non_empty[:edge_window]) | set(non_empty[-edge_window:])
        for ln in edge_lines:
            if ln:
                edge_counts[ln] += 1

    threshold = num_pages * 0.5
    repeated_chrome = {ln for ln, count in edge_counts.items() if count > threshold}
    LOGGER.debug("Detected %d repeated header/footer line(s): %s", len(repeated_chrome), sorted(repeated_chrome))

    cleaned_pages: list[str] = []
    for lines in raw_pages:
        # Identify indices of top/bottom edge non-empty lines to strip only chrome there.
        non_empty_indices = [idx for idx, ln in enumerate(lines) if ln.strip()]
        edge_indices = set(non_empty_indices[:edge_window]) | set(non_empty_indices[-edge_window:])
        kept: list[str] = []
        for idx, ln in enumerate(lines):
            if idx in edge_indices and _normalize_ws(ln) in repeated_chrome:
                continue
            kept.append(ln)
        cleaned_pages.append("\n".join(kept).strip())

    return cleaned_pages


def _find_heading_offset(page_text: str, title: str, min_offset: int = 0) -> int | None:
    """Locate the character offset of a TOC heading line inside `page_text` at/after `min_offset`."""
    if not page_text or not title:
        return None

    norm_full = _normalize_ws(title).lower()
    norm_no_num = _normalize_ws(_NUM_PREFIX_RE.sub("", _CHAPTER_PREFIX_RE.sub("", title))).lower()

    candidates: list[str] = []
    if norm_full:
        candidates.append(norm_full)
    if norm_no_num and norm_no_num != norm_full and len(norm_no_num) >= 2:
        candidates.append(norm_no_num)

    # Scan line by line keeping track of exact character offsets.
    line_offsets: list[tuple[int, str]] = []
    pos = 0
    for raw_line in page_text.split("\n"):
        if pos >= min_offset:
            norm_line = _normalize_ws(raw_line).lower()
            if norm_line:
                line_offsets.append((pos, norm_line))
        pos += len(raw_line) + 1

    # Pass 1: exact normalized line match.
    for cand in candidates:
        for offset, norm_line in line_offsets:
            if norm_line == cand:
                return offset

    # Pass 2: line starts with candidate (e.g. heading with signature `setExpression(expr)`).
    for cand in candidates:
        if len(cand) < 3:
            continue
        for offset, norm_line in line_offsets:
            if norm_line.startswith(cand) and (
                len(norm_line) == len(cand) or not norm_line[len(cand)].isalnum()
            ):
                return offset

    # Pass 3: candidate appears as substring on a short heading-like line.
    for cand in candidates:
        if len(cand) < 4:
            continue
        for offset, norm_line in line_offsets:
            if len(norm_line) <= len(cand) + 40 and cand in norm_line:
                return offset

    return None


def _norm_heading_core(text: str) -> str:
    """Normalize a heading string and strip leading chapter/section numbering."""
    return _normalize_ws(_NUM_PREFIX_RE.sub("", _CHAPTER_PREFIX_RE.sub("", text))).lower()


def _has_non_empty_body(text: str, title: str) -> bool:
    """Return True if `text` has non-empty body text beyond the heading `title` itself."""
    lines = [_normalize_ws(ln) for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False

    norm_title = _normalize_ws(title).lower()
    norm_core = _norm_heading_core(title)
    heading_forms = {form for form in (norm_title, norm_core) if form}

    joined_all = _normalize_ws(" ".join(lines)).lower()
    if joined_all in heading_forms or (norm_core and _norm_heading_core(joined_all) == norm_core):
        return False

    # Strip up to 3 leading lines that together form the section heading
    # (e.g. "Chapter 1\nBasic Library" or "1.1 Basic Library Functions").
    drop = 0
    max_prefix = min(3, len(lines))
    for k in range(max_prefix, 0, -1):
        prefix = _normalize_ws(" ".join(lines[:k])).lower()
        if prefix in heading_forms or (norm_core and _norm_heading_core(prefix) == norm_core):
            drop = k
            break

    if drop == 0 and _find_heading_offset(lines[0], title, 0) == 0:
        drop = 1

    return len(lines) > drop


def _split_by_toc(doc_name: str, toc: list[list[Any]], pages: list[str], seen_ids: set[str]) -> list[dict[str, Any]]:
    """Split extracted pages into sections for leaf TOC entries and non-leaf entries with intro body text."""
    num_pages = len(pages)
    if num_pages == 0 or not toc:
        return []

    # Build normalized TOC entries with full hierarchical paths.
    entries: list[dict[str, Any]] = []
    stack: list[tuple[int, str]] = []
    for raw in toc:
        level = int(raw[0])
        title = _normalize_ws(str(raw[1]))
        page_num = max(1, min(num_pages, int(raw[2]) if int(raw[2]) >= 1 else 1))
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        entries.append(
            {
                "level": level,
                "title": title,
                "page": page_num,
                "path": [t for _, t in stack],
            }
        )

    sections: list[dict[str, Any]] = []
    n_entries = len(entries)

    for idx, entry in enumerate(entries):
        is_leaf = (idx == n_entries - 1) or (entries[idx + 1]["level"] <= entry["level"])

        start_page = entry["page"]
        next_entry = entries[idx + 1] if idx + 1 < n_entries else None
        prev_entry = entries[idx - 1] if idx > 0 else None

        next_page = next_entry["page"] if next_entry is not None else num_pages + 1
        if next_page < start_page:
            next_page = start_page

        chunks: list[str] = []
        actual_end_page = start_page

        if next_entry is not None and next_page == start_page:
            # Current entry and next entry share the same page.
            page_text = pages[start_page - 1]
            cur_offset = _find_heading_offset(page_text, entry["title"], 0)
            search_from = (cur_offset + 1) if cur_offset is not None else 0
            next_offset = _find_heading_offset(page_text, next_entry["title"], search_from)

            if next_offset is not None:
                if cur_offset is not None:
                    start_slice = cur_offset
                elif is_leaf or prev_entry is None or prev_entry["page"] < start_page:
                    start_slice = 0
                else:
                    # Non-leaf shares start_page with prev_entry and its own heading wasn't found.
                    continue
                piece = page_text[start_slice:next_offset].strip()
                if is_leaf:
                    chunks.append(piece if piece else page_text)
                elif piece:
                    chunks.append(piece)
            elif is_leaf:
                # Per SPEC: if next entry's heading isn't found, keep whole page in both.
                chunks.append(page_text)
            else:
                # Non-leaf cannot reliably separate intro text from first child on the same page.
                continue
            actual_end_page = start_page
        else:
            # Entry starts on `start_page` and ends before `next_page`.
            first_page_text = pages[start_page - 1]
            if prev_entry is not None:
                cur_offset = _find_heading_offset(first_page_text, entry["title"], 0)
                if cur_offset is not None:
                    first_page_text = first_page_text[cur_offset:].strip()
                elif not is_leaf and prev_entry["page"] == start_page:
                    first_page_text = ""
            if first_page_text:
                chunks.append(first_page_text)

            last_full_page = min(num_pages, next_page - 1)
            for p in range(start_page + 1, last_full_page + 1):
                if pages[p - 1]:
                    chunks.append(pages[p - 1])
                actual_end_page = p

            # If there is a next entry on `next_page`, include any leading spill text
            # before that next entry's heading line on `next_page`.
            if next_entry is not None and next_page <= num_pages:
                boundary_text = pages[next_page - 1]
                next_offset = _find_heading_offset(boundary_text, next_entry["title"], 0)
                if next_offset is not None and next_offset > 0:
                    spill = boundary_text[:next_offset].strip()
                    if spill:
                        chunks.append(spill)
                        actual_end_page = next_page

        text = "\n\n".join(c for c in chunks if c).strip()
        if not is_leaf and not _has_non_empty_body(text, entry["title"]):
            continue

        sec_id = make_section_slug(doc_name, entry["path"], seen_ids)
        sections.append(
            {
                "id": sec_id,
                "title": entry["title"],
                "path": entry["path"],
                "doc": doc_name,
                "page_start": start_page,
                "page_end": max(start_page, actual_end_page),
                "text": text,
            }
        )

    return sections


def _split_by_page(doc_name: str, doc_label: str, pages: list[str], seen_ids: set[str]) -> list[dict[str, Any]]:
    """Fallback splitter for PDFs with missing or minimal TOC: one section per non-empty page."""
    sections: list[dict[str, Any]] = []
    for page_idx, text in enumerate(pages, start=1):
        stripped = text.strip()
        if not stripped:
            continue
        first_line = next((_normalize_ws(ln) for ln in stripped.split("\n") if ln.strip()), "")
        if first_line and len(first_line) <= 100:
            title = first_line
        else:
            title = f"{doc_label} — Page {page_idx}"
        path = [doc_label, f"Page {page_idx}"]
        sec_id = make_section_slug(doc_name, [f"page-{page_idx:03d}"], seen_ids)
        sections.append(
            {
                "id": sec_id,
                "title": title,
                "path": path,
                "doc": doc_name,
                "page_start": page_idx,
                "page_end": page_idx,
                "text": stripped,
            }
        )
    return sections


def _ensure_pdf(
    doc_name: str,
    pdf_dir: Path | None,
    target_pdf_dir: Path,
    force_download: bool,
) -> Path:
    """Resolve or download a source PDF into `target_pdf_dir`."""
    filename, url = PDF_SOURCES[doc_name]
    target_pdf_dir.mkdir(parents=True, exist_ok=True)
    dest_path = target_pdf_dir / filename

    if pdf_dir is not None:
        src_path = Path(pdf_dir) / filename
        if not src_path.is_file():
            raise FileNotFoundError(f"Expected local PDF not found: {src_path}")
        if src_path.resolve() != dest_path.resolve():
            shutil.copy2(src_path, dest_path)
            LOGGER.info("Copied %s -> %s", src_path, dest_path)
        else:
            LOGGER.info("Using local PDF: %s", src_path)
        return dest_path

    if dest_path.is_file() and dest_path.stat().st_size > 0 and not force_download:
        LOGGER.info("Using cached PDF: %s", dest_path)
        return dest_path

    LOGGER.info("Downloading %s -> %s", url, dest_path)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) nspire-mcp/0.1"},
    )
    tmp_path = dest_path.with_suffix(".pdf.tmp")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp, open(tmp_path, "wb") as out:
            shutil.copyfileobj(resp, out)
        os.replace(tmp_path, dest_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return dest_path


def process_pdf(doc_name: str, pdf_path: Path, seen_ids: set[str]) -> list[dict[str, Any]]:
    """Parse one PDF into structured section dicts."""
    with pymupdf.open(pdf_path) as doc:
        pages = _extract_pages_and_strip_chrome(doc)
        toc = doc.get_toc() or []

    LOGGER.info("%s: %d page(s), %d TOC entries", pdf_path.name, len(pages), len(toc))

    if len(toc) >= 5:
        sections = _split_by_toc(doc_name, toc, pages, seen_ids)
        if sections:
            return sections

    doc_label = "TI-Nspire Lua Scripting API Reference" if doc_name == "api" else "Writing Lua Scripts Guide"
    return _split_by_page(doc_name, doc_label, pages, seen_ids)


def build_docs(
    pdf_dir: Path | None = None,
    output_path: Path = DEFAULT_OUTPUT,
    target_pdf_dir: Path = DEFAULT_PDF_DIR,
    force_download: bool = False,
) -> list[dict[str, Any]]:
    """Build sections.json from the TI-Nspire API and Writing Lua Scripts PDFs."""
    seen_ids: set[str] = set()
    all_sections: list[dict[str, Any]] = []

    for doc_name in ("api", "writing"):
        pdf_path = _ensure_pdf(doc_name, pdf_dir, target_pdf_dir, force_download)
        sections = process_pdf(doc_name, pdf_path, seen_ids)
        LOGGER.info("Extracted %d section(s) from %s", len(sections), doc_name)
        all_sections.extend(sections)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output_path.with_suffix(".json.tmp")
    try:
        with open(tmp_out, "w", encoding="utf-8") as fh:
            json.dump(all_sections, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_out, output_path)
    except BaseException:
        tmp_out.unlink(missing_ok=True)
        raise
    LOGGER.info("Wrote %d total section(s) to %s", len(all_sections), output_path)
    return all_sections


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s: %(message)s",
        stream=sys.stderr,
    )
    parser = argparse.ArgumentParser(
        description="Download/parse TI-Nspire Lua PDF guides into docs/generated/sections.json."
    )
    parser.add_argument(
        "--pdf-dir",
        type=Path,
        default=None,
        help="Directory containing local api.pdf and writing.pdf (skips downloading).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output JSON path (default: {DEFAULT_OUTPUT}).",
    )
    parser.add_argument(
        "--pdf-cache",
        type=Path,
        default=DEFAULT_PDF_DIR,
        help=f"Where downloaded PDFs are kept (default: {DEFAULT_PDF_DIR}).",
    )
    parser.add_argument(
        "--force-download",
        action="store_true",
        help="Re-download PDFs even if cached copies already exist.",
    )
    args = parser.parse_args(argv)

    sections = build_docs(
        pdf_dir=args.pdf_dir,
        output_path=args.output,
        force_download=args.force_download,
        target_pdf_dir=args.pdf_cache,
    )
    print(f"Built {len(sections)} sections -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
