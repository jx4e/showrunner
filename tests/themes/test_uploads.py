import struct
import zlib

import pytest

from showrunner import paths
from showrunner.themes.uploads import keep, logo_kind, read_font

FIGTREE = paths.UI_DIR / "assets"
SVG = b'<?xml version="1.0"?><!-- x --><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3 1"/>'


def names(*records):
    """A `name` table. Each record: platform, language, which name, text."""
    texts = [t.encode("mac_roman" if p == 1 else "utf-16-be") for p, _, _, t in records]
    head, at = struct.pack(">HHH", 0, len(records), 6 + 12 * len(records)), 0
    for (platform, language, what, _), text in zip(records, texts):
        head += struct.pack(">6H", platform, 1, language, what, len(text), at)
        at += len(text)
    return head + b"".join(texts)


def make_font(name, weight=400, flags=0, woff=False, axes=()):
    tables = {b"OS/2": struct.pack(">HHH", 4, 0, weight) + bytes(56) + struct.pack(">H", flags) + bytes(14),
              b"name": name}
    if axes:
        tables[b"fvar"] = struct.pack(">8H", 1, 0, 16, 2, len(axes), 20, 0, 0) + b"".join(
            struct.pack(">4siiiHH", tag, low << 16, low << 16, high << 16, 0, 0) for tag, low, high in axes)
    index, body = b"", b""
    start = (44 + 20 * len(tables)) if woff else (12 + 16 * len(tables))
    for tag, table in tables.items():
        data = zlib.compress(table) if woff else table
        if woff and len(data) >= len(table):
            data = table
        at = start + len(body)
        index += (struct.pack(">4sIIII", tag, at, len(data), len(table), 0) if woff
                  else struct.pack(">4sIII", tag, 0, at, len(data)))
        body += data
    if woff:
        return struct.pack(">4sIIHH", b"wOFF", 0x10000, start + len(body), len(tables), 0) \
            + bytes(28) + index + body
    return struct.pack(">IHHHH", 0x10000, len(tables), 0, 0, 0) + index + body


@pytest.mark.parametrize("woff", [False, True])
def test_a_font_says_its_own_family_weight_and_style(woff):
    table = names((1, 0, 1, "Acme Sans Old"), (3, 0x409, 1, "Acme Sans SemiBold" + " " * 99),
                  (3, 0x407, 16, "Acme Sans Deutsch"), (3, 0x409, 16, "Acme Sans"))
    font = read_font("x-Thin.bin", make_font(table, 600, flags=1, woff=woff))
    assert (font.family, font.weight, font.italic) == ("Acme Sans", "600", True)
    assert font.kind == ("woff" if woff else "ttf")
    assert font.rule("a.ttf") == ('@font-face {\n  font-family: "Acme Sans"; font-weight: 600; '
                                  'font-style: italic;\n  src: url("a.ttf");\n}')


def test_a_variable_font_has_a_range_of_weights():
    table = names((3, 0x409, 1, "Acme"))
    font = read_font("a.ttf", make_font(table, axes=[(b"wdth", 50, 100), (b"wght", 200, 800)]))
    assert font.weight == "200 800"


@pytest.mark.parametrize("name,family,weight,italic", [
    ("Acme_Sans-SemiBoldItalic", "Acme Sans", "600", True), ("acme-latin-700-normal", "acme latin", "700", False),
    ("Acme-Extra-Light", "Acme", "200", False), ("Acme", "Acme", "400", False),
    ("Highlight", "Highlight", "400", False), ("Bold", "Bold", "400", False),
    ("Acme[wght]", "Acme", "100 900", False), ("Acme-Italic-VariableFont_wght", "Acme", "100 900", True),
    ("InterVariable", "Inter", "100 900", False), ("InterVariable-Italic", "Inter", "100 900", True),
    ("Acme-Variable-Italic", "Acme", "100 900", True), ("Acme[ital,wght]", "Acme", "100 900", False)])
def test_woff2_goes_by_the_file_name(name, family, weight, italic):
    data = (FIGTREE / "figtree-latin-400-normal.woff2").read_bytes()
    font = read_font(f"{name}.woff2", data)
    assert (font.kind, font.family, font.weight, font.italic) == ("woff2", family, weight, italic)


def test_a_family_name_cannot_spill_out_of_its_rule():
    font = read_font("a.ttf", make_font(names((3, 0x409, 1, 'A"; } body { x: url(y) \\ , /* \n B'))))
    assert font.family == "A body x url y B"


def test_files_that_are_not_what_they_say_are_refused():
    font = make_font(names((3, 0x409, 1, "Acme")), woff=True)
    for data in (b"", b"MZ nope", b"<svg/>", b"ttcf" + font[4:]):
        with pytest.raises(ValueError, match="a.ttf isn't a font"):
            read_font("a.ttf", data)
    woff2 = (FIGTREE / "figtree-latin-400-normal.woff2").read_bytes()
    for data in (font[:-5], font[:20], woff2[:-5], b"\0\1\0\0\xff\xff", b"\0\1\0\0"):
        with pytest.raises(ValueError, match="damaged"):
            read_font("a.ttf", data)
    for data in (b"", b"<html/>", b"<svg/>", SVG[:-3], b"GIF89a", font):
        with pytest.raises(ValueError, match="a.svg isn't an image"):
            logo_kind("a.svg", data)
    assert logo_kind("a.png", SVG) == "svg" and logo_kind("a", b"\xff\xd8\xff\xe0") == "jpg"


@pytest.mark.parametrize("name,kept", [
    ("logo.svg", "logo.svg"), ("../../evil.svg", "evil.svg"), ("C:\\x\\My Lögo (1).html", "My-Logo-1.svg"),
    ("..", "file.svg"), (".svg", "file.svg"), ("théme.css.svg", "theme-css.svg"), ("a\0b/\n.x", "file.svg"),
    ("x" * 300 + ".svg", "x" * 60 + ".svg")])
def test_file_names_are_made_safe(tmp_path, name, kept):
    assert keep(tmp_path, name, "svg", SVG) == kept
    assert (tmp_path / kept).read_bytes() == SVG


def test_existing_files_and_links_are_left_alone(tmp_path):
    folder = tmp_path / "theme"
    folder.mkdir()
    (folder / "logo.svg").write_bytes(b"mine")
    (folder / "logo-2.svg").symlink_to(tmp_path / "outside.svg")
    (folder / "logo-3.svg").mkdir()
    assert keep(folder, "logo.svg", "svg", SVG) == "logo-4.svg"
    assert keep(folder, "logo.svg", "svg", SVG) == "logo-4.svg"  # the same file again
    assert (folder / "logo.svg").read_bytes() == b"mine"
    assert not (tmp_path / "outside.svg").exists()
