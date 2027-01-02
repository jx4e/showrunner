# showrunner

Narrated product demos of a web app, recorded by Claude Code.

You ask Claude for a demo, for example "record a demo of this branch's changes for the PR". Claude explores your locally running app and writes a short demo script: narration lines plus the browser actions that go with each one. Showrunner then replays that script in headless Chromium with a visible cursor, voices the lines with ElevenLabs, and saves an mp4 with the narration in sync.

- **Free iteration.** Dry runs record the browser with silent, estimated timing and no ElevenLabs calls. Real audio is generated only once the dry run looks right, and it's cached, so re-recording after a UI change costs nothing.
- **Made to be watched.** Smooth zooms that stay sharp, title cards, and captions so it works on mute.
- **Self-checking.** `showrunner check` reports duration, size, whether audio is present and any narration gaps, and builds a contact sheet that Claude reads before reporting back.
- **Safe by default.** Recording targets localhost only. Before the first demo of a repo, the skill checks whether your local app touches a shared database or real services.

## Install

You need [uv](https://docs.astral.sh/uv/), `ffmpeg` (e.g. `brew install ffmpeg`) and [Claude Code](https://claude.com/claude-code).

```
uv tool install git+https://github.com/jx4e/showrunner
showrunner setup
showrunner selftest
```

`setup` does four things:
- creates `~/.showrunner/`;
- installs Chromium for Playwright;
- installs the `showrunner-demo` skill into `~/.claude/skills/`;
- reports anything that's missing.

`selftest` dry-runs a bundled example page to check that everything works.

For real (non-dry) audio, fill in `~/.showrunner/.env`. `setup` creates it with empty values:

```
ELEVENLABS_API_KEY=...
SHOWRUNNER_VOICE_ID=...   # any voice from your ElevenLabs voice library, e.g. your own clone
```

To upgrade, run `uv tool upgrade showrunner`, then `showrunner setup` again to refresh the skill.

## Use

In any repo with a dev server running, ask Claude Code for a demo. The skill:
1. checks the environment;
2. asks you to sign in once if the app needs it (`showrunner login <profile> <url>`);
3. writes the demo script;
4. dry-runs it and checks the result;
5. records with real audio only after the dry run looks right.

## Where files go

Everything you create lives in `~/.showrunner/`, never in your app's repo. Set `SHOWRUNNER_HOME` to use a different location.

| Path | What |
|---|---|
| `.env` | ElevenLabs key and voice ID |
| `auth/<profile>.json` | saved signed-in browser sessions (mode 0600) |
| `demos/<name>.py` | demo scripts |
| `demos/<name>.edits.json` | your [edits](#edits) to that demo's videos, if you made any |
| `themes/<name>/theme.css` | themes, with their fonts and images beside them |
| `settings.json` | the default theme, if you chose one in the app |
| `env-checks/<repo>.md` | the skill's environment safety notes for each app |
| `media/demos/<name>/` | videos (`<name>.mp4`, dry runs `<name>.dry.mp4`; `error.txt`/`error.png` on failure) |
| `media/demos/<name>/recording/` | the latest raw recording, its timings and the images on its slides (`recording.dry/` for dry runs), kept so `render` can rebuild the video without recording again. About 1 MB a minute for a simple app, 100 MB or more with constant movement. Safe to delete |
| `media/voiceovers/` | cached audio; delete it and every line is billed again |
| `media/thumbnails/` | pictures for `showrunner app`. Safe to delete |
| `media/themes/` | pictures from `theme edit --png` |
| `media/snapshots/` | screenshots from `snapshot` |

## Commands

- `setup [--link] [--skip-browser]`: first-time setup. You can re-run it safely.
- `selftest`: dry-runs the bundled example.
- `login <profile> <url>`: opens a browser window. Sign in, then press Enter, and the session is saved. Reference it from a demo with `DEMO["auth"] = "<profile>"`.
- `snapshot <profile|-> <url>`: prints the page's accessibility tree, for picking selectors, and saves a screenshot.
- `record <name-or-path> [--dry-run] [--generate N]`: a bare name means `~/.showrunner/demos/<name>.py`.
  - **Dry-run first.** A real run prints how many characters were newly generated.
  - `SHOWRUNNER_DRY_RUN=1` also forces a dry run, here and in `render` and `timeline`.
  - `--generate` is only needed for [new wording](#new-wording) in the edits file.
- `render <name-or-path> [--dry-run] [--theme NAME] [--generate N]`: rebuilds the mp4 from the last recording, replacing it. Doesn't need your app, its dev server or the demo script. It costs no credits, except for [new wording](#new-wording): then it stops and says how many characters that needs, and `--generate N` lets it generate up to that many.
  - `--dry-run` rebuilds the dry run's video.
  - `--theme` tries another look on the title cards, captions, callouts, markers, spotlights, highlight ring and click pulse. Without it, the theme in its [edits](#edits) is used, or else the one it was recorded with, including any changes you've made to that theme since.
  - In a recording made by an older showrunner, the ring and pulse are part of the footage. If the theme changes their color, `render` warns you that you need to record again to see it.
- `timeline <name-or-path> [--dry-run]`: lists the narration lines, slides, zooms, callouts, spotlights and steps in the last recording, with their times and what your edits call them, and the quiet waits you may want to cut. See [Edits](#edits).
- `app [--no-open] [--port N]`: opens a page in your browser with two sections. **Videos** is for browsing, playing and [editing](#in-the-app) them, and seeing why the last run of one failed. **Themes** is for creating and editing themes, and choosing the default. New recordings and themes show up by themselves. Runs until you press Ctrl-C, and only on this machine.
- `theme new <name>`: creates a theme for you to edit.
- `theme edit [name] [--no-open] [--port N]`: opens the app on that theme, until you press Ctrl-C. With `--png`, saves a picture of its preview instead and exits.
- `check <video>`: prints duration, size, audio and gap info, and the path of a contact sheet PNG.
- `credits`: shows how many ElevenLabs characters you have left.

## Demo files

A demo defines:
- `NARRATION`: a list of `(key, text)` pairs;
- `run(demo)`;
- `DEMO`: `base_url`, `voice` (`"pr"` or `"client"`), and optionally `auth`, `signed_in_selector`, `allow_remote`, `theme` and `captions` (on by default; `False` turns them off);
- optionally, `setup(demo)` and `teardown(demo)`.

Inside `run`, `demo.highlight(locator)` draws a ring around an element, and `demo.click(locator)` marks the click with a pulse. Both are drawn when the video is built, over everything in the page, and move with any zoom. A ring stays where the element was when you called it, and ends early if the page is left.

`demo.callout(locator, "One click")` points at an element with a short label and an arrow:

```python
with demo.voiceover("export"):
    demo.callout(page.get_by_role("button", name="Export"), "One click")
    demo.zoom(page.get_by_role("button", name="Export"))   # the callout stays with the button
```

- **How long.** It shows until the voiceover block ends, and the demo carries on meanwhile. `seconds=` sets a time instead, and is needed outside a block. It ends early if the page is left or a slide covers it.
- **Where.** The arrow stays on the element while the camera moves. The label keeps one size, as captions do, so it can be read at any zoom. It goes on whichever side of the element has room, inside the frame and clear of the captions. If it has to change side during a zoom, it fades out and in again. It is hidden while the camera doesn't show the element.
- **Scrolling.** It points at where the element was when you called it, as a ring does. If the page scrolls or the element moves, it doesn't follow, so scroll first, and use `seconds=` to end it before the next scroll. `click`, `highlight`, `zoom` and another `callout` scroll too, if their element is off screen.
- **Length.** At most 60 characters, which wrap to about three lines.
- **Several at once** keep clear of each other. If there is no room for one, or its element nearly fills the view, making the video stops with an error that says which. The recording is kept, so you can reword or remove the callout, or change the zoom, in an [edit](#edits).

`demo.spotlight(locator)` dims everything except an element, and `demo.steps([...])` numbers several, one at a time:

```python
with demo.voiceover("total"):
    demo.spotlight(page.locator("#total"))
with demo.voiceover("form"):      # "Give it a name, pick a client, and save."
    demo.steps([page.get_by_label("Name"), page.get_by_label("Client"),
                page.get_by_role("button", name="Save")])
```

Both last, end and ignore scrolling as a callout does, and take `seconds=` too. They work on light and dark apps.

- **Which one.** A highlight ring says "look here" for a moment. A spotlight says "only this matters now", for a busy page and a whole line about one part of it. A callout adds words that aren't on the page. Steps show an order, or which things a line lists.
- **A spotlight is part of the page**, as a ring is, so it fits its element exactly through zooms and cuts. It fades in and out. The cursor is dimmed too while it is outside the element, but captions, callouts, markers, rings and click pulses aren't. Only one shows at a time: a second takes over from the first, for good, unless you [remove it or cut it out](#edits). It can't be on something that fills the page.
- **Markers are laid on the video**, as callouts are, so they have one size at any zoom. Each goes beside its element, all on the same side where there is room, inside the frame and clear of the captions, callouts and each other. Only if there is no room beside it does one go on a corner of its element. One is hidden while the camera doesn't show its element.
- **When each marker appears.** They are spread over the rest of the line, as a [slide's steps](#demo-files) are. To time some yourself, pass `steps=`, in seconds from the call: `steps=[0, None, 4]`.
- **2 to 6 markers.** More than that is hard to keep in mind, leaves too little time for each, and hides the app. All the elements have to fit on the screen together. A second set replaces the first. For everything that one locator matches, pass `locator.all()`.

`demo.zoom(locator)` and `demo.zoom_out()` move the camera, and `demo.title("Heading", "Subtitle")` shows a full-screen card. The card is one kind of slide: `demo.slide("title", heading="Heading", subtitle="Subtitle")` does the same. Both take `seconds=` (2.5 unless set), or `key=` to speak a narration line over the slide.

Three more kinds say what the app can't show:

```python
demo.slide("bullets", key="problem", heading="Exporting by hand",   # heading is optional
           items=["One download per client", "Rename every file", "Repeat each month"])
demo.slide("number", key="result", value="$1,234.50", label="saved a month", count=True)
demo.slide("chart", key="cost", type="bar", heading="Monthly cost",  # or type="line"
           values={"Before": "$1,200", "After": "$300"})
```

- **`bullets`** shows the items one at a time. About six short ones fit.
- **`number`** shows `value` exactly as you write it. `count=True` makes it count up from 0 when it is one number, with any text before and after it, such as `"-12%"` or `"50x"`. Anything else, such as `"3 in 4"`, just appears. `label` is optional.
- **`chart`** compares 2 to 8 values as bars that grow one at a time, or draws a line through 2 to 60 of them in order. Each is shown exactly as you write it, so write them all the same way: `"$1.2M"` beside `"$900K"` is refused, as is anything else that could be drawn wrongly, and a value too long to read. Put a unit that is a word in the heading, such as "Hours per export", and give only the numbers. Zero is always on the scale, so a small change looks small. A line names all its points if they fit, usually up to six, or else its highest and lowest, and its last and first if they aren't too near those. It shows one series. Its color is the theme's `--accent`, or `--chart-color` if you set that, as `--diagram-color` does for a diagram.

And three show how things fit together, what changed, or a picture:

```python
demo.slide("diagram", key="flow", heading="Where a saved client goes",
           flow=["Browser -> API -> Queue -> Worker", "API -> Database"])
demo.slide("compare", key="result", heading="Exporting 50 clients", values=["12 min", "40 s"])
demo.slide("compare", key="page", images=["old.png", "new.png"], labels=["Old page", "New page"])
demo.slide("image", key="logo", file="logo.svg", caption="Acme, since 1999")
```

- **`diagram`** draws a box for each name and an arrow for each `->`, from left to right. Write the same name again to branch off it or to join it from somewhere else. The boxes appear one at a time, in the order they are first named, each with the arrows that join it to the ones already there. It has room for 5 boxes one after the other and 4 above each other, as with more the names would be too small to read. An arrow that passes a column of boxes takes a place in it, so that it never crosses one. Arrows can't go round in a circle or have words on them.
- **`compare`** puts two `values` or two `images` side by side, and shows the second as a step of its own. `labels` are "Before" and "After" unless you set them, and `heading` is optional. A value and an image together are refused, because they can't be compared. For values that should be drawn to scale, use a `chart`.
- **`image`** shows all of one png, jpg, webp or svg, with an optional `caption`. An svg is enlarged to fill the slide. A png, jpg or webp is never enlarged past its own size, which would blur it, so use one about 1600 pixels wide. If an image with a transparent background can't be seen on your theme's, as with a dark logo on a dark card, `panel=True` puts it on a panel in the color of the theme's headings. `--image-panel` changes that color.

**Image files** are named relative to the demo script, and have to be there before recording starts: one that is missing, damaged, animated, over 15 MB or of another kind stops `record` at once. If the script works out the name as it runs, it is checked when its slide starts. The images are copied into the kept recording, so `render` still works if you move or change the originals. To use another image, change the script and record again. An svg is also refused if it links to a picture in another file, so save it with its images embedded, or if it has neither a `viewBox` nor a width and height, because part of it could be cut off. Anything else that it refers to outside itself, such as a web font, is never loaded.

All of these stay clear of the captions. If the text doesn't fit on the slide in your theme, making the video stops with an error, in a dry run too. The recording is kept, so you can shorten the text in an [edit](#edits) and run `showrunner render` instead of recording again.

A slide that builds up in steps, such as one bullet at a time, spreads them evenly over the narration line, or over the slide's own length if nothing is spoken, and leaves the last a second to be read where it can. To time some of them yourself, pass `steps=`, in seconds from the slide's start: `steps=[None, None, 4]` sets the third, and the others are still spread around it. The title card has no steps. A `number` appears, and starts to count, at its first. Each bar or point of a `chart` is a step, and so is each box of a `diagram` and each side of a `compare`. An `image` has none. A time that is out of order or past the slide's end, or more times than there are steps, stops the recording as that slide starts.

See [`showrunner/skill/example_demo.py`](showrunner/skill/example_demo.py), and [`showrunner/skill/SKILL.md`](showrunner/skill/SKILL.md) for the full rules.

## Edits

You can change what is said, a slide's text or the timing of its steps, a caption's or callout's wording, a zoom or the theme, and cut out slow waits, without touching the demo script or recording again. Do it in the app, or in a file.

### In the app

Open `showrunner app`, choose a video and press **Edit**. Under the video is a timeline of its narration, slides, captions, zooms and cuts. Click one to change just that; with nothing selected you can choose the theme. Add zooms and cuts at the moment you are looking at: a cut added while a line is spoken takes out the whole line, and otherwise it ends by the next one. Changes save as you make them, to the file described below, and you can undo them while the app runs. **Back to the original recording** removes them all.

The preview plays the kept recording with your changes over it, drawn and timed by the code that builds the video. It isn't the finished video: it can pause for a moment at a cut, a caption can sit a pixel or two off, and strong colors can look slightly different. **Render** builds the mp4 in the background. If you cancel it or it fails, the earlier mp4 stays. It spends credits only on [new narration](#narration-in-the-app), and asks first.

A video can be edited if its recording was kept. Otherwise its page says why not; recording the demo again is the way to edit it. The app only edits demos whose script is in `~/.showrunner/demos/`. One you recorded from a path elsewhere keeps its edits beside that script, so change them [in the file](#in-the-file) and run `showrunner render <path>`. Callouts, spotlights, steps, the timing of a slide's steps and a chart's values can't be changed here yet: use the file for those. Images can't be changed in either.

The preview doesn't show callouts, spotlights or steps, and says so when there are any. **Render** does include them.

Dry and real runs share the edits. The page says which one you are editing, and warns you about cuts, as the two runs' times differ.

#### Narration in the app

Click a narration line and type what it should say. Typing, saving and previewing are free. Under the words is their new length, worked out from the number of words until the audio exists, and what the video does about it: takes out a pause, holds the picture still, or warns you that recording again would be better. The preview already plays that timing, and is silent where there is no audio yet. The timeline marks a pause that is taken out with stripes, and a held picture with a double line.

- **Generate and listen** generates only that line, so that you can hear it first. A line that is generated already has **Listen**, which is free.
- **Render** generates whatever else is needed. That includes the lines beside the new words, which are [spoken again](#new-wording).

Both first ask you to agree to the number of characters, and show how many you have left if your API key may read that. They never generate more than you agreed to. What is generated is kept in the cache, so listening first costs nothing extra if you keep the words. If you change them again, you pay for that line again, but not for the lines beside it, as only a render needs those.

If ElevenLabs refuses or can't be reached, the page says why. The video and all that was generated stay. A dry run's video never costs anything and has no sound. After you change `~/.showrunner/.env`, start the app again.

### In the file

Write the changes in `~/.showrunner/demos/<name>.edits.json`, beside the script (for one you record by path, that is beside it wherever it is), then run `showrunner render <name>` (with `--dry-run` for the dry run's video). Both `render` and `record` apply the file, to dry and real videos alike. The kept recording isn't changed, so deleting an edit undoes it.

`showrunner timeline <name>` prints what there is to edit. Lines are timed from the start of the video, and the slides, zooms, callouts, spotlights and steps under each from the start of their line:

```
   0.00  (start)
         +0.00  (start)/slide1: title {"heading": "A tiny counter", "subtitle": "Click and count"}, 2.50 s
   2.51  count: "Click the button to bump the counter.", 3.08 s
         +0.01  count/zoom1: scale 2, x 480, y 270, seconds 0.7
         +0.72  count/callout1: "Press it", 2.60 s
         +0.72  count/spotlight1: x 480, y 270, 2.60 s
   5.85  name: "Then type a name into the form.", 2.69 s
         +0.20  name/steps1: 3 markers, 2.74 s
   8.54  quiet until 15.10, 6.56 s
  15.10  done: "And it is saved.", 1.54 s
  16.89  (end)
```

An edits file can have any of these:

```json
{
  "captions": {"count": "Press it, and the number goes up."},
  "slides": {"(start)/slide1": {"component": "title", "settings": {"heading": "Counting clicks"}}},
  "zooms": {"count/zoom1": {"offset": 1.5, "scale": 1.5}},
  "add_zooms": [{"line": "name", "offset": 0.5, "scale": 2, "x": 300, "y": 200}],
  "callouts": {"count/callout1": {"text": "One click"}},
  "spotlights": {"count/spotlight1": {"remove": true}},
  "steps": {"name/steps1": {"steps": [0, 1, 1.5]}},
  "cuts": [{"from": 9, "to": 14.5}],
  "narration": {"name": "Type your name."},
  "theme": "acme"
}
```

- **References.** `count/zoom2` is the second zoom after the line `count` starts and before the next line does. `(start)` is the time before the first line. A slide with a line spoken over it belongs to that line.
- **`captions`** changes what is shown, not what is said. `""` shows none for that line.
- **`slides`** changes only the settings you give. It can't change an image, as the recording has its own copy: change the demo script and record again. `component` is the kind of slide, as `timeline` shows it. `steps` replaces the times set for the slide's [steps](#demo-files), for example `"steps": [null, null, 4]`, and `[]` clears them so that all are spread over the line. `settings` can then be left out.
- **`zooms`** takes any of these for each zoom, or only `"remove": true`:
  - `line` and `offset`: when it starts, in seconds after that line does. Without `line` it stays with its own line, and without `offset` it starts as the line does.
  - `seconds`: how long it takes to move.
  - `scale`, `x` and `y`: `scale` 1 is the whole page and 2 is twice as large. `x` and `y` are the middle of the view on the 1920x1080 page, and can't be given at `scale` 1. Without them, a view at an edge of the page stays against it and any other keeps its middle. A much larger `scale` can still leave out what the zoom was for, so give `x` and `y` with it.
- **`add_zooms`** takes the same, and needs `line` and `scale`. `seconds` is 0.7 unless set. The camera stays there until the next zoom or slide, so add one with `"scale": 1` to go back out.
- **`callouts`** takes either new `text` for a callout or `"remove": true`.
- **`spotlights`** can only be removed, with `"remove": true`. `timeline` shows the middle of what each is on, and how long it would last if no other took over from it.
- **`steps`** takes either new times for a set's markers, as for a slide's `steps`, or `"remove": true`.
- **`cuts`** takes sections out of the video, each `from` one time `to` another. See [Cuts](#cuts).
- **`narration`** changes what is said, and the caption with it unless `captions` has that line too. See [New wording](#new-wording).
- **`theme`** is the [theme](#themes) to use instead of the demo's own.

Every slide returns the camera to the whole page. If a zoom starts while another is still moving, it takes over from where that one got to.

Edits follow their narration line when you record again and its timing changes. If one no longer fits, because its line is gone or too short, a step is set past the end of its slide, or a slide covers the app at that moment, it is skipped with a warning and the video is still made. So is a video whose slide has fewer steps than `steps` gives times for: the extra times are ignored, with a warning. A mistake in the file, such as a misspelled field, stops the command before it does anything. An edit to `count/zoom1` applies to whatever is now the first zoom after `count`, so check `timeline` after changing the script. Cuts don't follow their line: see below.

Only one thing at a time can record or render a demo. A second, in the app or another terminal, stops with a message and changes nothing.

### Cuts

`timeline` lists every wait of 2 seconds or more when nobody speaks and no slide is shown, as `quiet until`. To shorten one, cut most of it and leave about half a second at each end, so that the lines around it don't run together. Something may still be moving on screen, so look before you cut.

Give the times as `timeline` prints them, in seconds. They are always the recording's own, so making one cut doesn't change the numbers for the next. Once there are cuts, `timeline` shows them, what they leave of everything else, and where each line is `in the video`.

- To trim the start, cut from 0. To trim the end, cut to the time of `(end)`.
- The narration, captions, slides and zooms after a cut move with the picture, and stay in step to within a frame (1/30 s) however many cuts there are.
- **Narration.** A cut can't go through part of a line. It is skipped, with a warning that names the line and the nearest times that work. A cut over a whole line removes it, with its caption.
- **Zooms.** After a cut, the view is what it would have been without it. So if a zoom starts inside the cut, the camera is already there, and if the cut goes through a zoom, the camera jumps along with the picture and then carries on.
- **Slides.** A slide that is partly cut is shown for less time, and the steps it spreads out by itself are spread over what is left. If its start or end is cut, the video goes straight to or from it instead of fading. A step that you timed moves with the rest, or is spread with the others if the cut took its moment and the slide's end. Less than 0.1 s of a slide isn't shown at all.

Cuts that overlap or are backwards are a mistake in the file, and stop the command. One that goes past the end of the recording, or would leave nothing, is skipped with a warning.

Because they are times, cuts don't move when you record again, and a dry run's times are not the real video's. So make them last. `record` still makes the cuts in the file, and reminds you to check them.

### New wording

Type them [in the app](#narration-in-the-app), or write them under `narration`, by the line's key. The audio is new, so a real video costs ElevenLabs credits, and **nothing is generated until you have seen how many**:

```
$ showrunner render counter
showrunner: the new wording needs 68 characters of your ElevenLabs credits ('name' 15; 'count' 37, 'done' 16 beside the new wording, spoken again to keep the tone the same). Nothing was generated or changed. `showrunner credits` shows how many you have left. To go ahead, run the same command with --generate 68
```

- Each line is generated with the words of the lines before and after it, so those two are spoken again too. Lines that are cut out aren't.
- `--generate 68` allows up to 68 characters. If it turns out to need more, it stops again. Audio that is already cached costs nothing and needs no `--generate`.
- `timeline` shows the same cost, the new wording with its length, and where each line is in the video. Until the audio exists, the length is worked out from the number of words and marked `about`.
- With `--dry-run`, nothing is ever generated and all new lengths are worked out like that.
- If generating fails, in `render` or `record`, the last video and the recording stay as they were, and lines that did get generated are kept in the cache.
- Deleting the edit brings back the recorded line for free.

The rest of the video makes room for the new length, and stays in step:

- **A shorter line** leaves a pause, which is taken out where nothing on screen moves. Clicks, typing, fades, zooms, rings and a slide's own movement all stay, so a pause with something moving in it stays too. So does the first second of a callout or spotlight, and a second for each marker of a set of steps. A blinking text cursor doesn't count.
- **A longer line** first runs on into the quiet time after it, up to a quarter of a second before the next line or slide. If that isn't enough, the picture is held still until the line is over, on the last moment before then when nothing moves. A slide that the line is spoken over simply stays for longer.
- **If the picture is held for more than 3 seconds**, you get a warning. That is about eight words with not even the cursor moving, and looks as if the video has stopped. The limit is half a second if something was moving all along, such as a spinner. Use fewer words, or put the new ones in the demo script and record again.

`record` applies the edit too, but speaks the script's own line as well, so that deleting the edit still works. If you are recording again anyway, it is cheaper to change `NARRATION` in the script and delete the edit. New wording needs a recording that says which voice it used: one made by an older showrunner has to be recorded again first.

## Themes

A theme is a CSS file that restyles title cards, captions, callouts, the markers of steps, spotlights, and the color of the highlight ring and click pulse.

You can do all of this in `showrunner app`, under **Themes**, or from the command line:

1. `showrunner theme new acme` creates `~/.showrunner/themes/acme/theme.css`, filled in with the default colors and font.
2. `showrunner theme edit acme` opens a live preview in your browser. Click a part of it (title card, heading, subtitle, caption, callout, step number, spotlight, highlight or click) to change just that part. Changes save as you make them. **Advanced** shows the CSS itself. If the file also changed in your text editor in the meantime, you choose which version to keep. Or ask Claude to match the theme to your site.

   **Add font files**, under each font, takes woff2, woff, ttf and otf files and uses them for that part; afterwards the font is in the list for the others too. Pick the regular, bold and italic files together and they work as one font. A weight you don't add is imitated. **Add a logo**, under **Title card**, takes an svg, png, jpg or webp. Files are copied into the theme's folder and stay there if you undo.

   Most themes only change the variables at the top of the file; any other CSS for `.card`, `.caption` and `.callout` works too. By hand, put fonts and images in the same folder and use relative URLs: an `@font-face` rule for a font, and for a logo `--logo: url("logo.svg")` with `--logo-size` (its height) and `--logo-position` (`above` the heading, `top left`, `top` or `top right`). Only title cards show the logo.
3. Use it with `"theme": "acme"` in a video's `DEMO`, or for every video by choosing **Make default** in the app. `SHOWRUNNER_THEME=acme` in `~/.showrunner/.env` does the same, and wins over the app's choice. `"theme": "default"` is the built-in look. To change the theme of a video you've already recorded, choose it on the video's **Edit** page, or run `showrunner render <name> --theme acme` to use it once.

A theme whose folder or `theme.css` is a link to somewhere else works in videos, but the app doesn't list or open it.

Title cards and captions can move. Add CSS animations to the theme and they play from the moment the card or caption appears, drawn frame by frame so they are smooth and come out the same every time:

```css
@keyframes rise { from { opacity: 0; transform: translateY(40px); } }
.card h1 { animation: rise .6s ease-out both; }
.card p { animation: rise .6s .2s ease-out both; }
```

Each second of movement adds about 2.5 seconds to making the video, and up to about 20 MB of temporary files. Once an animation ends its last frame costs nothing, but an `infinite` one is drawn for as long as the card or caption is shown. Every animated card or caption also adds about 45 MB to the memory used while the video is put together, so 60 animated captions need about 4 GB. Only CSS animations and the Web Animations API work; animated GIFs, videos and scripts on timers don't. Cards also fade in and out over 0.3 seconds as usual. `theme edit --png` shows animations finished.

The editor reads a font's family, weight and style from the file itself, except for woff2, where they come from its name: `Acme-BoldItalic.woff2` is the bold italic of Acme. If one is wrong, rename the file before adding it, or correct its `@font-face` rule under **Advanced**.

Callouts look like captions, with an arrow and border in `--accent`, unless you set `--callout-font`, `-size`, `-weight`, `-color`, `-background`, `-radius` or `--callout-arrow`. Their text has to be readable on the background, as the app behind can be light or dark. Markers look like callouts, unless you set `--marker-font`, `-size`, `-weight`, `-color`, `-background` or `-border`. A spotlight takes `--spotlight-dim`, which has to be see-through, `--spotlight-edge` (`--accent` unless set) and `--spotlight-radius`. The ring and pulse only take their colors from the theme (`--accent`, or `--ring-color` and `--click-color`). Captions are split by character count, so check the preview if you make their text larger.

## Developing

| Folder in `showrunner/` | What |
|---|---|
| `cli.py`, `paths.py` | the commands, and where files are kept |
| `web.py` | the local web server under the app |
| `app/` | `showrunner app`: its addresses, the videos with their thumbnails, the list of themes, and the video editor: `video_editor.py` changes the edits file, `preview.py` tells the page what to show when, `movement.py` finds out in the background what moves, for the timing of new narration, and `renders.py` builds videos in the background |
| `recording/` | runs a demo in the browser, captures it and generates the narration; also keeps the recording and applies edits to it, with `reword.py` for what new wording costs and `pacing.py` for making room for it |
| `video/` | builds the mp4: zooms, title cards, captions, callouts and steps (`placement.py` finds room for them), highlight rings, click pulses and spotlights, animations, audio; `clock.py` says where each moment of the recording is in the video once cuts are made and frames are held, and `stillness.py` when its picture is moving; also the `check` script |
| `components/` | the kinds of slide, a folder each |
| `themes/` | theme loading, and what the theme editor does to the files |
| `ui/` | the built page for the app; don't edit it, see below |
| `example/` | the sample site used by `selftest` and the tests |
| `skill/` | the Claude Code skill and its example demo |

`tests/` has the same layout. No test can reach ElevenLabs: `tests/fake_voice/` stands in for it, and says tones.

To add a kind of slide, add a folder to `components/`; nothing else changes. `settings.toml` lists its settings:

```toml
[items]
type = "a list"   # or "a list of texts", "text", "number", "true or false", "a dict",
                  # "an image file", "a list of image files"
                  # required, as it has no default
[heading]
type = "text"
default = ""
```

The app lets you change every `text` and `a list of texts` setting of a slide. Give one that isn't words to read, such as a chart's `type`, its `choices`, and it is left out.

`component.html` uses them in `${ }`, which holds any JavaScript expression. Values are escaped, dicts keep the order the demo wrote them in, and ``html`...` `` makes markup inside an expression:

```html
<div id="o" class="card">
  <h1>${heading}</h1>
  ${items.map((item, i) => html`<p style="animation-delay: ${step(i)}s">${item}</p>`)}
</div>
```

`step(i)` is when step `i` of the slide happens, counting from 0, in seconds from its start. The times are worked out from the narration whenever the video is built, by the rules in [`components/steps.py`](showrunner/components/steps.py). Give the animation the fill mode `both`, so that each step stays hidden until its turn. `end` is when the slide ends, and `refuse("why")` stops the video for settings that can't be shown. Add the attribute `data-fits` to an element whose text may be too long, and the video stops with an error if that text goes outside the slide's padding, or outside the element itself with `data-fits="self"`. An image setting is the address of a copy of the file, for the `src` of an `<img>`.

`component.css` loads before the theme's CSS, so use the theme's variables and let themes override it. Movement has to be CSS animations. A kept recording stores only a slide's settings, so after changing a component, `showrunner render` is enough to see it. More in [`components/__init__.py`](showrunner/components/__init__.py).

The app is one React page using [Astryx](https://astryx.atmeta.com), in `ui/` at the top of the repo, with a folder for each screen in `ui/src/`. The part of the address after the `#` says which one to show. You only need Node to change it:

```
cd ui
npm install
npm run watch    # rebuilds showrunner/ui/ as you edit; reload the page to see it
npm run build    # type-checks and builds; commit showrunner/ui/ too
```

```
git clone https://github.com/jx4e/showrunner && cd showrunner
uv sync
uv run playwright install chromium
uv run pytest
uv run showrunner setup --link   # skill symlinked to this checkout, so edits apply live
```
