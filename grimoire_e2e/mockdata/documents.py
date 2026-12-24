"""Books: PDFs with a real text layer and outline, EPUBs, comics, plain text."""
from __future__ import annotations

import io
import pathlib
import tarfile
import zipfile
from typing import Sequence

import pymupdf
from PIL import Image, ImageDraw

#: Filler prose. Plain words, so a search test can pick any of them and the
#: hits are explained by the page it reads.
_PROSE = (
    "The lantern keepers of the lower harbour count the bells each night and write the "
    "number in a ledger nobody reads. A traveller who asks to see it is shown a copy. "
    "Roll twice when the tide is out: once for the weather, once for whatever followed "
    "you down the stairs. On a tie, both are true and the stairs are longer than before."
)


def _color(seed: str) -> tuple[float, float, float]:
    h = sum(ord(c) * (i + 7) for i, c in enumerate(seed))
    return (0.25 + (h % 50) / 100, 0.25 + (h // 7 % 50) / 100, 0.25 + (h // 49 % 50) / 100)


def pdf(
    path: pathlib.Path,
    title: str,
    chapters: Sequence[tuple[str, int]] = (("Introduction", 1),),
    words: str = "",
    author: str = "",
    subject: str = "",
    form_fields: Sequence[str] = (),
) -> None:
    """A PDF with a coloured cover, then each chapter's pages.

    `chapters` is `(heading, page count)`; each heading becomes an outline entry
    on its own first page. `words` is put on the first page of every chapter, so
    a test can search for something only this book contains.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    cover = doc.new_page(width=420, height=595)
    cover.draw_rect(cover.rect, fill=_color(title), color=None)
    cover.insert_textbox(
        pymupdf.Rect(40, 180, 380, 380), title, fontsize=30, color=(1, 1, 1), align=1
    )
    toc: list[list] = [[1, "Cover", 1]]
    for heading, count in chapters:
        toc.append([1, heading, doc.page_count + 1])
        for n in range(count):
            page = doc.new_page(width=420, height=595)
            page.insert_text((40, 60), heading if n == 0 else f"{heading} ({n + 1})", fontsize=18)
            body = f"{words} {_PROSE}" if n == 0 and words else _PROSE
            page.insert_textbox(pymupdf.Rect(40, 90, 380, 520), body, fontsize=11)
            page.insert_text((200, 570), str(page.number + 1), fontsize=9)
    if form_fields:
        page = doc.new_page(width=420, height=595)
        page.insert_text((40, 40), "Character sheet", fontsize=18)
        for i, name in enumerate(form_fields):
            top = 70 + i * 40
            page.insert_text((40, top), name, fontsize=10)
            widget = pymupdf.Widget()
            widget.field_name = name
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.rect = pymupdf.Rect(150, top - 14, 380, top + 6)
            page.add_widget(widget)
    doc.set_toc(toc)
    doc.set_metadata({"title": title, "author": author, "subject": subject})
    # Without a random file id, so building the library twice gives the same bytes.
    doc.save(str(path), deflate=True, no_new_id=True)
    doc.close()


def text(path: pathlib.Path, title: str, paragraphs: int = 3, words: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n\n".join([f"# {title}", words, *[_PROSE] * paragraphs])
    if path.suffix == ".rtf":
        body = "{\\rtf1\\ansi " + body.replace("\n\n", "\\par ") + "}"
    path.write_text(body, encoding="utf-8")


def markdown(path: pathlib.Path, title: str, words: str, paragraphs: int) -> None:
    """A rulebook as people write them: frontmatter, a table, a stat block, links."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = [
        f"---\ntitle: {title}\ntags:\n- moths\n---",
        f"# {title}",
        words,
        "## Charms",
        "| Charm | Kind | Cost |\n| --- | --- | ---: |\n"
        "| Dustlight | Glow | 2 |\n| Hushwing | Quiet | 3 |",
        "### Dustlight",
        "**Cost:** 2 breath\n**Range:** arm's reach\n**Lasts:** one candle",
        "- Lights a room\n- Draws *smaller* moths",
        "> Never cast it near wool.",
        "```\nglow = 2d6 + nerve\n```",
        "See the [guild page](https://example.com/guild) or [the errata](Errata.txt).",
        "![A moth at a lamp](moth.png)",
        "Snuff it<br>quickly.[^1]",
        "[^1]: Wet fingers help.",
        *[_PROSE] * paragraphs,
    ]
    path.write_text("\n\n".join(body), encoding="utf-8")


def epub(path: pathlib.Path, title: str, author: str, words: str = "") -> None:
    """The smallest EPUB that readers accept: two chapters and a contents page."""
    path.parent.mkdir(parents=True, exist_ok=True)
    chapters = ("The Road Out", "The Road Back")

    def page(heading: str, body: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
            f"<head><title>{heading}</title></head><body><h1>{heading}</h1>{body}</body></html>"
        )

    manifest = "".join(
        f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
        for i in range(len(chapters))
    )
    spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
    nav = "".join(
        f'<navPoint id="n{i}" playOrder="{i + 1}"><navLabel><text>{name}</text></navLabel>'
        f'<content src="c{i}.xhtml"/></navPoint>'
        for i, name in enumerate(chapters)
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        # The spec wants the mimetype first and uncompressed.
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="book.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        z.writestr(
            "book.opf",
            '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" '
            'unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:title>{title}</dc:title><dc:creator>{author}</dc:creator>'
            '<dc:language>en</dc:language><dc:identifier id="id">e2e-epub</dc:identifier>'
            f'</metadata><manifest><item id="ncx" href="toc.ncx" '
            f'media-type="application/x-dtbncx+xml"/>{manifest}</manifest>'
            f'<spine toc="ncx">{spine}</spine></package>',
        )
        z.writestr(
            "toc.ncx",
            '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" '
            f'version="2005-1"><navMap>{nav}</navMap></ncx>',
        )
        for i, name in enumerate(chapters):
            z.writestr(f"c{i}.xhtml", page(name, f"<p>{words}</p>" + f"<p>{_PROSE}</p>" * 6))


def _panel(label: str, n: int) -> bytes:
    img = Image.new("RGB", (400, 600), tuple(int(c * 255) for c in _color(f"{label}{n}")))
    draw = ImageDraw.Draw(img)
    draw.rectangle((20, 20, 380, 580), outline="white", width=4)
    draw.text((40, 40), f"{label}\npage {n}", fill="white", font_size=28)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=70)
    return out.getvalue()


def comic(path: pathlib.Path, title: str, pages: int = 4) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    members = [(f"page{n:02d}.jpg", _panel(title, n)) for n in range(1, pages + 1)]
    if path.suffix == ".cbt":
        with tarfile.open(path, "w") as tar:
            for name, data in members:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members:
            z.writestr(name, data)
        z.writestr(
            "ComicInfo.xml",
            f"<ComicInfo><Title>{title}</Title><Writer>Odalys Finch</Writer></ComicInfo>",
        )


def archive(path: pathlib.Path, files: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)


def opf(
    path: pathlib.Path, title: str, author: str, publisher: str, year: int, subjects: Sequence[str]
) -> None:
    """A Calibre-style sidecar beside a book."""
    tags = "".join(f"<dc:subject>{s}</dc:subject>" for s in subjects)
    path.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">'
        f"<dc:title>{title}</dc:title>"
        f'<dc:creator opf:role="aut">{author}</dc:creator>'
        f"<dc:publisher>{publisher}</dc:publisher><dc:date>{year}-03-01</dc:date>"
        "<dc:description>Read from the sidecar beside the book.</dc:description>"
        f"{tags}</metadata></package>",
        encoding="utf-8",
    )
