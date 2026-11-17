"""Fixture demo: clicks a selector that does not exist."""
import os
from pathlib import Path

NARRATION = [("only", "This click will fail.")]

DEMO = {"base_url": os.environ["SR_TEST_URL"]}


def run(demo):
    demo.page.goto("/index.html")
    with demo.voiceover("only"):
        demo.page.click("#does-not-exist", timeout=1000)


def teardown(demo):
    Path(os.environ["SR_TEST_MARKER"]).write_text("teardown ran")
