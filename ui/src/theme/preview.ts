/** The preview iframe: a page with the same markup and CSS as a recording. */
import { PARTS, type PartId, type SampleId, type Setting } from './parts';

const PROPS = { font: 'fontFamily', size: 'fontSize', weight: 'fontWeight', color: 'color', align: 'textAlign',
  background: 'background', logo: 'content', place: 'position' } as const;
const PROBES = { font: ['a', 'b'], size: ['11px', '12px'], weight: ['300', '800'], color: ['red', 'blue'],
  align: ['left', 'right'], background: ['red', 'blue'], logo: ['none', 'url("data:,")'], place: ['above', 'top'] } as const;
const OUTLINE_GAP = { heading: 12, subtitle: 12, caption: 8, callout: 8, marker: 8, spotlight: 8, ring: 16, click: 12, card: -6 };
const CLICKABLE = ['heading', 'subtitle', 'caption', 'callout', 'marker', 'spotlight', 'ring', 'click', 'card'] as const;
const PICK = '#2f6fed';
export const SYSTEM_FONT = 'System';

export class Preview {
  selected: PartId = 'all';
  private frame: HTMLIFrameElement | null = null;
  private hovered: PartId | null = null;

  constructor(private onPick: (id: PartId) => void, private onKey: (e: KeyboardEvent) => void) {}

  attach = (frame: HTMLIFrameElement | null) => { this.frame = frame; };

  get ready() { return !!this.frame?.contentDocument?.getElementById('__showrunner_cursor'); }
  private get doc() { return this.frame!.contentDocument!; }
  private style(el: Element, pseudo?: string) { return this.frame!.contentWindow!.getComputedStyle(el, pseudo); }

  /** The current look of a setting, as computed CSS. Backgrounds are "image|color". */
  read(id: PartId, { kind, prop, name, ofLogo }: Setting): string {
    const part = PARTS[id], el = part.el && this.doc.querySelector(part.el);
    if (el) {
      const style = this.style(el, ofLogo && '::before');
      return kind === 'background' ? `${style.backgroundImage}|${style.backgroundColor}` : style[prop ?? PROPS[kind]];
    }
    const probe = this.doc.createElement('i');
    probe.style[PROPS[kind]] = `var(${name})`;
    this.doc.body.append(probe);
    const value = this.style(probe)[PROPS[kind]];
    probe.remove();
    return value;
  }

  /** True if the theme's own CSS rules win over the setting, so that changing it does nothing. */
  overridden(id: PartId, setting: Setting): boolean {
    if (!PARTS[id].el) return false;
    const root = this.doc.documentElement.style, old = root.getPropertyValue(setting.name);
    const [a, b] = PROBES[setting.kind].map((value) => {
      root.setProperty(setting.name, value);
      return this.read(id, setting);
    });
    root.setProperty(setting.name, old);
    return a === b;
  }

  get hasLogo() { return this.style(this.doc.documentElement).getPropertyValue('--logo') !== 'none'; }

  /** True if the theme brings this font in a file, and the browser can't use it. */
  isBroken(font: string) { return [...this.doc.fonts].some((f) => f.status === 'error' && f.family.replace(/["']/g, '') === font); }

  hasFont(font: string): boolean {
    if (font === SYSTEM_FONT || [...this.doc.fonts].some((f) => f.family.replace(/["']/g, '') === font)) return true;
    const ctx = document.createElement('canvas').getContext('2d')!;
    return ['monospace', 'serif'].some((base) => {
      const width = (family: string) => { ctx.font = `40px ${family}`; return ctx.measureText('mmmWWWiii@#1').width; };
      return width(`"${font}", ${base}`) !== width(base);
    });
  }

  apply(values: Record<string, string>, samples: Record<SampleId, string>) {
    if (!this.ready) return;
    const root = this.doc.documentElement.style;
    // a url() only works from the theme's own file, which has the same value
    for (const [name, value] of Object.entries(values)) root.setProperty(name, value.includes('url(') ? '' : value);
    for (const [id, text] of Object.entries(samples)) this.doc.getElementById(id)!.textContent = text;
    this.doc.getElementById('subtitle')!.style.display = samples.subtitle ? '' : 'none';  // videos leave it out when empty
    this.outline();
  }

  /** Load the theme's CSS again without a flash. */
  reloadCss(version: string, done: () => void) {
    if (!this.ready) return;
    const old = this.doc.getElementById('theme')!, link = this.doc.createElement('link');
    link.rel = 'stylesheet';
    link.href = `v/${version.replace(/\W/g, '')}/theme.css`;
    link.onload = link.onerror = () => { old.remove(); done(); };
    old.removeAttribute('id');
    link.id = 'theme';
    old.after(link);
  }

  /** Make the page clickable. Returns once its fonts have loaded. */
  async wire(onFonts: () => void) {
    const d = this.doc;
    d.fonts.addEventListener('loadingdone', onFonts);  // also when some failed
    d.documentElement.style.cursor = 'pointer';
    d.addEventListener('mousemove', (e) => this.hover(this.partAt(e.clientX, e.clientY)));
    d.documentElement.addEventListener('mouseleave', () => this.hover(null));
    d.addEventListener('click', (e) => { e.preventDefault(); this.onPick(this.partAt(e.clientX, e.clientY)); });
    d.addEventListener('keydown', this.onKey);
    for (const button of d.querySelectorAll('button')) {  // the panel's list of parts covers keyboards
      button.tabIndex = -1;
      button.style.cursor = 'inherit';
    }
    await d.fonts.ready;
  }

  private hover(id: PartId | null) { if (id !== this.hovered) { this.hovered = id; this.outline(); } }

  private rect(id: PartId): DOMRect | null {
    if (id === 'heading' || id === 'subtitle') {  // the words, not the full-width line they sit on
      const range = this.doc.createRange();
      range.selectNodeContents(this.doc.getElementById(id)!);
      return range.getBoundingClientRect();
    }
    const el = { all: '', card: '.card', caption: '#caption', callout: '.callout', marker: '.marker', spotlight: '.spotlight', ring: '#ring', click: '#pulse' }[id];
    return el ? this.doc.querySelector(el)!.getBoundingClientRect() : null;
  }

  private partAt(x: number, y: number): PartId {
    return CLICKABLE.find((id) => {
      const r = this.rect(id)!, gap = OUTLINE_GAP[id];
      return r.width && x >= r.left - gap && x <= r.right + gap && y >= r.top - gap && y <= r.bottom + gap;
    }) ?? 'all';
  }

  outline() {
    if (!this.ready) return;
    this.drawOutline('selected', this.selected, 'solid');
    this.drawOutline('hovered', this.hovered === this.selected ? null : this.hovered, 'dashed');
  }

  private drawOutline(key: string, id: PartId | null, line: string) {
    let box = this.doc.getElementById(`__outline_${key}`);
    if (!box) {
      box = this.doc.createElement('div');
      box.id = `__outline_${key}`;
      box.style.cssText = `position:fixed;box-sizing:border-box;pointer-events:none;z-index:2147483646;border:4px ${line} ${PICK};border-radius:6px`;
      this.doc.body.append(box);
    }
    const r = id && id !== 'all' ? this.rect(id) : null;
    box.style.display = r?.width ? '' : 'none';
    if (!r || !id || id === 'all') return;
    const gap = OUTLINE_GAP[id];
    Object.assign(box.style, { left: `${r.left - gap}px`, top: `${r.top - gap}px`,
      width: `${r.width + 2 * gap}px`, height: `${r.height + 2 * gap}px` });
  }
}
