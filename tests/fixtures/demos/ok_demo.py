"""Fixture demo: two narrated clicks; teardown writes a marker file."""
import os
from pathlib import Path

NARRATION = [
    ("first", "Click the button once."),
    ("second", "And click it again."),
]

DEMO = {"base_url": os.environ["SR_TEST_URL"]}


def setup(demo):
    demo.page.goto("/index.html")


def run(demo):
    with demo.voiceover("first"):
        demo.click(demo.page.locator("#inc"))
    with demo.voiceover("second"):
        demo.click(demo.page.locator("#inc"))


def teardown(demo):
    Path(os.environ["SR_TEST_MARKER"]).write_text("teardown ran")
