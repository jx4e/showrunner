/** Everything the theme editor knows: what is selected, what is saved, and what is still to save. */
import type { PartId, SampleId } from './parts';
import { Preview } from './preview';

type Values = Record<string, string>;

export interface Config {
  name: string;
  path: string;
  defaults: Values;
  captionChars: number;
  samples: Record<SampleId, string>;
}

interface FileState {
  version: string;
  css: string;
  undo: boolean;
  values: Values;
  missing: string[];
  stale?: boolean;     // the preview must load the CSS again
  conflict?: boolean;  // someone else changed the file, and theirs was kept
}

class RequestError extends Error {
  constructor(message: string, readonly retry: boolean) { super(message); }
}

async function request(url: string, body?: object): Promise<FileState> {
  let response: Response;
  try {
    response = await fetch(url, body && { method: 'POST', body: JSON.stringify(body) });
  } catch {
    throw new RequestError('The editor has stopped. Start it again to keep editing.', true);
  }
  const answer = await response.json();
  if (!response.ok) throw new RequestError(answer.error, response.status >= 500);
  return answer;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export class Session {
  readonly preview: Preview;
  selected: PartId = 'all';
  advanced = false;
  css = '';
  canUndo = false;
  missing: string[] = [];
  status = { text: 'Loading', bad: false };
  samples: Record<SampleId, string>;

  private saved: Values = {};
  private pending: Values = {};              // edited here, not sent yet
  private pendingCss: string | null = null;
  private version: string | null = null;
  private saving = false;
  private failed = false;
  private generation = 0;                    // counts saves, to spot answers they overtook
  private timer = 0;
  private revision = 0;
  private listeners = new Set<() => void>();

  constructor(readonly config: Config) {
    this.samples = { ...config.samples };
    this.preview = new Preview((id) => this.select(id), (e) => this.undoKey(e));
  }

  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  snapshot = () => this.revision;
  private changed() { this.revision++; for (const listener of this.listeners) listener(); }
  private say(text: string, bad = false) { this.status = { text, bad }; }

  get loaded() { return this.version !== null && this.preview.ready; }
  isDefault(name: string) { return { ...this.saved, ...this.pending }[name] === this.config.defaults[name]; }

  frameLoaded = async () => {
    if (!this.preview.ready) return;
    const fonts = this.preview.wire();
    void this.poll();
    await fonts;
    this.show();
  };

  private show() {
    this.preview.apply({ ...this.saved, ...this.pending }, this.samples);
    this.changed();
  }

  // ---- What the panel does

  select(id: PartId) {
    this.setAdvanced(false);
    this.selected = this.preview.selected = id;
    this.preview.outline();
    this.changed();
  }

  setAdvanced(on: boolean) {
    if (on === this.advanced) return;
    void this.save();
    this.advanced = on;
    this.changed();
  }

  setSample(id: SampleId, text: string) { this.samples = { ...this.samples, [id]: text }; this.show(); }

  edit(name: string, value: string) { this.pending[name] = value; this.queue(200); this.show(); }

  editCss(css: string) { this.css = this.pendingCss = css; this.queue(400); this.changed(); }

  undo = async () => {
    while (this.saving || (this.unsaved && !this.failed)) { await this.save(); await sleep(20); }
    if (this.canUndo) await this.send('/undo', { version: this.version });
  };

  undoKey = (e: KeyboardEvent) => {
    if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.key.toLowerCase() !== 'z') return;
    if ((e.target as Element).matches?.('textarea, input:not([type=color])')) return;  // typing has its own undo
    e.preventDefault();
    void this.undo();
  };

  // ---- Saving, and following the file

  private get unsaved() { return this.pendingCss !== null || Object.keys(this.pending).length > 0; }

  private queue(ms: number) {
    this.say('Saving');
    clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.save(), ms);
  }

  private accept(state: FileState) {
    this.version = state.version;
    this.saved = state.values;
    this.canUndo = state.undo;
    this.missing = state.missing;
    if (this.pendingCss === null) this.css = state.css.replaceAll('\r\n', '\n');
  }

  private async send(url: string, body: object, restore?: () => void) {
    this.saving = true;
    this.generation++;
    try {
      const state = await request(url, body);
      this.accept(state);
      if (!this.unsaved) {
        this.say(state.conflict ? 'The file was changed somewhere else, so that version was loaded' : 'Saved', state.conflict);
      }
      if (state.stale) this.preview.reloadCss(state.version, () => this.show());
    } catch (e) {
      if (!(e instanceof RequestError)) throw e;
      if (e.retry) restore?.();
      this.failed = true;
      this.say(e.message, true);
    } finally {
      this.saving = false;
      this.show();
    }
  }

  private async save() {
    clearTimeout(this.timer);
    if (!this.unsaved) return;
    if (this.saving || this.version === null) { this.timer = window.setTimeout(() => this.save(), 100); return; }
    const { version } = this;
    if (this.pendingCss !== null) {
      const css = this.pendingCss;
      this.pendingCss = null;
      await this.send('/save', { css, version }, () => { this.pendingCss ??= css; });
    } else {
      const values = this.pending;
      this.pending = {};
      this.saved = { ...this.saved, ...values };  // keep showing them until the answer arrives
      await this.send('/save', { values, version }, () => { this.pending = { ...values, ...this.pending }; });
    }
    if (this.unsaved && !this.failed) this.queue(100);
  }

  private async poll() {
    for (;; await sleep(500)) {
      if (this.saving) continue;
      const { generation } = this;
      try {
        const state = await request('/state');
        if (this.saving || generation !== this.generation) continue;  // a save has overtaken this answer
        const first = this.version === null, changed = state.version !== this.version;
        const recovered = this.failed, missing = this.missing.join();
        if (changed && !first) this.pendingCss = null;  // the file wins, as it does on the server
        this.accept(state);
        this.failed = false;
        if (first) this.say('Up to date');
        else if (changed) { this.say('Updated from the file'); this.preview.reloadCss(state.version, () => this.show()); }
        else if (recovered && !this.unsaved) this.say('Up to date');
        if (recovered && this.unsaved) this.queue(100);
        if (first || changed || recovered || missing !== this.missing.join()) this.show();
      } catch (e) {
        if (!(e instanceof RequestError)) throw e;
        this.failed = true;
        this.say(e.message, true);
        this.changed();
      }
    }
  }
}
