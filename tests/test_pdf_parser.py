"""Tests for biolit.parsers.pdf."""
from unittest.mock import patch

from pdfminer.layout import LAParams, LTLayoutContainer

from biolit.parsers import pdf


def _make_pdf(*pages: bytes) -> bytes:
    """A minimal PDF with one Helvetica content stream per page."""
    n = len(pages)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count %d /Kids [%s] >>"
        % (n, b" ".join(b"%d 0 R" % (4 + 2 * i) for i in range(n))),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, stream in enumerate(pages):
        objs.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5 + 2 * i)
        )
        objs.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out


def _line(text: bytes, y: int = 700) -> bytes:
    return b"BT /F1 10 Tf 50 %d Td (%s) Tj ET" % (y, text)


def test_extract_text_disables_textbox_grouping():
    # pdfminer's boxes_flow grouping hung indefinitely on PMID 28485405.
    seen = []
    original = LTLayoutContainer.analyze

    def spy(self, laparams: LAParams):
        seen.append(laparams.boxes_flow)
        return original(self, laparams)

    with patch.object(LTLayoutContainer, "analyze", spy):
        assert "Methods" in pdf._extract_text(_make_pdf(_line(b"Methods")))
    assert seen == [None]


def test_extract_text_skips_line_grouping_on_crowded_pages(monkeypatch):
    monkeypatch.setattr(pdf, "_MAX_PAGE_CHARS_FOR_LAYOUT", 100)
    data = _make_pdf(
        _line(b"Methods"),
        _line(b"*" * 150) + b" " + _line(b"axis label", 600),
        _line(b"Results"),
    )
    grouped = []
    original = LTLayoutContainer.group_textlines

    def spy(self, laparams, lines):
        grouped.append(self.pageid)
        return original(self, laparams, lines)

    monkeypatch.setattr(LTLayoutContainer, "group_textlines", spy)
    text = pdf._extract_text(data)
    assert grouped == [1, 3]
    assert "Methods" in text and "axis label" in text and "Results" in text
    assert "**" not in text
