import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from showrunner.app.library import Library, summarize


def make_video(path, color="red", seconds=2, date=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color={color}:size=320x180:rate=10:duration={seconds}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    if date:
        os.utime(path, (date, date))
    return path


@pytest.fixture
def library(tmp_path):
    (tmp_path / "demos").mkdir()
    return Library(tmp_path / "demos", tmp_path / "media")


def script(library, name, date):
    path = library.scripts / f"{name}.py"
    path.write_text("")
    os.utime(path, (date, date))


def test_nothing_yet(tmp_path):
    assert Library(tmp_path / "no", tmp_path / "where").demos() == []


def test_lists_every_demo_newest_first(library):
    make_video(library.folder / "both/both.mp4", seconds=3, date=3000)
    make_video(library.folder / "both/both.dry.mp4", seconds=2, date=2000)
    make_video(library.folder / "selftest/example_demo.dry.mp4", date=5000)  # not named after it
    (library.folder / "broke").mkdir()
    (library.folder / "broke/error.txt").write_text("boom")
    os.utime(library.folder / "broke/error.txt", (4000, 4000))
    (library.folder / "empty").mkdir()
    (library.folder / ".DS_Store").write_text("")
    script(library, "both", 9000)  # has a video, so its date is the video's
    script(library, "unrecorded", 1000)
    script(library, "_shared", 1000)

    demos = library.demos()
    assert [(d["name"], d["date"]) for d in demos] == [
        ("selftest", 5000), ("broke", 4000), ("both", 3000), ("unrecorded", 1000)]
    assert [v["kind"] for v in demos[0]["videos"]] == ["dry"]
    assert demos[1]["error"]["summary"] == "boom" and demos[1]["error"]["image"] is None
    real, dry = demos[2]["videos"]
    assert (real["kind"], dry["kind"]) == ("real", "dry")
    assert real["seconds"] == pytest.approx(3) and dry["seconds"] == pytest.approx(2)
    assert real["size"] == (library.folder / "both/both.mp4").stat().st_size
    assert demos[3]["videos"] == [] and demos[3]["error"] is None


def test_length_is_measured_again_only_when_the_video_changes(library, monkeypatch):
    path = make_video(library.folder / "a/a.mp4", seconds=2)
    assert library.demos()[0]["videos"][0]["seconds"] == pytest.approx(2)
    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", lambda *a, **k: pytest.fail("measured again"))
        assert library.demos()[0]["videos"][0]["seconds"] == pytest.approx(2)
    make_video(path, seconds=4)
    assert library.demos()[0]["videos"][0]["seconds"] == pytest.approx(4)


def test_an_unfinished_video_is_listed_without_a_length(library):
    (library.folder / "a").mkdir(parents=True)
    (library.folder / "a/a.mp4").write_bytes(b"not finished")
    assert library.demos()[0]["videos"][0]["seconds"] is None
    assert library.thumbnail("a", "real") is None


def test_what_links_outside_the_media_folder_is_ignored(library, tmp_path):
    outside = make_video(tmp_path / "outside/outside.mp4")
    library.folder.mkdir(parents=True)
    (library.folder / "linked").symlink_to(outside.parent)
    (library.folder / "a").mkdir()
    (library.folder / "a/a.mp4").symlink_to(outside)
    (library.folder / "a/error.txt").symlink_to(outside)
    assert library.demos() == []
    for name in ("linked", "a", "..", ".", "", "../../outside"):
        assert library.video(name, "real") is None
        assert library.thumbnail(name, "real") is None


def test_thumbnail_follows_the_video(library):
    path = make_video(library.folder / "a/a.mp4", "red")
    first = library.thumbnail("a", "real")
    assert first.is_relative_to(library.thumbnails)
    made = first.stat().st_mtime_ns
    assert library.thumbnail("a", "real") == first and first.stat().st_mtime_ns == made
    make_video(path, "blue")
    second = library.thumbnail("a", "real")
    r, _, b = Image.open(second).convert("RGB").getpixel((50, 50))
    assert b > 200 and r < 50
    assert list(second.parent.iterdir()) == [second]  # the old one is gone
    assert library.thumbnail("a", "dry") is None


def test_a_very_short_video_has_a_thumbnail(library):
    make_video(library.folder / "a/a.mp4", seconds=0.3)
    assert library.thumbnail("a", "real")


def test_simultaneous_thumbnails_are_whole(library):
    make_video(library.folder / "a/a.mp4")
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda _: library.thumbnail("a", "real").read_bytes(), range(8)))
    assert len(set(made)) == 1 and made[0].endswith(b"\xff\xd9")
    assert len(list((library.thumbnails / "a").iterdir())) == 1


def test_summarize_finds_what_went_wrong():
    first = "Traceback (most recent call last):\n  File \"a.py\", line 1\nValueError: first\n"
    assert summarize(first) == "ValueError: first"
    assert summarize(first + "\nDuring handling of the above exception, another exception occurred:"
                     "\n\nTraceback (most recent call last):\n  File \"b.py\", line 2\n"
                     "playwright._impl._errors.TimeoutError: Page.click: Timeout 1000ms exceeded.\n"
                     "Call log:\n  - waiting for locator(\"#x\")\n") \
        == "TimeoutError: Page.click: Timeout 1000ms exceeded."
    assert summarize("") == "No details were saved."


def test_half_written_videos_are_not_listed(library):
    """`record` and `render` write a part file next to the video, then rename it."""
    make_video(library.folder / "a/a.dry.mp4", date=1000)
    (library.folder / "a/a.dry.1a2b3c4d.part.mp4").write_bytes(b"half a video")
    (library.folder / "a/a.5e6f7a8b.part.mp4").write_bytes(b"half a video")
    assert [v["kind"] for v in library.demos()[0]["videos"]] == ["dry"]


def test_a_recording_without_a_video_is_listed(library):
    """A slide that doesn't fit stops the video, and can be put right without recording again."""
    folder = library.folder / "stopped" / "recording.dry"
    folder.mkdir(parents=True)
    (folder / "recording.json").write_text("{}")
    [demo] = library.demos()
    assert demo["name"] == "stopped" and demo["recordings"] == ["dry"] and demo["videos"] == []
