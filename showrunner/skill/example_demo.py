"""Example demo: a small page bundled with showrunner (showrunner/example_site/).

`showrunner selftest` serves that page and dry-runs this demo against it.
Use it as the reference shape for a new demo.
"""
import os

NARRATION = [
    ("intro", "Here is a small test page."),
    ("count", "Click the button to bump the counter."),
    ("name", "Then type a name into the form."),
]

DEMO = {"base_url": os.environ.get("SHOWRUNNER_EXAMPLE_URL", "http://127.0.0.1:8765"), "voice": "pr"}


def setup(demo):
    demo.page.goto("/index.html")


def run(demo):
    demo.title("A tiny counter", "Click, count, and say who you are")
    with demo.voiceover("intro"):
        demo.highlight(demo.page.locator("h2"))
    with demo.voiceover("count"):
        demo.zoom(demo.page.locator("#inc"))
        demo.click(demo.page.locator("#inc"))
        demo.click(demo.page.locator("#inc"))
    with demo.voiceover("name"):
        demo.type(demo.page.locator("#name"), "Ada")
    demo.title("That's it", "Your demo goes here")
