// Fills in a component's HTML: the file is the text of one html`...` template, with the settings
// as variables. Values are escaped unless they are html`...` themselves.
// A dict arrives as {pairs: [[key, value], ...]}, because a plain object moves keys like "2024" to
// the front. The proxy lists them in the order given, and is used like any object.
// Returns the HTML, and how many steps it asked the times of. `times` can be empty to learn that.
([source, settings, times]) => {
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
  const fill = new Function('html', 'step', ...Object.keys(settings),
                            'return html`' + source + '`');
  const { text } = fill(html, step, ...Object.values(settings).map(read));
  return [text, count];
}
