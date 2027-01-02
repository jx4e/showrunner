// Fills in a component's HTML: the file is the text of one html`...` template, with the settings
// as variables. Values are escaped unless they are html`...` themselves.
([source, settings]) => {
  class Markup {
    constructor(text) { this.text = text; }
  }
  const write = (value) => {
    if (value instanceof Markup) return value.text;
    if (Array.isArray(value)) return value.map(write).join('');
    if (value === undefined || value === null || value === false) return '';
    return String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  };
  const html = ({ raw }, ...values) =>
    new Markup(raw.map((text, i) => text + (i < values.length ? write(values[i]) : '')).join(''));
  const fill = new Function('html', ...Object.keys(settings), 'return html`' + source + '`');
  return fill(html, ...Object.values(settings)).text;
}
