"""Fixture demo: navigates the main frame to a non-local host."""
import os

NARRATION = [("only", "Leave the site.")]

DEMO = {"base_url": os.environ["SR_TEST_URL"]}


def run(demo):
    demo.page.goto("/index.html")
    with demo.voiceover("only"):
        demo.page.goto("http://example.invalid/")
