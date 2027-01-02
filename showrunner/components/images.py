"""The image files that slides show: checking them, and putting them in a slide.

A slide is given an image's content, in a data: address, and never where the file is. It shows it
in an <img>, where Chromium runs no script of an svg and loads nothing that it refers to. So
nothing else on disk or on the network can end up in a video.
"""
import base64
import re
from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree

from playwright.sync_api import Browser, Page
from playwright.sync_api import Error as PlaywrightError

from ..themes.uploads import keep, logo_kind
from .component import ComponentError

MIME = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "svg": "image/svg+xml"}
MAX_BYTES = 15_000_000
# A cut-off png or jpg still counts as loaded, and shows its top half. Making a bitmap of it
# fails, but that can't be done with an svg.
SHOWS = """async ([address, isDrawing]) => {
  const image = new Image();
  image.src = address;
  await image.decode();
  if (!isDrawing) await createImageBitmap(await (await fetch(address)).blob());
  return image.naturalWidth > 0 && image.naturalHeight > 0;
}"""


def read(path: Path) -> tuple[str, bytes]:
    """The image's kind, as in MIME, and its content. What a file is called doesn't matter."""
    try:
        if not path.is_file():
            raise ComponentError(f"there is no image file {path}; name it relative to the demo "
                                 "script, and have it there before recording starts")
        if path.stat().st_size > MAX_BYTES:
            raise ComponentError(f"{path} is too big: an image can have "
                                 f"{MAX_BYTES // 1_000_000} MB at most; save a smaller one")
        data = path.read_bytes()
    except (OSError, ValueError) as e:
        raise ComponentError(f"can't read the image file {path}: {e}") from None
    try:
        kind = logo_kind(str(path), data)
    except ValueError as e:
        raise ComponentError(str(e)) from None
    if _moves(kind, data):  # its clock can't be stopped, so each render would differ
        raise ComponentError(f"{path} is animated, and a slide can only show a still image; "
                             "save one frame of it as a png")
    if kind == "svg":
        _check_svg(path, ElementTree.fromstring(data))
    return kind, data


def _moves(kind: str, data: bytes) -> bool:
    if kind == "png":
        return b"acTL" in data.partition(b"IDAT")[0]
    if kind == "webp":
        return data[12:16] == b"VP8X" and bool(data[20] & 2)
    return kind == "svg" and bool(re.search(rb"<(\w+:)?(animate\w*|set)\b|@keyframes", data))


def _check_svg(path: Path, svg: ElementTree.Element) -> None:
    """Refuse a drawing that would be shown with a part missing, which Chromium doesn't report."""
    if link := _linked_picture(svg):
        raise ComponentError(f"{path} links to another file, {link[:100]}, which a slide can't "
                             "load; save it again with its images embedded")
    if not _has_size(svg):  # Chromium would make it 150 px high, and cut off the rest
        raise ComponentError(f"{path} doesn't say how big it is, so a part could be cut off; "
                             "save it again with a viewBox")


def _linked_picture(svg: ElementTree.Element) -> str | None:
    """The first picture that is in another file. A missing one is left out, or shown as an icon."""
    for element in svg.iter():
        name = str(element.tag).rpartition("}")[2]
        if name not in ("image", "feImage", "use", "img"):
            continue
        link = element.get("src") if name == "img" else element.get(
            "href", element.get("{http://www.w3.org/1999/xlink}href"))
        # A use or an feImage can also show another part of the same drawing.
        inside = ("data:", "#") if name in ("use", "feImage") else "data:"
        if link and not link.strip().lower().startswith(inside):
            return link
    return None


def _has_size(svg: ElementTree.Element) -> bool:
    """Whether it has a viewBox, or a width and a height that aren't a share of the page."""
    box = re.split(r"[\s,]+", svg.get("viewBox", "").strip())
    try:
        if len(box) == 4 and min([float(x) for x in box][2:]) > 0:
            return True
    except ValueError:
        pass
    return all(re.fullmatch(r"\s*\+?[\d.]+(e[+-]?\d+)?[a-z]*\s*", svg.get(side, ""), re.I)
               for side in ("width", "height"))


def copy(path: Path, folder: Path) -> Path:
    """Put a copy in `folder`, under a name that no other image there has."""
    kind, data = read(path)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / keep(folder, path.name, kind, data)


def address(path: Path) -> str:
    """The whole image as a data: address."""
    kind, data = read(path)
    return f"data:{MIME[kind]};base64,{base64.b64encode(data).decode()}"


def check_shows(page: Page, files: Sequence[Path]) -> None:
    """Refuse a damaged image, which only a browser can tell. Any blank `page` will do."""
    for path in files:
        source = address(path)
        try:
            shows = page.evaluate(SHOWS, [source, source.startswith(f"data:{MIME['svg']}")])
        except PlaywrightError:
            shows = False
        if not shows:
            raise ComponentError(f"{path} can't be shown: the image is damaged or empty; "
                                 "save it again")


def check_all(browser: Browser, files: Sequence[Path]) -> None:
    if files:
        page = browser.new_page()
        try:
            check_shows(page, files)
        finally:
            page.close()
