/** Everything the theme editor knows: what is selected, what is saved, and what is still to save. */
import { useSyncExternalStore } from 'react';

import { outlivesPage, request as ask, RequestError } from '../server';
import type { PartId, SampleId } from './parts';
import { Preview } from './preview';
import { readUpload } from './upload';

type Values = Record<string, string>;

export interface Config {
  name: string;
  path: string;
  defaults: Values;
  captionChars: number;
  samples: Record<SampleId, string>;
  maxUpload: number;  // bytes
}

interface FileState {
  version: string;
  css: string;
  cssVersion: string;  // of theme.css alone
  undo: boolean;
  values: Values;
  fonts: string[];     // families with an @font-face rule
  missing: string[];
  stale?: boolean;     // the preview must load the CSS again
  conflict?: boolean;  // someone else changed theme.css, so ours was not saved
}

const CONFLICT = 'theme.css was changed somewhere else while you were editing it here. Save yours over that version, or press Undo to load it.';

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export class Session {
  readonly preview: Preview;
  selected: PartId = 'all';
  advanced = false;
  css = '';
  canUndo = false;
  missing: string[] = [];
  fonts: string[] = [];
  status = { text: 'Loading', bad: false };
  samples: Record<SampleId, string>;

  refused = '';                              // why the server won't take the unsaved change as it is

  private problem = { name: '', text: '' };  // why the last files added for this setting were not
  private file: FileState | null = null;     // the server's last answer
  private cssVersion = '';                   // the theme.css that our text started from
  private saved: Values = {};
  private pending: Values = {};              // edited here, not sent yet
  private pendingCss: string | null = null;
  private version: string | null = null;
  private saving = false;
  private failed = false;
  private generation = 0;                    // counts saves, to spot answers they overtook
  private timer = 0;
  private needsPage = false;                 // the save being sent would be cut off if the page closed
  private polling = false;
  private isOpen = false;
  private revision = 0;
  private listeners = new Set<() => void>();

  constructor(readonly config: Config) {
    this.samples = { ...config.samples };
    this.preview = new Preview((id) => this.select(id), (e) => this.undoKey(e));
  }

  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  snapshot = () => this.revision;
  private changed() { this.revision++; for (const listener of [...this.listeners, ...watchers]) listener(); }
  private say(text: string, bad = false) { this.status = { text, bad }; }

  get loaded() { return this.version !== null && this.preview.ready; }
  value(name: string) { return { ...this.saved, ...this.pending }[name]!; }
  isDefault(name: string) { return this.value(name) === this.config.defaults[name]; }

  fontProblem = (font: string) =>
    this.preview.isBroken(font) ? "This font's file can't be used, so recording will fail."
    : this.fonts.includes(font) || this.preview.hasFont(font) ? ''
    : "This font isn't installed here, so videos will use a fallback.";

  uploadProblem(name: string) { return this.problem.name === name ? this.problem.text : ''; }

  private request(what: string, body?: object) { return ask<FileState>(`/theme/${this.config.name}/${what}`, body); }

  // ---- Coming and going. A session outlives its screen, so that nothing unsaved is lost.

  open() {
    this.isOpen = true;
    addEventListener('keydown', this.undoKey);
  }

  close() {
    this.isOpen = false;  // polling goes on only until everything is saved
    removeEventListener('keydown', this.undoKey);
    void this.save();
  }

  /** The page is closing: save now. False if that can't be finished without it. */
  saveAndLeave(): boolean {
    if (this.stuck) return false;
    void this.save();
    return !this.unsaved && !(this.saving && this.needsPage);
  }

  frameLoaded = async () => {
    if (!this.preview.ready) return;
    const fonts = this.preview.wire(() => this.show());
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
    this.problem = { name: '', text: '' };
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

  get conflict() { return this.refused === CONFLICT; }

  /** Save our text over the version that was written somewhere else. */
  replaceFile = () => { this.cssVersion = this.file!.cssVersion; this.queue(0); this.changed(); };

  /** Add files to the theme's folder and use them for a setting. */
  async upload(name: string, files: File[]) {
    this.problem = { name: '', text: '' };
    try {
      const body = { name, files: await readUpload(files, name === '--logo', this.config.maxUpload) };
      await this.settle();
      if (this.stuck) throw new Error("Not added, because your last change isn't saved yet.");
      this.say('Saving');
      await this.send('upload', body);
    } catch (e) {
      this.problem = { name, text: (e as Error).message };
      this.changed();
    }
  }

  private async settle() { while (this.saving || (this.unsaved && !this.stuck)) { await this.save(); await sleep(20); } }

  undo = async () => {
    await this.settle();
    if (this.refused) this.discard();
    else if (this.canUndo) await this.send('undo', { version: this.version });
  };

  private discard() {
    clearTimeout(this.timer);
    this.pending = {};
    this.pendingCss = null;
    this.refused = '';
    this.accept(this.file!);
    this.say('Up to date');
    this.show();
  }

  undoKey = (e: KeyboardEvent) => {
    if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.key.toLowerCase() !== 'z') return;
    if ((e.target as Element).matches?.('textarea, input:not([type=color])')) return;  // typing has its own undo
    e.preventDefault();
    void this.undo();
  };

  // ---- Saving, and following the file

  get stuck() { return this.unsaved && (this.failed || this.refused !== ''); }
  private get unsaved() { return this.pendingCss !== null || Object.keys(this.pending).length > 0; }

  private queue(ms: number) {
    if (!this.refused) this.say('Saving');  // otherwise keep saying why until it is saved
    clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.save(), ms);
  }

  private accept(state: FileState) {
    this.file = state;
    this.version = state.version;
    this.saved = state.values;
    this.canUndo = state.undo;
    this.missing = state.missing;
    this.fonts = state.fonts;
    if (this.pendingCss !== null) return;
    this.css = state.css.replaceAll('\r\n', '\n');
    this.cssVersion = state.cssVersion;
  }

  private async send(url: string, body: object, restore = () => {}) {
    this.saving = true;
    this.needsPage = !outlivesPage(body);
    this.generation++;
    try {
      const state = await this.request(url, body);
      if (state.conflict) restore();
      else if ('css' in body) this.cssVersion = state.cssVersion;  // what is typed since starts from ours
      this.accept(state);
      this.refused = state.conflict ? CONFLICT : '';
      if (this.refused) this.say(this.refused, true);
      else if (!this.unsaved) this.say('Saved');
      if (state.stale) this.preview.reloadCss(state.version, () => this.show());
    } catch (e) {
      if (!(e instanceof RequestError)) throw e;
      restore();
      if (url === 'upload') {
        this.problem = { name: (body as { name: string }).name, text: e.message };
        this.say('Up to date');
        return;
      }
      if (e.retry || !this.unsaved) this.failed = true;
      else this.refused = e.message;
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
    const { version, cssVersion } = this;
    if (this.pendingCss !== null) {
      const css = this.pendingCss;
      this.pendingCss = null;
      await this.send('save', { css, version: cssVersion }, () => { this.pendingCss ??= css; });
    } else {
      const values = this.pending;
      this.pending = {};
      this.saved = { ...this.saved, ...values };  // keep showing them until the answer arrives
      await this.send('save', { values, version }, () => { this.pending = { ...values, ...this.pending }; });
    }
    if (this.unsaved && !this.stuck) this.queue(100);
  }

  private async poll() {
    if (this.polling) return;
    this.polling = true;
    for (; this.isOpen || this.unsaved || this.saving; await sleep(500)) {
      if (this.saving) continue;
      const { generation } = this;
      try {
        const state = await this.request('state');
        if (this.saving || generation !== this.generation) continue;  // a save has overtaken this answer
        const first = this.version === null, changed = state.version !== this.version;
        const recovered = this.failed, missing = this.missing.join();
        this.accept(state);
        this.failed = false;
        if (first) this.say('Up to date');
        else if (changed) {
          if (!this.unsaved) this.say('Updated from the file');
          this.preview.reloadCss(state.version, () => this.show());
        } else if (recovered && !this.unsaved) this.say('Up to date');
        if (recovered && this.unsaved) this.queue(100);
        if (first || changed || recovered || missing !== this.missing.join()) this.show();
      } catch (e) {
        if (!(e instanceof RequestError)) throw e;
        this.failed = true;
        this.say(e.message, true);
        this.changed();
      }
    }
    this.polling = false;
  }
}

const sessions = new Map<string, Session>();  // every theme opened since the page loaded
const watchers = new Set<() => void>();

export const findSession = (name: string) => sessions.get(name);

export function startSession(config: Config): Session {
  const session = new Session(config);
  sessions.set(config.name, session);
  return session;
}

const watch = (watcher: () => void) => { watchers.add(watcher); return () => { watchers.delete(watcher); }; };
const describeStuck = () => JSON.stringify([...sessions.values()].filter((s) => s.stuck).map((s) => [s.config.name, s.status.text]));

/** The themes with changes that couldn't be saved, and why: their editor may no longer be open. */
export const useStuck = (): [name: string, why: string][] => JSON.parse(useSyncExternalStore(watch, describeStuck));

addEventListener('beforeunload', (e) => {
  for (const session of sessions.values()) if (!session.saveAndLeave()) e.preventDefault();  // the browser asks the user
});
