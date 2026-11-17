"""Fixture demo: declares two lines but speaks only one."""
import os

NARRATION = [
    ("spoken", "This line is spoken."),
    ("forgotten", "This line never is."),
]

DEMO = {"base_url": os.environ["SR_TEST_URL"]}


def run(demo):
    demo.page.goto("/index.html")
    with demo.voiceover("spoken"):
        demo.page.click("#inc")
