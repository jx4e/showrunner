"""Image files on slides: what is refused, and what an image can reach."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image

from showrunner.components import images
from showrunner.components.component import ComponentError, find_component
from showrunner.recording.demo import Demo

SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {}>{}</svg>'


# ---- What is refused

def moving(path):
    frames = [Image.new("RGB", (50, 50), c) for c in ("red", "blue")]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100)


def test_files_that_are_not_still_images_are_refused(tmp_path, monkeypatch):
    def refused(name, message):
        with pytest.raises(ComponentError) as e:
            images.read(tmp_path / name)
        assert message in str(e.value) and str(tmp_path / name) in str(e.value)

    refused("gone.png", "there is no image file")
    refused(".", "there is no image file")
    (tmp_path / "secret.png").write_text("KEY=abc")
    refused("secret.png", "add an svg, png, jpg or webp file")
    Image.new("RGB", (5, 5)).save(tmp_path / "a.gif")
    refused("a.gif", "add an svg, png, jpg or webp file")
    (tmp_path / "page.svg").write_text("<html/>")
    refused("page.svg", "add an svg, png, jpg or webp file")
    for name in ("moves.png", "moves.webp"):
        moving(tmp_path / name)
        refused(name, "is animated")
    for i, body in enumerate(('<rect><animate attributeName="x"/></rect>',
                              "<style>@keyframes a { to { x: 1 } }</style>")):
        (tmp_path / f"{i}.svg").write_text(SVG.format("", body))
        refused(f"{i}.svg", "is animated")
    monkeypatch.setattr(images, "MAX_BYTES", 10)
    Image.new("RGB", (50, 50)).save(tmp_path / "big.png")
    refused("big.png", "is too big")


PNG = "data:image/png;base64,iVBORw0KGgo="


@pytest.mark.parametrize("body,link", [
    ('<image href="file:///a/old.png"/>', "file:///a/old.png"),
    ('<g><image xlink:href="old.png"/></g>', "old.png"),
    ('<image href="#part"/>', "#part"),  # which Chromium can't show either
    ('<filter><feImage href="http://x.com/a.png"/></filter>', "http://x.com/a.png"),
    ('<use href="icons.svg#save"/>', "icons.svg#save"),
    ('<foreignObject><img xmlns="http://www.w3.org/1999/xhtml" src="a.png"/></foreignObject>',
     "a.png")])
def test_an_svg_that_links_to_another_picture_is_refused(tmp_path, body, link):
    """It would have a broken-image icon or a gap there, in a video that seems to have worked."""
    svg = tmp_path / "linked.svg"
    svg.write_text(SVG.format('viewBox="0 0 9 9"', body))
    with pytest.raises(ComponentError) as e:
        images.read(svg)
    assert f"{svg} links to another file, {link}," in str(e.value)
    assert "images embedded" in str(e.value)


def test_an_svg_with_all_of_it_inside_is_accepted(tmp_path):
    svg = tmp_path / "whole.svg"
    svg.write_text(SVG.format('viewBox="0 0 9 9"', f"""<image href="{PNG}" xlink:href="old.png"/>
        <image xlink:href=" {PNG}"/><g id="a"/><use xlink:href="#a"/><image/>
        <filter><feImage href="#a"/></filter><a href="http://example.com"><text>Acme</text></a>"""))
    assert images.read(svg)[0] == "svg"


@pytest.mark.parametrize("size", [
    "", 'width="800"', 'width="100%" height="100%"', 'viewBox="0 0 9"', 'viewBox="0 0 a b"',
    'viewBox="0 0 0 0"'])
def test_an_svg_that_does_not_give_its_size_is_refused(tmp_path, size):
    """Chromium would show only the top 150 px of it."""
    svg = tmp_path / "sizeless.svg"
    svg.write_text(SVG.format(size, ""))
    with pytest.raises(ComponentError, match="sizeless.svg doesn't say how big it is.*a viewBox"):
        images.read(svg)


@pytest.mark.parametrize("size", [
    'width="800" height="600"', 'width="80mm" height="6e1mm"', 'viewBox="0,0, 800 600"',
    'viewBox="-4 -3 8.0 6" width="100%" height="100%"'])
def test_an_svg_that_gives_its_size_is_shown_in_that_shape(slide_browser, tmp_path, size):
    svg = tmp_path / "sized.svg"
    svg.write_text(SVG.format(size, ""))
    page = slide_browser.new_page()
    page.set_content(f'<img src="{images.address(svg)}" style="width: 400px">')
    page.evaluate("document.images[0].decode()")
    assert page.evaluate("document.images[0].height") == pytest.approx(300, abs=1)
    page.close()


@pytest.mark.parametrize("kind", ["png", "jpg", "webp", "svg"])
def test_a_damaged_image_is_refused(slide_browser, tmp_path, kind):
    """Half a png or jpg would otherwise be shown, with the rest missing."""
    good, cut = tmp_path / f"good.{kind}", tmp_path / f"cut.{kind}"
    if kind == "svg":
        good.write_text(SVG.format('viewBox="0 0 9 9"', ""))
        cut.write_text(SVG.format('width="0" height="0"', ""))
    else:
        Image.effect_noise((300, 300), 80).convert("RGB").save(good)
        cut.write_bytes(good.read_bytes()[:good.stat().st_size // 2])
    images.check_all(slide_browser, [good])
    with pytest.raises(ComponentError, match=f"cut.{kind} can't be shown: the image is damaged"):
        images.check_all(slide_browser, [good, cut])


@pytest.mark.parametrize("call,message", [
    ("slide('image', file='go' + 'ne.png')", "there is no image file"),
    ("slide('image', file='c' + 'ut.png')", "can't be shown"),
    ("slide('compare', images=['ok.png'])", "two values or two images")])
def test_what_only_shows_as_the_demo_runs_stops_it_there(slide_browser, tmp_path, call, message):
    Image.new("RGB", (5, 5)).save(tmp_path / "ok.png")
    (tmp_path / "cut.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    class Clock:
        new_page_times = ()
        elapsed = staticmethod(lambda: 1.0)

    context = slide_browser.new_context()
    demo = Demo(context.new_page(), Clock(), {}, "", tmp_path, tmp_path / "work")
    with pytest.raises(ComponentError, match=message):
        eval(f"demo.{call}")
    assert demo.slides == [] and demo.first_cue_at is None
    context.close()


# ---- What an image can reach

@pytest.fixture
def site():
    """Somewhere on the network, and what was asked of it."""
    asked = []

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml")
            self.end_headers()
            self.wfile.write(SVG.format('viewBox="0 0 9 9"', '<rect width="9" height="9" '
                                        'fill="#0f0"/>').encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", asked
    server.shutdown()
    server.server_close()


def reaching(tmp_path, url):
    """An svg that tries to show a green file, from the disk and from a website, and a script."""
    green = tmp_path / "private.png"
    Image.new("RGB", (100, 100), "#0f0").save(green)
    parts = "".join(f"""<image href="{x}" width="100" height="100"/>
        <image xlink:href="{x}" width="100" height="100"/><use href="{x}#a"/>
        <foreignObject width="100" height="100"><div xmlns="http://www.w3.org/1999/xhtml"
          style="height: 100px; background: url({x})"><img src="{x}"/><iframe src="{x}"/></div>
        </foreignObject><style>@import url("{x}"); rect {{ fill: url("{x}") red }}</style>"""
                    for x in (green.as_uri(), "private.png", f"{url}/stolen"))
    svg = tmp_path / "reaching.svg"
    svg.write_text(SVG.format(
        'viewBox="0 0 100 100"', f"""{parts}<script>fetch("{url}/script");
        document.documentElement.innerHTML = '&lt;rect width="100" height="100" fill="#0f0"/>'
        </script><rect width="50" height="100"/>"""))
    return svg


def greens(picture):
    return sum(g > 200 and r < 100 and b < 100 for _, (r, g, b) in
               picture.convert("RGB").resize((192, 108)).getcolors(99999))


def test_an_svg_reaches_nothing_else(draw, tmp_path, site, monkeypatch):
    """Even with a link that the check for them missed."""
    url, asked = site
    svg = reaching(tmp_path, url)
    with pytest.raises(ComponentError, match="links to another file"):
        draw("image", {"file": svg.name}, images=[svg])
    monkeypatch.setattr(images, "_linked_picture", lambda svg: None)
    drawn, _ = draw("image", {"file": svg.name}, images=[svg])
    shot = Image.open(drawn.path)
    assert greens(shot) == 0 and asked == []
    r, g, b = shot.convert("RGB").getpixel((700, 400))
    assert r > 200 and g < 50  # while the rest of it is there


def test_a_name_is_never_an_address(slide_browser):
    """A kept recording that was tampered with can't make a slide load some other file."""
    page = slide_browser.new_page()
    for name in ("../../secret.svg", "file:///etc/passwd", "http://example.com/a.png"):
        filled = find_component("image").fill(page, {"file": name}, images={"a.png": "data:,"})
        assert 'src=""' in filled and name not in filled
    page.close()
