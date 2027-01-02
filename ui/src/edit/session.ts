/** Everything the video editor knows: what is selected, what is saved, and what is still to save.
 *
 * The edits file is the source of truth, as theme.css is for the theme editor, and this follows it in the same way. */
import { useSyncExternalStore } from 'react';

import { outlivesPage, request, RequestError } from '../server';
import type { Kind } from '../videos/demos';
import { Player } from './player';
import type { Change, EditState, Place, Selected, Speech } from './state';

/** What the user is asked to agree to. It doesn't change while they read it, and is the most that the server then spends. */
export interface Asking {
  line: string | null;  // to listen to that line, or null to render
  rows: Speech['rows'];
  characters: number;
  later: number;  // what rendering will need on top of it
}

const CONFLICT = 'The edits were changed somewhere else while you were changing them here. Make your change to that version too, or press Undo to drop it.';

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const key = (at: Place) => JSON.stringify(at);

export class EditSession {
  readonly player: Player;
  state: EditState | null = null;
  missing = '';       // why there is nothing to edit
  selected: Selected = null;
  status = { text: 'Loading', bad: false };
  refused = '';       // why the server won't take the unsaved change as it is
  problem = '';       // why the last button did nothing
  asking: Asking | null = null;
  speaking = '';      // the line whose audio is being generated
  private readonly url: string;
  private pending: Change[] = [];  // typed here, not sent yet
  private sending: Change[] = [];
  private base = '';               // the version that what is pending was typed over
  private saving = false;
  private failed = false;
  private generation = 0;          // counts saves, to spot answers they overtook
  private timer = 0;
  private polling = false;
  private isOpen = false;
  private revision = 0;
  private listeners = new Set<() => void>();

  constructor(readonly name: string, readonly kind: Kind) {
    this.url = `/edit/${encodeURIComponent(name)}/${kind}`;
    this.player = new Player(this.url);
  }

  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  snapshot = () => this.revision;
  private changed() { this.revision++; for (const listener of [...this.listeners, ...watchers]) listener(); }
  private say(text: string, bad = false) { this.status = { text, bad }; }

  // ---- Coming and going. A session outlives its screen, so that nothing unsaved is lost.

  open() { this.isOpen = true; addEventListener('keydown', this.keys); void this.poll(); }

  close() { this.isOpen = false; removeEventListener('keydown', this.keys); void this.save(); }

  /** The page is closing: save now. False if that can't be finished without it. */
  saveAndLeave(): boolean {
    if (this.stuck) return false;
    if (!this.pending.length) return true;  // one that is being sent arrives
    if (this.saving || !outlivesPage(this.pending)) return false;
    void this.save();
    return true;
  }

  // ---- What the page does

  select(selected: Selected, at?: number) {
    this.selected = selected;
    this.problem = '';
    if (at !== undefined) { this.player.pause(); this.player.seek(at); }
    this.changed();
  }

  /** What is typed for a place in the file, or else what is there. `original`: what it is without any change. */
  value<T>(at: Place, saved: T, original: T): T {
    const typed = [...this.sending, ...this.pending].findLast(([place]) => key(place) === key(at));
    return !typed ? saved : typed[1] === null ? original : typed[1] as T;
  }

  /** Change what is being typed or dragged: saved once that pauses. */
  edit(...changes: Change[]) {
    if (!this.pending.length && !this.sending.length) this.base = this.state!.version;
    for (const change of changes) this.pending = [...this.pending.filter(([at]) => key(at) !== key(change[0])), change];
    if (!this.stuck) this.say('Saving');
    if (!this.conflict) this.queue(150);
    this.changed();
  }

  /** Make a change at once. Nothing of it is kept if it can't be made. */
  act = async (...changes: Change[]): Promise<boolean> => {
    await this.settle();
    if (this.stuck) { this.problem = 'Not changed, because your last change isn\'t saved yet.'; this.changed(); return false; }
    return this.send('change', { changes, version: this.state!.version });
  };

  undo = async () => {
    await this.settle();
    if (this.refused) this.discard();
    else if (this.state?.undo) await this.send('undo');
  };
  redo = async () => { await this.settle(); if (!this.stuck && this.state?.redo) await this.send('redo'); };
  reset = async () => { await this.settle(); this.discard(); this.selected = null; await this.send('reset'); };
  cancel = () => this.send('cancel');

  /** Like `listen`, this only ever asks if it takes new audio. `agree` is what spends. */
  render = async () => {
    await this.settle();
    if (this.stuck) return;
    const { rows, characters } = this.state!.speech;
    if (characters) this.ask({ line: null, rows, characters, later: 0 });
    else await this.send('render');
  };

  listen = async (line: string) => {
    await this.settle();
    const { lines, speech } = this.state!, found = lines.find((x) => x.key === line);
    if (this.stuck || !found) return;
    if (found.sound) this.player.hear(found.sound);
    else if (found.characters) {
      this.ask({ line, rows: speech.rows.filter((x) => x.key === line), characters: found.characters, later: speech.characters - found.characters });
    }
  };

  private ask(asking: Asking) {
    this.problem = this.state!.speech.problem;
    if (!this.problem) this.asking = asking;
    this.changed();
  }

  dontAgree = () => { this.asking = null; this.changed(); };

  agree = async () => {
    if (!this.asking) return;
    const { line, characters: allowed } = this.asking;
    this.asking = null;
    if (line === null) { await this.send('render', { allowed }); return; }
    this.speaking = line;
    this.problem = '';
    this.changed();
    const { generation } = this;
    try {  // not with `send`: it takes a while, and what is typed meanwhile has to be saved
      const state = await request<EditState>(`${this.url}/speak`, { line, allowed });
      if (!this.saving && generation === this.generation) this.accept(state);
      const { sound } = state.lines.find((x) => x.key === line) ?? {};
      if (sound && this.isOpen && this.selected?.id === line) this.player.hear(sound);
    } catch (e) {
      if (!(e instanceof RequestError)) throw e;
      this.problem = e.message;
    } finally {
      this.speaking = '';
      this.changed();
    }
  };

  get conflict() { return this.refused === CONFLICT; }

  /** Make our change to the version that was written somewhere else. */
  keepMine = () => { this.refused = ''; this.base = this.state!.version; this.say('Saving'); this.queue(0); this.changed(); };

  private discard() {
    clearTimeout(this.timer);
    this.pending = [];
    this.refused = '';
    this.say('Up to date');
    this.changed();
  }

  private keys = (e: KeyboardEvent) => {
    const target = e.target as Element, typing = target.matches?.('textarea, input');
    if (e.key === ' ' && (target === document.body)) { e.preventDefault(); this.player.toggle(); }
    if (!(e.metaKey || e.ctrlKey) || typing) return;  // typing has its own undo
    const name = e.key.toLowerCase(), redo = name === 'y' || name === 'z' && e.shiftKey;
    if (name !== 'z' && name !== 'y') return;
    e.preventDefault();
    void (redo ? this.redo() : this.undo());
  };

  // ---- Saving, and following the file

  get stuck() { return this.unsaved && (this.failed || this.refused !== ''); }
  private get unsaved() { return this.pending.length > 0 || this.sending.length > 0; }

  private async settle() { while (this.saving || (this.unsaved && !this.stuck)) { await this.save(); await sleep(20); } }

  private queue(ms: number) { clearTimeout(this.timer); this.timer = window.setTimeout(() => this.save(), ms); }

  private accept(state: EditState) {
    this.state = state;
    this.missing = '';
    this.player.setPlan(state.plan, state.recording);
  }

  /** Returns whether it was done. */
  private async send(what: string, body: object = {}): Promise<boolean> {
    while (this.saving) await sleep(20);
    this.saving = true;
    this.problem = '';
    this.generation++;
    try {
      const state = await request<EditState>(`${this.url}/${what}`, body);
      this.accept(state);
      if (state.conflict) this.problem = 'Not changed, because the edits were changed somewhere else. Look at them, and try again.';
      else this.say(what === 'change' ? 'Saved' : 'Up to date');
      return !state.conflict;
    } catch (e) {
      if (!(e instanceof RequestError)) throw e;
      this.problem = e.message;
      return false;
    } finally {
      this.saving = false;
      this.changed();
    }
  }

  private async save() {
    clearTimeout(this.timer);
    if (!this.pending.length || this.conflict) return;
    if (this.saving) return this.queue(50);
    this.saving = true;
    this.generation++;
    this.sending = this.pending;
    this.pending = [];
    const restore = () => {
      const typed = new Set(this.pending.map(([at]) => key(at)));
      this.pending = [...this.sending.filter(([at]) => !typed.has(key(at))), ...this.pending];
    };
    try {
      const state = await request<EditState>(`${this.url}/change`, { changes: this.sending, version: this.base });
      if (state.conflict) restore();
      else this.follow(state.version);
      this.accept(state);
      this.failed = false;
      this.refused = state.conflict ? CONFLICT : '';
      if (this.refused) this.say(this.refused, true);
      else if (!this.pending.length) this.say('Saved');
    } catch (e) {
      if (!(e instanceof RequestError)) throw e;
      restore();
      if (e.retry) this.failed = true;
      else this.refused = e.message;
      this.say(e.message, true);
    } finally {
      this.sending = [];
      this.saving = false;
      this.changed();
    }
    if (this.pending.length && !this.stuck) this.queue(50);
  }

  /** What was typed since goes over what was just saved, where a list's entry is known by its new contents. */
  private follow(version: string) {
    this.base = version;
    this.pending = this.pending.map(([at, value]) => {
      const sent = this.sending.find(([place]) => key(place) === key(at));
      return sent && typeof at.at(-1) === 'object' ? [[...at.slice(0, -1), sent[1] as object], value] : [at, value];
    });
  }

  private async poll() {
    if (this.polling) return;
    this.polling = true;
    for (let shown = ''; this.isOpen || this.unsaved || this.saving; await sleep(this.state?.render?.running ? 300 : 700)) {
      if (this.saving) continue;
      const { generation } = this;
      try {
        const state = await request<EditState>(`${this.url}/state`);
        if (this.saving || generation !== this.generation) continue;  // a save has overtaken this answer
        const text = JSON.stringify(state), { failed } = this;
        this.failed = false;
        if (text !== shown || this.missing || failed) {
          const before = this.state;
          shown = text;
          this.accept(state);
          if (!this.unsaved) this.say(before && before.version !== state.version ? 'Updated from the file' : before && !failed ? this.status.text : 'Up to date');
          this.changed();
        }
        if (failed && this.pending.length && !this.refused) this.queue(0);
      } catch (e) {
        if (!(e instanceof RequestError)) throw e;
        if (e.retry) { this.failed = true; this.say(e.message, true); } else this.missing = e.message;
        shown = '';
        this.changed();
      }
    }
    this.polling = false;
  }
}

const sessions = new Map<string, EditSession>();  // every video opened since the page loaded
const watchers = new Set<() => void>();

export function findSession(name: string, kind: Kind): EditSession {
  const id = `${kind}/${name}`;
  if (!sessions.has(id)) sessions.set(id, new EditSession(name, kind));
  return sessions.get(id)!;
}

const watch = (watcher: () => void) => { watchers.add(watcher); return () => { watchers.delete(watcher); }; };
const describeStuck = () => JSON.stringify([...sessions.values()].filter((s) => s.stuck).map((s) => [s.name, s.kind, s.status.text]));

/** The videos with changes that couldn't be saved, and why: their editor may no longer be open. */
export const useStuck = (): [name: string, kind: Kind, why: string][] => JSON.parse(useSyncExternalStore(watch, describeStuck));

addEventListener('beforeunload', (e) => {
  for (const session of sessions.values()) if (!session.saveAndLeave()) e.preventDefault();  // the browser asks the user
});
