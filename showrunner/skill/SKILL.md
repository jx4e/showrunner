---
name: showrunner-demo
description: Use when asked to record, make, or update a narrated demo, walkthrough, or screen-recording video of a web app, a feature, or a PR change (for PR reviewers or a client demo), in any repo - or when working with showrunner, demos/<name>.py files, NARRATION lists, demo.voiceover blocks, or media/demos output.
---

# Narrated browser demos with showrunner

The `showrunner` command (on PATH via `uv tool install`) is run from any repo. One demo =
one Python file `~/.showrunner/demos/<name>.py` holding a `NARRATION`
list and a `run(demo)` function. Showrunner replays it in headless Chromium
(1920x1080) with a visible fake cursor, voices each line with ElevenLabs
(cached), and muxes it to an mp4. You never record yourself exploring: you
explore first, then write a script that replays deterministically.

Reference implementation: `example_demo.py` in this skill's directory. Read it
before writing a new demo.

**Hard gate: no `record` of any kind, `--dry-run` included, until the
environment safety check (Workflow step 2) has passed for this repo.** A dry run
skips the voice, but it still drives the real local app and everything it's connected to.

## Environment facts

| Fact | Consequence |
|---|---|
| Invoke from any repo: `showrunner <record\|render\|timeline\|app\|theme\|login\|snapshot\|check\|credits> ...` | If `showrunner` isn't found, ask the user to install it (`uv tool install` from the showrunner repo, then `showrunner setup`); never copy showrunner into the app repo |
| Demo files: `~/.showrunner/demos/<name>.py`; `record <name>` finds them by bare name | Demo scripts never go inside the app repo |
| Outputs: `~/.showrunner/media/demos/<name>/<name>.mp4`; dry runs `<name>.dry.mp4` | The previous output for that name is deleted when a record starts, once its audio is ready |
| On failure: **no mp4** (an older one stays if only the audio couldn't be generated); `error.txt` (traceback) + `error.png` (screenshot at the failure, when the browser got that far) in the output dir | Read both before changing anything |
| `base_url` must be `localhost`/`127.0.0.1` unless `DEMO["allow_remote"] = True`; it must respond before launch | Start the dev server first. Don't set `allow_remote` without the user's say-so |
| ElevenLabs credits are limited and may be shared with the user's other projects | `"pr"` voice = `eleven_flash_v2_5` (~0.5 credit/char); `"client"` = `eleven_v4` (~1 credit/char). Check `showrunner credits` before long real runs |
| All narration audio is synthesized **before** recording starts | A real run pauses at startup while lines generate; that's normal |
| Key and voice ID in `~/.showrunner/.env`; all demos, logins and media live under `~/.showrunner/` | Never open, print, or cat `.env`. If a real run says a key is missing, ask the user to fill it in |
| Voice is the one the user configured (often their own cloned voice) | Narrate as the developer showing their work |

## Demo file shape

```python
NARRATION = [                       # (key, text) in playback order; keys unique
    ("intro",  "This PR adds bulk export to the clients table."),
    ("select", "Pick a few clients with the new checkboxes,"),
    ("export", "then hit Export. You get one CSV with all of them."),
]

DEMO = {
    "base_url": "http://localhost:3000",
    "auth": "myapp",                  # optional: saved profile from `showrunner login`
    "signed_in_selector": "nav [data-testid=avatar]",  # set it whenever auth is set
    "voice": "pr",                    # "pr" for PRs, "client" for client demos
    # "captions": False,              # on by default, made from NARRATION
    # "theme": "acme",               # only if the user has or wants one; see Themes
    # "allow_remote": True,           # only for non-localhost, with user approval
}

def setup(demo):                      # optional, off-camera: seed/reset data, navigate
    demo.page.goto("/clients")        # FIRST goto: must be a page that requires sign-in

def run(demo):
    page = demo.page                  # raw Playwright Page for anything else
    demo.title("Bulk export", "50 clients, one file")      # opening card
    with demo.voiceover("intro"):
        demo.highlight(page.get_by_role("table"))
    with demo.voiceover("select"):
        demo.zoom(page.get_by_role("table"))               # move in on what matters
        demo.click(page.get_by_role("checkbox").nth(0))
        demo.click(page.get_by_role("checkbox").nth(1))
    with demo.voiceover("export"):
        demo.zoom_out()
        demo.click(page.get_by_role("button", name="Export"))
        demo.highlight(page.get_by_text("Export ready"))
    demo.title("One click, one CSV")                       # closing card

def teardown(demo):                   # optional; runs even after a failure
    ...
```

Helpers: `voiceover(key, pad=0.25)` (starts the line, runs the block, waits for
the line + pad to end), `click(locator, glide_ms=600)` (cursor glides, pulses,
clicks), `type(locator, text, delay_ms=60)` (click, then human-speed typing),
`highlight(locator, ms=1500)` (ring where the element is at that moment; it doesn't follow
scrolling or movement), `callout(locator, text, seconds=None)` (below), `pause(seconds)`.
`page.goto("/path")` is relative to `base_url`.

Visual helpers:

- `zoom(locator, scale=None, ms=700)`: moves in on the element and stays there until
  `zoom_out(ms=700)`, another `zoom`, or a title. Without `scale` it fits the element, up to 2x;
  an element that already fills the page barely zooms, so target something smaller.
  `click`, `type` and `highlight` pan by themselves if their target is off camera. Scrolling
  doesn't move the camera, so zoom again after you scroll.
- `callout(locator, "One click")`: a short label with an arrow to the element. It doesn't wait: it shows until the
  `voiceover` block ends, so call it first and zoom or click while it shows. It follows zooms and finds its own side.
  Outside a block, or to end it sooner, give `seconds`. Like a ring it doesn't follow scrolling or movement, so scroll first. Don't
  point at something that fills the view once zoomed: there is no room for the label. At most 60 characters. See When to use a callout, a spotlight or steps.
- `spotlight(locator)`: dims everything but the element, for as long as a callout would show. A new one takes over from the last.
- `steps([a, b, c], steps=())`: a numbered marker on each of 2 to 6 elements, appearing one at a time over the rest of the line, for as
  long as a callout would show. All must fit on the screen together. For all that one locator matches, pass `locator.all()`. `steps=[0, None, 4]` times some, in seconds from the call.
- `title(heading, subtitle="", seconds=2.5, key=None)`: full-screen card. Pass `key` to speak
  that narration line over the card. Call it in `run`, between `voiceover` blocks, never in `setup`.
- `slide(component, seconds=2.5, key=None, steps=(), **settings)`: the general form of `title`, which is
  `slide("title", heading=..., subtitle=...)`. Like a title, call it between `voiceover` blocks. The others:
  - `slide("bullets", key="problem", heading="By hand", items=["One download per client", "Rename every file"])`:
    the items appear one at a time over the line. `heading` is optional.
  - `slide("number", key="result", value="$1,234.50", label="saved a month", count=True)`: one large
    number. `value` is text and is shown exactly as written. `count=True` counts up to it from 0 if it is one number, with or without
    text around it (`"-12%"`, `"50x"`); others, such as `"3 in 4"`, just appear. `label` is optional.
  - `slide("chart", key="result", type="bar", values={"Before": "$1,200", "After": "$300"}, heading="Monthly cost")`:
    `type="bar"` grows 2 to 8 bars one at a time; `type="line"` draws a line through 2 to 60 points, in order.
    Each value is shown exactly as written, so write it as text with its symbols and separators, and the same way in
    every value: not `"$1.2M"` beside `"$900K"`. Put a unit that is a word in the heading and give only the numbers:
    `heading="Hours per export"` with `"3"` and `"1"`, not `"3 hours"` and `"1 hour"`. Keep values short: round a
    computed one and write it as text, such as `"33.3"`. One series only. Each bar or point is a step. `heading` is optional.
  - `slide("diagram", key="flow", heading="Where a client goes", flow=["Browser -> API -> Queue -> Worker", "API -> Database"])`:
    a box per name and an arrow per `->`, left to right. Repeat a name, spelled the same, to branch or join. Each box is a
    step, in the order first named, so name them in the order the line does. At most 5 boxes in a row and 4 above each
    other; no circles, and no words on arrows.
  - `slide("compare", key="result", values=["12 min", "40 s"], labels=["Before", "After"], heading="Exporting 50 clients")`,
    or `images=["old.png", "new.png"]` instead of `values`, never one of each. The second side is a step. `labels` are
    those unless set, and `heading` is optional.
  - `slide("image", key="logo", file="logo.svg", caption="Acme")`: one picture, whole. `caption` is optional. A png, jpg or webp
    isn't enlarged, so use one about 1600 pixels wide. `panel=True` puts it on a contrasting panel: for a
    transparent logo that can't be seen on the theme's background.

  Image files (png, jpg, webp or svg) go beside the demo script and are named relative to it, such as
  `"images/old.png"`. They must exist before `record`, so don't make them in `setup`. An svg needs a
  `viewBox`, and any images in it embedded, not linked. `record` copies them: to change one, record again.

  A slide that builds up in steps spreads them over its line by itself. Set times only when one has to match a
  word: `steps=[None, None, 4]` puts the third 4 s after the slide starts and spreads the rest, and
  `steps=[1.5]` holds a number back until 1.5 s.
  Real lines differ in length from a dry run's, so a time near the end can stop the real run.
- Captions are added to every line automatically, along the bottom of the video.

## When to use a callout, a spotlight or steps

`highlight` says "look here", which is enough when the narration names the thing. Use a callout when the viewer needs words on
the thing itself: what an unlabelled icon or a number is, what is new or different about it, or which of several similar
things matters, above all for people who watch on mute. Not to repeat a button's own label or the caption.

Keep them few and short: two to five words, one at a time, and no more than two or three a minute. Two at once only to
compare two things. Don't put a ring and a callout on the same element.

Use a spotlight when a whole line is about one part of a busy page and a ring would get lost in it. Not when the viewer needs
the rest of the page to follow, nor on something a zoom already fills the view with. One or two in a video; it loses its
force. It already has an edge, so no ring on the same element. Put a callout with it only if it needs words as well.

Use steps when the order matters, or the line lists things on one screen ("name it, pick a client, save"). Mark them in the
order you say them, and call it as the line starts. Call it after a zoom, not before, if that leaves some off camera. If the
list isn't said evenly, set the times from the dry run. For one thing, use a callout or a ring. A marker sits just beside its
element and can cover what is there, so point at a whole row or field with its label rather than the bare input.

## When to use a slide

The demo is about the app, so stay on it for anything it can show: a click that works beats a
bullet saying that it works. Use a slide only for what the app can't show:

- the problem, before the fix: `bullets`, or a title if one line says it;
- the result as a number: `number`. Count up for an amount that grew or was saved, not for a year or a version;
- how a few numbers compare, when the difference is the point: `chart`. Use `bar` for separate things, such as before and
  after or one per team, and `line` for one thing over time. One number is a `number`, and a chart the app
  already has is better shown in the app. Say what is measured in `heading`. Two to five bars read best. A line with more
  than about six points names only some of them: its highest and lowest, then its last and first where
  there is room. Keep its names short, such as `Sep`: long words leave room for fewer. Both always
  include zero, so a small change looks small; don't try to make it look larger;
- what happens behind the page, when the change is there: `diagram`. Three to six boxes of one to three words;
- what changed, when the old version can't be shown in the app any more: `compare`, with two screenshots of the same
  part at the same size, cropped to what changed, or two values. Use a `chart` when the size of the difference is the point;
- a logo, or a picture from outside the app: `image`. Never a screenshot of something the demo can show live;
- a recap of a demo with several parts: `bullets`.

Besides the opening and closing cards, one or two slides are enough, and a short demo needs none.
Use two to four bullets of up to about six words, in the order the line says them. They are the
key words, not the narration again. Speak a line over each slide (`key=`) so it isn't silent.

**Never invent or estimate a number.** Use only one that the user gave you or that the app shows, written the
same way. That goes for every value in a chart: no example data, and no points filled in between the
ones you have. If you don't have them, leave the slide out, or ask.

**A diagram says that the software works like that.** Draw only boxes and arrows that the user told you about or that
you found in the code, and check each arrow's direction there. The same goes for a "before": its value or screenshot has to
be real, from the user or from running the old version, never a mock-up. If you aren't sure, ask.

## Themes

A theme restyles title cards, captions, callouts, step markers, spotlights, and the ring and click-pulse color. Leave `theme` out
unless the user asks for one: their default, if any, applies by itself. They can choose it, and create
and edit themes themselves, in `showrunner app` under Themes. To make one:

1. `showrunner theme new <name>` prints the path of a starter `theme.css`. Edit the variables
   first, including the per-component ones its comments list; add `.card` / `.caption` rules only if those aren't enough. To match an app, take colors
   and fonts from its source. Copy fonts and logos into the theme's folder and use relative URLs:
   an `@font-face` rule for each font file, and for a logo on title cards `--logo: url("logo.svg")`, with `--logo-size`
   (its height) and `--logo-position` (`above` the heading, `top left`, `top`, `top right`) rather than a `.card::before` rule.
2. `showrunner theme edit <name> --png` saves a picture of the theme and prints its path. **Read it** and check: text contrast on the
   card and caption, caption still two lines at most, ring visible on a light page, logo size.
   If the user wants to adjust it themselves, give them `showrunner theme edit <name>` (no `--png`) to run: it
   opens the app, where they click a part to change it, or add a font file or logo, saved to `theme.css`. It runs until stopped, so start it in the background if
   you run it, and re-read `theme.css` before editing it again.
3. Only if the user wants movement: give `.card`, `.card h1`, `.card p` or `.caption` a CSS animation with `@keyframes`.
   It plays from when the card or caption appears. Use `both` as the fill mode, finish within a second,
   and avoid `infinite` (every frame has to be drawn). GIFs, videos and timers don't work. The
   `--png` picture shows the finished state, so check the movement in a dry run.
4. Set `DEMO["theme"] = "<name>"` so later recordings use it. For a video that's already recorded, don't
   record again: `showrunner render <name> --theme <theme>` (add `--dry-run` for the dry run's video)
   rebuilds the mp4 in place with new title cards, captions, and ring and click colors, free and without the app running.
   If it warns that an older showrunner has the ring or click color in the footage, only a new `record` changes that.

## Small changes to a finished video

The user can make most of these changes themselves, with a live preview: `showrunner app`, then the video, then
**Edit**. Offer that when they want to try things out. It runs until stopped, so leave starting it to them. There they can also reword narration, listen to
a line before rendering, and see and agree to its cost themselves. It writes the
same edits file as below (but not callouts, spotlights, steps, a slide's step times or a chart's values, which only go in the file, and never images), so read the file again before you change it. It only edits demos in `~/.showrunner/demos/`: one
recorded by path has its edits beside its script, for `showrunner render <path>`.

To change what a line says, to reword a caption, a callout or a slide, to remove a callout, spotlight or set of steps, to change the theme, to retime a slide's steps or a set's markers, to change, add or remove a zoom, or to cut out a wait, don't record again. Put the change in
`~/.showrunner/demos/<name>.edits.json` and run `showrunner render <name>` (`--dry-run` for the dry
run's video): the app needn't be running, and all of it is free except new narration in a real video.

1. `showrunner timeline <name>` (same `--dry-run` rule) lists the lines, slides, zooms, callouts, spotlights and steps with the references to use, and the long `quiet` waits.
2. Write the file, with only the parts you need:

```json
{
  "captions": {"select": "Pick some clients,"},
  "slides": {"(start)/slide1": {"component": "title", "settings": {"heading": "Export in bulk"}}},
  "zooms": {"select/zoom1": {"offset": 0.5, "scale": 1.5}, "export/zoom1": {"remove": true}},
  "add_zooms": [{"line": "export", "offset": 1, "scale": 2, "x": 1700, "y": 120}],
  "callouts": {"export/callout1": {"text": "One click"}, "select/callout1": {"remove": true}},
  "spotlights": {"select/spotlight1": {"remove": true}},
  "steps": {"export/steps1": {"steps": [0, null, 2.5]}},
  "cuts": [{"from": 9, "to": 14.5}],
  "narration": {"intro": "You can now export every client at once."},
  "theme": "acme"
}
```

   `offset` is seconds from the start of `line`; `x`, `y` are the middle of the view on the 1920x1080
   page, and can't be given at `scale` 1. When you raise `scale` a lot, give `x` and `y` too: the
   recording doesn't know what the zoom was for, so the element can end up outside the view. An added zoom
   stays until the next zoom or slide, so add one with `"scale": 1` to go back out.
   A slide also takes `"steps": [null, null, 4]` to set when its steps happen, or `[]` to clear set times.
   `cuts` takes sections out of the video, in seconds as `timeline` prints them. Those are always the recording's own times, so
   one cut doesn't change the numbers for another. From 0 trims the start, and to the time of `(end)` trims the end. Leave about
   half a second of a wait on each side. A cut can remove a whole line, but one through part of a line is skipped, with a warning
   that gives times that work. Everything after a cut stays in step.
   `narration` changes what is said, and the caption with it (don't add a `captions` entry for the same line unless
   the two should differ). The video is fitted to the new length: a shorter line loses its pause where nothing
   moves, and a longer one runs into the quiet after it and then holds a still frame.
   `theme` is used instead of the demo's own, by later recordings too.
3. Render, and read any `skipped an edit` warning: that edit had nothing to act on. Then check the contact sheet.

**New narration spends credits, and only the user can agree to that.** `render` generates nothing at first: it stops with
exit code 2 and says how many characters it needs, including the two neighbouring lines, which are spoken again to keep the
tone. `timeline` shows the same number, or says that the recording is too old for new wording. Tell the user the number, ask, and only after they say yes run the same command
with `--generate N`, with N as printed. Never add `--generate` unasked, and never with a higher number. If no number is asked for, the
audio is cached and it is free. Change all the lines you mean to before asking, as neighbours are then paid for once. For a dry run's video, nothing is
generated and lengths are estimates. The user may have agreed in the app and generated some lines already; those are cached and aren't counted.

Record again instead, with the new words in NARRATION and without the edit, if `render` or `timeline` warns that
the picture `stands still` and may look frozen and the line can't be shorter, or if the steps on screen change too.
While you are still doing dry runs, always change NARRATION: `record` would speak both the old line and the new.

Captions only change what is shown. The file
also applies to every later `record`, so when you change the script, remove edits it makes
unnecessary and check the rest with `timeline`. Cuts are times and don't follow their line, and a real run's times differ from
a dry run's. So make cuts last, after the final `record`, and set them again with `timeline` after every new one.

## Plan the story first

A demo is not a page tour. Before writing any narration, decide:

1. **Hook:** the problem or the payoff, in one line. "Exporting 50 clients used to mean 50
   downloads", not "This is the clients page".
2. **Steps:** the shortest path that proves it, one idea per video. Say why each step matters;
   the viewer can already see the click.
3. **Payoff:** the result on screen, then a closing card with the takeaway.

Open with a title card. Zoom in on each important step and back out to change context: two to
four zooms a minute, not one per click. Use realistic (never real) sample data, not "Test 123".

Rules the runner enforces or the video depends on:

- **The video starts at the first `voiceover` block or `title` card.** Everything before it
  (`setup`, and any code in `run` before the first block) is trimmed. Put
  navigation and seeding in `setup()` or inside the first block.
- **Every NARRATION key must be spoken exactly once**, or the run fails.
- **Never `time.sleep`** (or any blocking non-Playwright call: `requests`,
  `subprocess`, DB calls) inside `run`. It starves Playwright and freezes the
  recording. Wait with `demo.pause(s)` / `page.wait_for_timeout(ms)`, or
  Playwright waits (`locator.wait_for()`, `expect`). Do blocking seeding in
  `setup` only if it's quick, and prefer doing it through the app's UI or API
  via Playwright.
- **Auth check runs after the first `page.goto`** (only when `auth` is set). That
  first navigation must land on a page that requires sign-in, or an expired
  session goes unnoticed. Set `signed_in_selector` to something only visible when
  signed in.
- **The cursor overlay is top-frame only.** Content inside iframes won't show
  the cursor reliably; check the contact sheet if the demo uses iframes.
- **Slow steps stay in the video** unless you cut them. Narrate over a wait of a few seconds.
  Leave a longer one (an AI response, a slow API) silent, with no line over it, and cut it
  from the finished recording: see Small changes to a finished video.

## Workflow

1. **Decide what to show.** Read the diff / PR description. The demo shows what
   changed and why it matters, not an app tour.
2. **Environment safety check (first demo of a repo; the user requires this).**
   It must pass before any `record`, dry runs included.
   Look for `~/.showrunner/env-checks/<repo>.md`. Reuse it if the config
   still matches it: same DB host/name in the DB URL or config, and the same set of env key
   names. If anything differs, or you're unsure, redo the check. To do it, research:
   - database config: local vs shared / staging / production;
   - external services the app calls: email, payments, auth providers, AI APIs, webhooks;
   - whether seed data looks real (real names, emails, customer records).

   Read config files and env **key names only, never values** (e.g.
   `grep -o '^[A-Z_]*=' .env.example`; never print `.env`). `mkdir -p ~/.showrunner/env-checks`,
   then write the findings to `~/.showrunner/env-checks/<repo>.md`. **If anything is real or shared,
   STOP and ask the user before continuing.**
3. **Confirm the dev server is running** (`curl -sI <base_url>` returns an HTTP
   status line). If you started a server yourself, stop it when you're done. If the flow needs sign-in, check
   that an auth profile exists (`~/.showrunner/auth/<profile>.json`). If not, ask the
   user to run `showrunner login <profile> <url>`
   (it opens a headed browser for them to sign in; you can't do it for them).
4. **Find stable locators** (skip this if you already know the markup from the
   source). Public pages: the Playwright MCP tools. Behind a login: `showrunner snapshot <profile> <url>`
   (`-` for no profile) prints the accessibility tree and saves a screenshot.
   Prefer `get_by_role` / `get_by_label` / `get_by_text` over CSS.
5. **Write `~/.showrunner/demos/<name>.py`**, budgeting narration first:
   speech runs **2.6 words/s (~156 words/min)**. Default up to ~90 s (~230 words
   total). A small change can get a 10-30 s demo; don't pad it out. Go longer only when the change needs it. Write for the ear: short sentences, spell out
   symbols and abbreviations the way they're spoken. Make it **repeatable**:
   prefer read-only flows; when creating records, use unique names (timestamp
   suffix) or reset them in `setup`, so the dry run and the real run see the same state.
6. **Dry run, check, fix, repeat** (free):
   `showrunner record <name> --dry-run`
   (prints the mp4 path), then `showrunner check ~/.showrunner/media/demos/<name>/<name>.dry.mp4`
   and **Read the contact sheet PNG** (its path is the last line `check` prints). Dry runs are silent with estimated
   timing (`audio: none` is expected). Look for: blank/loading frames, wrong page,
   cursor not where the narration says, things off-screen, zooms that crop what matters,
   captions covering what the line is about, a callout or marker covering something that matters, a marker that seems to belong to the thing next to it.
7. **Real audio, once** (spends credits; only after the dry run looks right).
   Check budget first if the demo is long or credits may be low (below). Then
   `showrunner record <name>` - it prints the
   mp4 path and `characters generated: N` (cached lines cost nothing).
8. **Check the final**: `showrunner check` on `<name>.mp4` must say `audio: yes` and
   `narration gaps >2.5s: none`. Read the contact sheet again: real line lengths
   differ from estimates, so pacing shifts.
9. **Report**: mp4 path, duration, size in MB (from `check`), characters
   generated, and that you have **not listened to the audio**. Mention `showrunner app`, which
   lets them browse, play and edit all their videos. It runs until stopped, so leave starting it to them.
   If you stopped after the dry run, report its path, duration, size, what the contact
   sheet showed, "no audio yet (dry run)", and the estimated cost of a real run:
   `sum(len(t) for _, t in NARRATION)` characters, with the voice preset (`pr` ~0.5
   credit/char, `client` ~1).

## Credits

Remaining characters (usage counter can lag; treat as an upper bound):

`showrunner credits`

- Cost of a run ~ characters generated x 0.5 (`pr`) or x 1 (`client`).
- Editing a line's text re-bills that line **and its two neighbours** (each line
  is generated with the previous/next text for consistent tone). Changing
  `voice` re-bills everything. Script/timing changes reuse cached audio for free.
- Never delete `~/.showrunner/media/voiceovers/` (the audio cache).

## Common mistakes

| Symptom | Cause / fix |
|---|---|
| Video opens mid-action or skips the page load | Expected: video starts at the first `voiceover`. Navigate in `setup()` or inside the first block |
| Frozen frames / video stalls while narration continues | `time.sleep` or a blocking call in `run`. Use `demo.pause` / `page.wait_for_timeout` |
| `narration never spoken` / `spoken twice` / `unknown narration key` / `duplicate narration key` | Each NARRATION key must be used in exactly one `voiceover` block; keys must match |
| `landed on a login page` / `looks signed out` / `no saved session` | Session expired: ask the user to run `showrunner login <profile> <url>` |
| Expired session not detected, video shows a login screen | First `goto` was a public page, or no `signed_in_selector`. Make the first navigation an auth-only page and set the selector |
| `is not localhost/127.0.0.1` / `navigation to ... blocked` | `base_url` isn't localhost, or the demo navigated the main frame to a non-local host. Use the local dev server; only `DEMO['allow_remote'] = True` lifts this |
| `is not reachable ...; is the dev server running?` | Dev server not running / wrong port |
| No mp4 after a run | It failed. Read `error.txt` in `~/.showrunner/media/demos/<name>/`, and `error.png` if the browser got that far (not when the server is down, the URL is refused or the demo file is bad) |
| Cursor vanishes over a dialog or popover | Native `<dialog>.showModal()` and popovers render above the cursor, so the cursor is hidden there |
| A new tab or popup (`target=_blank`, OAuth) is missing from the video | New tabs and popups are not recorded; keep the demo in one tab |
| Teardown actions missing from the video | Expected: `teardown()` runs off camera, the video ends when the last line finishes |
| Video much longer than intended | Narration over budget (2.6 words/s) or long pauses. Cut words first |
| `no kept recording` / `has only a dry-run recording` / `different version of showrunner` from `render` | Nothing usable to rebuild from: follow the message (add or drop `--dry-run`), or `record` again. `render` can't pick up edits to the demo script either |
| `no slide component ...` / `slide has no setting ...` / `slide needs ...` / `... must be text` | A `demo.slide` or `demo.title` call is wrong: the message names the valid choices |
| `skipped an edit in ...` | The narration line, slide, zoom, callout, spotlight or steps it names isn't in this recording, or the time is too late or under a slide, or a step is past its slide's end. Run `showrunner timeline <name>` and fix or remove the edit |
| `... is already being recorded or rendered` | The user may be rendering it in `showrunner app`, or another run is going. Wait and try again; don't stop what you didn't start |
| `... .edits.json: ...` and nothing was made | A mistake in the edits file: the message names the entry and what is allowed |
| `slide N of the video (...): its text doesn't fit on the slide` | Too many or too long bullets, or a long label, for this theme. Cut words first, or split the slide in two. The recording was kept: shorten the text in `<name>.edits.json` and run `showrunner render <name>` (add `--dry-run` for a dry run), and change the demo script to match. Splitting a slide needs a new `record` |
| `... slide: step N is set to ...` / `steps is a list of N ...` / `steps: number N ...` | The `steps` of that `demo.slide` are past its end, more than it has, or out of order. Fix or leave out the time; the rest are spread |
| `'chart' slide: ...` | The values can't be drawn honestly or readably: the message says which one and why. The recording was kept: correct `values` in `<name>.edits.json` (give all of them, as they replace the old ones), run `showrunner render <name>`, and change the demo script to match |
| `there is no image file ...` / `isn't an image showrunner can use` / `can't be shown` / `is animated` | The file named in a `demo.slide` call, relative to the demo script. Fix the name or save the image again, then `record` |
| `'diagram' slide: ...` / `'compare' slide: ...` | The message says what can't be drawn. For text, correct `flow`, `values` or `labels` in `<name>.edits.json` (give the whole list), `render`, and change the script to match. For images, fix the script and `record` |
| `callout ...: there is no room for it` | Its element nearly fills the view, or other callouts are in the way. The recording was kept: shorten the text, remove it or lower the zoom's `scale` in `<name>.edits.json` and run `showrunner render <name>`, and change the demo script to match. To point at something smaller, `record` again |
| `callout ... is outside a voiceover block` / `has ... characters` / `isn't visible` / `seconds must be more than 0` | That `demo.callout` call is wrong: the message says what to change |
| `steps: there is no room for marker N` | The things marked are too close together. Remove the set in `<name>.edits.json` and run `showrunner render <name>`, or mark fewer or zoom in first and `record` again |
| `steps needs a list of elements` / `steps can mark 2 to 6 elements` / `... is off the screen once the others are on it` / `spotlight: that fills the whole page` | That `demo.steps` or `demo.spotlight` call is wrong: the message says what to change |
| `steps on N elements: step N is set to ...` | A marker's time is past the end of its line, so it was spread with the rest. Fix it in the demo script or the edits file |
| `steps: marker N isn't in the video` | The camera was elsewhere all the time it would show. Zoom less, or mark things that are in the view |
| `callout ... isn't in the video` | The camera was zoomed in elsewhere all the time it showed. Move the callout or the zoom |
| `no theme ...` / `theme ... couldn't load` | Wrong theme name, or `theme.css` points at a font or image that isn't in its folder |
| Long silence in the final | A slow step without narration over it: cut it (`cuts` in `<name>.edits.json`), or extend the line covering it |
| `skipped an edit ...: it would chop through the narration of ...` | The cut covers part of a line. Use the times in the message: the first keeps the line, the second removes it |
| `the new wording ... needs N characters ...` and nothing was made | Ask the user whether to spend them, then run the same command with `--generate N` |
| `the picture stands still for N s ... may look frozen` | The new wording is much longer than what is on screen. Shorten it, or put it in NARRATION, remove the edit and record again |
| `didn't keep which voice it used` | The recording is from an older showrunner. Record again before changing its narration |
| `couldn't generate the narration of ...` | ElevenLabs refused or couldn't be reached; the message says why. The old video is still there, and lines already generated aren't paid for again |
| `the cuts in ... are times in an earlier recording` | You recorded again with cuts in the edits file. Run `showrunner timeline <name>`, set their times again and `render` |
| Credits burned during iteration | Ran without `--dry-run` before the dry run looked right |
| Duplicate records / different state between runs | Demo writes data without unique names or a `setup` reset |
