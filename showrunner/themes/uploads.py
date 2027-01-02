"""Checks the font and logo files added in the theme editor, and keeps them beside theme.css.

The name and type a browser gives for a file are only hints: what it is comes from its content.
"""
import re
import struct
import unicodedata
import zlib
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from xml.etree import ElementTree

FONT_TYPES = {b"wOF2": "woff2", b"wOFF": "woff", b"OTTO": "otf", b"\0\1\0\0": "ttf", b"true": "ttf"}
WEIGHTS = {  # as in file names; the first that matches counts, so "bold" comes after "semibold"
    "thin": 100, "hairline": 100, "extralight": 200, "ultralight": 200, "semibold": 600,
    "demibold": 600, "extrabold": 800, "ultrabold": 800, "light": 300, "medium": 500, "bold": 700,
    "black": 900, "heavy": 900}
STYLE_WORDS = "thin|hairline|extra|ultra|semi|demi|light|regular|normal|book|medium|bold|black|" \
              "heavy|italic|oblique|[1-9]00"
MAX_TABLE = 1_000_000  # the tables read here are a few KB; a bigger one is not worth unpacking


@dataclass(frozen=True)
class Font:
    kind: str  # the file extension
    family: str
    weight: str  # as in CSS; a variable font has a range
    italic: bool

    def rule(self, file: str) -> str:
        style = "italic" if self.italic else "normal"
        return (f'@font-face {{\n  font-family: "{self.family}"; font-weight: {self.weight}; '
                f'font-style: {style};\n  src: url("{file}");\n}}')


def read_font(name: str, data: bytes) -> Font:
    """What a font file is, so that several files of one family work as one.

    woff2 is packed with Brotli, which Python can't unpack, so there the file's name says it."""
    kind = FONT_TYPES.get(data[:4])
    if not kind:
        raise ValueError(f"{name} isn't a font showrunner can use: "
                         "add a woff2, woff, ttf or otf file")
    try:
        if kind.startswith("woff") and struct.unpack_from(">I", data, 8)[0] != len(data):
            raise ValueError
        family, weight, italic = _from_name(name) if kind == "woff2" else _from_tables(name, data)
    except (struct.error, zlib.error, KeyError, ValueError) as e:
        raise ValueError(f"{name} can't be used: the font file is damaged") from e
    # only what is safe unescaped inside quotes, and in the editor's own list of fonts
    family = " ".join(re.sub(r"[^\w .&+-]", " ", family).split())[:60]
    return Font(kind, family or "Brand font", weight, italic)


def _from_name(name: str) -> tuple[str, str, bool]:
    """From Acme_Sans-BoldItalic.woff2, Acme[wght].woff2 or Acme-Variable-Italic.woff2."""
    stem, *variable = re.split(r"[-_. ]?(?:variable|\[)", Path(name).stem, maxsplit=1, flags=re.I)
    m = re.fullmatch(rf"(.+?)(?:[-_. ]((?:[-_. ]?(?:{STYLE_WORDS}))+))?", stem, re.I)
    family, style = (m[1], re.sub(r"[-_. ]", "", m[2] or "").lower()) if m else (stem, "")
    number = re.search(r"\d+", style)
    weight = int(number[0]) if number else next((w for k, w in WEIGHTS.items() if k in style), 400)
    slant = style + "".join(variable).lower()
    return (re.sub(r"[-_.]", " ", family), "100 900" if variable else str(weight),
            "italic" in slant or "oblique" in slant)


def _from_tables(name: str, data: bytes) -> tuple[str, str, bool]:
    tables = _tables(data)
    os2 = tables[b"OS/2"]
    [weight], [flags] = struct.unpack_from(">H", os2, 4), struct.unpack_from(">H", os2, 62)
    span = _weight_range(tables[b"fvar"]) if b"fvar" in tables else None
    return (_family(tables[b"name"]) or Path(name).stem, span or str(min(max(weight, 1), 1000)),
            bool(flags & 0b10_0000_0001))  # italic, oblique


def _tables(data: bytes) -> dict[bytes, bytes]:
    woff = data[:4] == b"wOFF"
    total = struct.unpack_from(">H", data, 12 if woff else 4)[0]
    tables = {}
    for i in range(total):
        if woff:
            tag, start, size, full = struct.unpack_from(">4sIII", data, 44 + 20 * i)
        else:
            tag, _, start, size = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            full = size
        if start + size > len(data):
            raise ValueError("cut short")
        if tag in (b"name", b"OS/2", b"fvar"):
            table = data[start:start + size]
            tables[tag] = zlib.decompressobj().decompress(table, MAX_TABLE) if size < full else table
    return tables


def _family(table: bytes) -> str:
    """The family that all its weights share, if it says, else the one older programs use."""
    _, total, strings = struct.unpack_from(">HHH", table)
    best, found = (0, 0, 0), ""
    for i in range(total):
        platform, _, language, what, size, at = struct.unpack_from(">6H", table, 6 + 12 * i)
        if what not in (1, 16):
            continue
        rank = (what, platform != 1, language in (0, 0x409))  # English before translations
        if rank > best:
            text = table[strings + at:strings + at + size]
            best = rank
            found = text.decode("mac_roman" if platform == 1 else "utf-16-be", errors="replace")
    return found


def _weight_range(table: bytes) -> str | None:
    """The weights a variable font can have."""
    first, _, axes, step = struct.unpack_from(">4H", table, 4)
    for i in range(axes):
        tag, low, _, high = struct.unpack_from(">4siii", table, first + step * i)
        if tag == b"wght":
            return f"{max(low >> 16, 1)} {min(high >> 16, 1000)}"
    return None


def logo_kind(name: str, data: bytes) -> str:
    """The file extension for an image."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    try:
        if ElementTree.fromstring(data).tag == "{http://www.w3.org/2000/svg}svg":
            return "svg"
    except (ElementTree.ParseError, ValueError, LookupError):  # LookupError: an unknown encoding
        pass
    raise ValueError(f"{name} isn't an image showrunner can use: add an svg, png, jpg or webp file")


def keep(folder: Path, name: str, kind: str, data: bytes) -> str:
    """Put the file in `folder` under a safe version of its name, and return that.

    A different file of that name is left alone, and this one gets a number."""
    stem = unicodedata.normalize("NFKD", re.split(r"[/\\]", name)[-1].rpartition(".")[0])
    stem = re.sub(r"[^A-Za-z0-9_]+", "-", stem.encode("ascii", "ignore").decode()).strip("-")[:60]
    for n in count(1):
        path = folder / f"{stem or 'file'}{f'-{n}' if n > 1 else ''}.{kind}"
        try:
            with path.open("xb") as f:  # x: never an existing file, nor through a link
                try:
                    f.write(data)
                    f.flush()
                except OSError:
                    path.unlink()
                    raise
            return path.name
        except FileExistsError:
            if path.is_file() and not path.is_symlink() and path.read_bytes() == data:
                return path.name
    raise AssertionError("unreachable")
