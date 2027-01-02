"""Slide components: one folder each, holding what the slide looks like and its settings.

- settings.toml: the settings a demo can pass. Each has a `type` (see component.TYPES), and a
  `default` unless it is required. The names seconds, key and html are taken.
- component.html: the markup, where ${ } holds a JavaScript expression that can use the settings
  by name. Values are escaped. For markup inside an expression, such as one element per item of
  a list, write html`...`. A dict is an object whose keys stay in the demo's order, so
  Object.entries(data) gives a chart's bars in the order they were written.
  Give the slide's outermost element id="o", and class="card" to get the theme's background
  and alignment.
- component.css: loaded after themes/base.css and before the theme, so use the theme's
  variables, and themes can restyle it.

The expressions run once, before the slide is drawn, and only their result is kept. So movement
has to come from CSS, which video/animation.py can film: to reveal steps in order, give each its
own animation-delay. Anything random or read from the clock would change with every render.
"""
