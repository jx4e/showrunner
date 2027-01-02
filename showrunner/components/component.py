"""Finding a slide component, checking the settings a demo gives it, and filling in its HTML."""
import json
import math
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from playwright.sync_api import Error, Page

COMPONENTS_DIR = Path(__file__).parent
FILL_JS = Path(__file__).with_name("fill.js")
TYPES: dict[str, tuple[type, ...]] = {
    "text": (str,), "number": (int, float), "true or false": (bool,), "a list": (list,),
    "a list of texts": (list,), "a dict": (dict,), "an image file": (str,),
    "a list of image files": (list,)}


class ComponentError(Exception):
    """A slide names an unknown component, or its settings don't fit."""


@dataclass(frozen=True)
class Component:
    name: str
    settings: dict[str, dict]  # as in settings.toml: name -> type and, unless required, default

    @property
    def html(self) -> Path:
        return COMPONENTS_DIR / self.name / "component.html"

    @property
    def css(self) -> Path:
        return COMPONENTS_DIR / self.name / "component.css"

    def check(self, given: dict) -> dict:
        """`given` as the plain data that a kept recording can hold, if it fits the settings."""
        checked = self.check_some(given)
        missing = [name for name, setting in self.settings.items()
                   if "default" not in setting and name not in given]
        if missing:
            raise ComponentError(f"{self.name!r} slide needs {', '.join(missing)}; "
                                 f"its settings are: {', '.join(self.settings)}")
        return checked

    def check_some(self, given: dict) -> dict:
        """`check`, for changes to a slide: these can leave out a required setting."""
        valid = ", ".join(self.settings)
        checked = {}
        for name, value in given.items():
            if name not in self.settings:
                raise ComponentError(f"{self.name!r} slide has no setting {name!r}; "
                                     f"choose from: {valid}")
            kind = self.settings[name]["type"]
            try:
                plain = json.loads(json.dumps(value, allow_nan=False))
            except (TypeError, ValueError):
                plain = None
            if (not isinstance(plain, TYPES[kind])
                    or (kind == "number" and isinstance(plain, bool))
                    or (kind in ("a list of texts", "a list of image files")
                        and not all(isinstance(x, str) for x in plain))):
                inside = (" made only of plain text, numbers, lists and dicts"
                          if kind in ("a list", "a dict") else "")
                raise ComponentError(f"{self.name!r} slide: {name} must be {kind}{inside}, "
                                     f"got {value!r}")
            checked[name] = plain
        return checked

    def is_image(self, name: str) -> bool:
        return "image file" in self.settings[name]["type"]

    def with_images(self, settings: dict, change: Callable[[str], str]) -> dict:
        """`settings` with `change` made to the name of each image file."""
        return {name: value if not self.is_image(name) else
                [change(x) for x in value] if isinstance(value, list) else change(value)
                for name, value in settings.items()}

    def fill(self, page: Page, given: dict, times: Sequence[float] = (),
             end: float = math.inf, images: Mapping[str, str] = {}) -> str:
        """The slide's HTML, with its steps at `times` and its last frame at `end`. Any `page` will
        do that allows eval: it only lends its JavaScript. `images`: see `markup`."""
        return self._fill(page, given, times, end, images)[0]

    def count_steps(self, page: Page, given: dict) -> int:
        """How many steps the slide has, which only filling in its HTML can tell."""
        return self._fill(page, given, (), math.inf, {})[1]

    def markup(self, given: dict, images: Mapping[str, str] = {}) -> tuple[str, dict]:
        """What fill.js needs of the component and its settings.

        `images` has the address to load each image file from. One that isn't there gets none, so
        that a name can never be used as the address of some other file."""
        defaults = {name: x["default"] for name, x in self.settings.items() if "default" in x}
        settings = self.with_images(defaults | self.check(given), lambda x: images.get(x, ""))
        return (self.html.read_text(encoding="utf-8"),
                {name: _in_pairs(x) for name, x in settings.items()})

    def _fill(self, page: Page, given: dict, times: Sequence[float], end: float,
              images: Mapping[str, str]) -> tuple[str, int]:
        source, settings = self.markup(given, images)
        try:
            text, count = page.evaluate(FILL_JS.read_text(), [source, settings, list(times), end])
        except Error as e:
            raise ComponentError(f"{self.html} can't be filled in: "
                                 f"{e.message.splitlines()[0]}") from e
        if text is None:
            raise ComponentError(f"{self.name!r} slide: {count}")
        return text, count


def _in_pairs(value):
    """`value` with its dicts written as fill.js reads them, which keeps their order."""
    if isinstance(value, dict):
        return {"pairs": [[key, _in_pairs(x)] for key, x in value.items()]}
    return [_in_pairs(x) for x in value] if isinstance(value, list) else value


def find_component(name: str) -> Component:
    names = sorted(x.parent.name for x in COMPONENTS_DIR.glob("*/settings.toml"))
    if name not in names:
        raise ComponentError(f"no slide component {name!r}; choose from: {', '.join(names)}")
    with (COMPONENTS_DIR / name / "settings.toml").open("rb") as f:
        return Component(name, tomllib.load(f))
