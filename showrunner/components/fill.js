// Fills in a component's HTML: the file is the text of one html`...` template, with the settings
// as variables. Values are escaped unless they are html`...` themselves.
// A dict arrives as {pairs: [[key, value], ...]}, because a plain object moves keys like "2024" to
// the front. The proxy lists them in the order given, and is used like any object.
// Returns the HTML, and how many steps it asked the times of. `times` can be empty to learn that.
// If the component calls refuse('why'), returns null and why instead.
([source, settings, times, end = Infinity]) => {
  class Markup {
    constructor(text) { this.text = text; }
  }
  const read = (value) => {
    if (Array.isArray(value)) return value.map(read);
    if (value === null || typeof value !== 'object') return value;
    const keys = value.pairs.map(([key]) => key);
    return new Proxy(Object.fromEntries(value.pairs.map(([key, x]) => [key, read(x)])),
                     { ownKeys: () => keys });
  };
  const write = (value) => {
    if (value instanceof Markup) return value.text;
    if (Array.isArray(value)) return value.map(write).join('');
    if (value === undefined || value === null || value === false) return '';
    return String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  };
  const html = ({ raw }, ...values) =>
    new Markup(raw.map((text, i) => text + (i < values.length ? write(values[i]) : '')).join(''));
  let count = 0;
  const step = (i) => {
    if (!Number.isInteger(i) || i < 0) throw new Error(`step(${i}): steps are numbered 0, 1, 2...`);
    count = Math.max(count, i + 1);
    return times[i] ?? 0;
  };
  // How many times its font size `text` is wide at most, for the CSS to keep it on one line.
  // Goes by Verdana Bold, which is wider than most fonts. The last width is for m, w, arrows and
  // other scripts.
  const ems = (text) => [...text].reduce((sum, c) => sum + (/[\s.,:'’]/.test(c) ? 0.4
    : /[a-ln-vx-z\d$€£¥/-]/.test(c) ? 0.72 : /[A-LN-VX-Z+=<>~#&]/.test(c) ? 0.88
    : c === '%' ? 1.3 : 1.15), 0.1);
  class Refusal extends Error {}
  const refuse = (why) => { throw new Refusal(why); };
  const fill = new Function('html', 'step', 'end', 'ems', 'refuse', ...Object.keys(settings),
                            'return html`' + source + '`');
  try {
    const { text } = fill(html, step, end, ems, refuse, ...Object.values(settings).map(read));
    return [text, count];
  } catch (e) {
    if (e instanceof Refusal) return [null, e.message];
    throw e;
  }
}
