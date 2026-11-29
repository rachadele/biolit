"""Extract text from PDFs and split into sections heuristically.

Uses pdfminer.six for text extraction. Falls back gracefully when the library
is unavailable or the PDF cannot be parsed (e.g. scanned documents).
"""
import io
import re

# Section headings we look for (same list as jats.py)
_KNOWN_HEADINGS = [
    "abstract",
    "introduction",
    "background",
    "methods",
    "materials and methods",
    "results",
    "discussion",
    "conclusion",
    "conclusions",
    "references",
    "acknowledgements",
    "acknowledgments",
    "supplementary",
]

# A heading line: short (≤80 chars), optionally numbered, title-case or ALL-CAPS
_HEADING_LINE_RE = re.compile(
    r"^\s*(?:\d+[.\s]+)?("
    + "|".join(re.escape(h) for h in _KNOWN_HEADINGS)
    + r"s?)\s*:?\s*$",
    re.IGNORECASE | re.MULTILINE,
)


# A page with more characters than this is a figure drawn with font glyphs, not
# text (a dense text page has under 10,000). R's pdf() device can draw every
# point of a scatter plot as a ZapfDingbats "●"; one page of PMID 33910004's
# preprint has 117,604, and pdfminer's line grouping did not finish on it.
_MAX_PAGE_CHARS_FOR_LAYOUT = 30_000

# The same symbol 20+ times in a row is plot glyphs, not prose.
_GLYPH_RUN_RE = re.compile(r"([^\w\s])\1{19,}")


def _extract_text(pdf_bytes: bytes) -> str:
    """Use pdfminer.six to extract raw text from PDF bytes."""
    try:
        from pdfminer.converter import TextConverter
        from pdfminer.layout import LAParams, LTChar
        from pdfminer.pdfinterp import PDFPageInterpreter, PDFResourceManager
        from pdfminer.pdfpage import PDFPage

        class _Converter(TextConverter):
            def end_page(self, page):
                laparams = self.laparams
                n_chars = sum(isinstance(item, LTChar) for item in self.cur_item)
                if n_chars > _MAX_PAGE_CHARS_FOR_LAYOUT:
                    # Write this page's characters in content-stream order.
                    self.laparams = None
                try:
                    super().end_page(page)
                finally:
                    self.laparams = laparams

        out = io.StringIO()
        resources = PDFResourceManager()
        # boxes_flow=None skips pdfminer's hierarchical text-box grouping, a
        # heap loop that spun at 100% CPU (~1.7 GB) with no end on PMID 28485405.
        device = _Converter(resources, out, laparams=LAParams(boxes_flow=None))
        interpreter = PDFPageInterpreter(resources, device)
        for page in PDFPage.get_pages(io.BytesIO(pdf_bytes)):
            interpreter.process_page(page)
        device.close()
        return _GLYPH_RUN_RE.sub(r"\1", out.getvalue())
    except ImportError:
        raise ImportError("Install pdfminer.six: pip install pdfminer.six")
    except Exception:
        return ""


def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Public: raw extracted text from PDF bytes (``""`` on failure).

    Thin wrapper over the internal extractor for callers that want the
    whole document as one string rather than heuristic sections — e.g.
    the supplementary-materials fetcher mining a supplementary-methods
    PDF. Re-raises ImportError so a missing pdfminer.six stays loud."""
    try:
        return _extract_text(pdf_bytes)
    except ImportError:
        raise
    except Exception:
        return ""


def parse_pdf_sections(pdf_bytes: bytes) -> dict[str, str]:
    """Extract text from *pdf_bytes* and split by section heading.

    Returns a dict mapping (lowercase) section name → text. If section
    detection yields nothing, returns ``{"body": <full text>}``.
    """
    try:
        raw = _extract_text(pdf_bytes)
    except ImportError:
        raise
    except Exception:
        return {}

    if not raw.strip():
        return {}

    # Find all heading matches
    matches = list(_HEADING_LINE_RE.finditer(raw))
    if not matches:
        return {"body": raw.strip()}

    sections: dict[str, str] = {}
    for i, match in enumerate(matches):
        heading = match.group(1).lower().strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        text = raw[start:end].strip()
        if text and heading not in sections:
            sections[heading] = text

    # Capture any text before the first heading as a preamble
    preamble = raw[: matches[0].start()].strip()
    if preamble:
        sections.setdefault("preamble", preamble)

    return sections


