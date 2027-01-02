"""Slide components: one folder each, holding what the slide looks like and its settings.

- settings.toml: the settings a demo can pass. Each has a `type` (see component.TYPES), and a
  `default` unless it is required. The names seconds, key, steps, step, html,
  end, ems and refuse are taken.
- component.html: the markup, where ${ } holds a JavaScript expression that can use the settings
  by name. Values are escaped. For markup inside an expression, such as one element per item of
  a list, write html`...`. A dict is an object whose keys stay in the demo's order, so
  Object.entries(data) gives a chart's bars in the order they were written.
  Give the slide's outermost element id="o", and class="card" to get the theme's background
  and alignment.
  Mark an element data-fits if its text might be too much for the slide. Text in it that goes
  outside the padding of id="o", once everything has appeared, stops the video with an error.
  With data-fits="self" the text has to stay inside that element instead, and clear of its
  padding at the sides.
  A setting of type "an image file" or "a list of image files" arrives as an address for the src
  of an <img>: see images.py. Only use it there, as an <img> can't load anything else.
- component.css: loaded after themes/base.css and before the theme, so use the theme's
  variables, and themes can restyle it. The theme's logo is drawn by the title card only: another
  slide has to draw var(--logo) itself.

The expressions run once, before the slide is drawn, and only their result is kept. So movement
has to come from CSS, which video/animation.py can film. Anything random or read from the clock
would change with every render.

To build a slide up in steps, ask `step(i)` when step i happens, counting from 0. It gives seconds
from the slide's start, for an animation-delay:

    <div id="o" class="card">
      ${items.map((item, i) => html`<p style="animation-delay: ${step(i)}s">${item}</p>`)}
    </div>

    @keyframes appear { from { opacity: 0 } }
    .card p { animation: appear .4s both; }

`both` hides each one until its turn. The slide has as many steps as the highest i asked for, so
nothing else has to say how many there are. Things that share an i happen together, such as a
diagram's box and the arrow to it, and a chart's bars can each use their place in
Object.entries(data). It is a number, so step(i) + 0.2 works too. By default the steps are spread
over the narration, and a demo can set their times: see steps.py.

Three more things an expression can use:
- `end`: when the slide ends, in seconds from its start, so that movement can be done by then.
- `ems(text)`: how wide the text is at most, in font sizes, to choose a size that fits. The real
  width isn't known yet, as the theme's font isn't loaded.
- `refuse(why)`: stop the video with this message, for settings that have the right type but can't
  be shown.
"""
