"""Fixture demo: same as ok_demo but teardown waits ~2 s on the page (must stay off camera)."""
import os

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
    demo.page.wait_for_timeout(2000)
