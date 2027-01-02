"""Where showrunner keeps things.

The package holds only code and bundled assets (skill, example, check script).
Everything personal - API key and voice ID, settings, saved logins, demo scripts,
themes, environment notes, audio and video - lives in DATA_DIR: ~/.showrunner, or
$SHOWRUNNER_HOME if set.
"""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
SKILL_DIR = PACKAGE_DIR / "skill"
UI_DIR = PACKAGE_DIR / "ui"  # built from ui/ at the top of the repo
EXAMPLE_DEMO = SKILL_DIR / "example_demo.py"
EXAMPLE_SITE = PACKAGE_DIR / "example" / "site"
CHECK_SCRIPT = PACKAGE_DIR / "video" / "check_video.sh"

DATA_DIR = Path(os.environ.get("SHOWRUNNER_HOME", "~/.showrunner")).expanduser()
ENV_FILE = DATA_DIR / ".env"
SETTINGS_FILE = DATA_DIR / "settings.json"  # choices made in the app
AUTH_DIR = DATA_DIR / "auth"
DEMOS_DIR = DATA_DIR / "demos"
THEMES_DIR = DATA_DIR / "themes"
ENV_CHECKS_DIR = DATA_DIR / "env-checks"
MEDIA_DIR = DATA_DIR / "media"
CACHE_DIR = MEDIA_DIR / "voiceovers"

CLAUDE_SKILL_TARGET = Path("~/.claude/skills/showrunner-demo").expanduser()
