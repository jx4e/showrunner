/** A video's contents and edits, as app/video_editor.py describes them, and its plan, as app/preview.py does. */
import type { Kind } from '../videos/demos';

export interface Span { start: number; end: number }  // seconds from the recording's first moment in the video

export interface Line extends Span { key: string; text: string; caption: string; isCut: boolean }

export interface Field { name: string; value: string | string[]; recorded: string | string[] }

export interface SlidePart extends Span { ref: string; line: string; change: string; isCut: boolean; component: string; fields: Field[]; hasImages: boolean }

export interface ZoomPart extends Span {
  ref: string;  // '' if it was added here
  line: string;
  change: '' | 'edited' | 'added' | 'removed';
  isCut: boolean;
  x: number;  // the middle of the view, on the 1920x1080 page
  y: number;
  scale: number;
  entry: object | null;  // what the file has for it, if it was added
}

export interface Cut { from: number; to: number }

export interface Overlay extends Span {
  id: string;
  frame: string;    // the page that draws it
  onPage: boolean;  // it moves with the page, and its times are the recording's; otherwise they are the video's
  fadeIn: number;
  fadeOut: number;
  draw: { html?: string; tooLong?: string };
}

export interface Plan {
  zero: number;  // where the recording starts in the raw video
  length: number;
  keep: { from: number; to: number; at: number }[];  // what the cuts leave, and where it is in the video
  camera: [at: number, x: number, y: number, width: number][];
  overlays: Overlay[];
  sounds: ({ line: number } & Span)[];
}

export interface Render {
  running: boolean;
  what: string;
  part: number;  // 0 to 1
  cancelled: boolean;
  error: string;
  warnings: string[];
  version: string;  // of the edits it has
}

/** Where in the edits file: the name at each level, a list's entry itself, or null for a new one. */
export type Place = (string | object | null)[];
export type Change = [at: Place, value: unknown];  // null removes it

export interface EditState {
  version: string;
  path: string;
  problem: string;    // why the file can't be used
  recording: string;  // changes when it is recorded again
  undo: boolean;
  redo: boolean;
  edited: boolean;
  captions: boolean;
  theme: { chosen: string | null; recorded: string; problem: string };
  lines: Line[];
  slides: SlidePart[];
  zooms: ZoomPart[];
  unseen: { callouts: number; spotlights: number; steps: number; narration: string[] };  // what the preview leaves out: how many, and which lines
  cuts: Cut[];
  quiet: Span[];
  sections: ({ line: string } & Span)[];
  skipped: { what: string; at: Place }[];
  others: { kind: Kind; skipped: string[] }[];
  plan: Plan;
  render: Render | null;
  conflict?: boolean;  // the file changed elsewhere, so ours was not saved
}

/** Where a moment of the recording is in the video. One that is cut out is where the two sides meet. */
export function inVideo(plan: Plan, at: number): number {
  let end = 0;
  for (const { from, to, at: start } of plan.keep) {
    if (at < from) return start;
    if (at < to) return start + at - from;
    end = start + to - from;
  }
  return end;
}

/** What is left to play from a moment on: the moment itself, or where the cut that it is in ends. */
export const nextKept = (plan: Plan, at: number): number | null => {
  const section = plan.keep.find(({ to }) => at < to);
  return section ? Math.max(at, section.from) : null;
};

const FRAME = 1 / 30;

/** A cut to start from at a moment. None may go through part of a line, so in a line it is all of it, and otherwise
 * it is a second, or up to what comes first. */
export function newCut({ lines, cuts, plan }: EditState, at: number): Cut {
  const line = lines.find(({ start, end }) => at > start - FRAME && at < end - FRAME / 2);
  if (line) return { from: SECONDS(line.start), to: SECONDS(line.end) };
  const next = [...lines.map(({ start }) => start), ...cuts.map(({ from }) => from)].filter((start) => start > at);
  return { from: SECONDS(at), to: SECONDS(Math.min(at + 1, plan.length, ...next)) };
}

/** What is selected, as the kind of thing and which one. */
export type Selected = { lane: 'line' | 'slide' | 'caption' | 'zoom' | 'cut' | 'quiet'; id: string } | null;

export const zoomId = (zoom: ZoomPart, i: number) => zoom.ref || `added${i}`;
export const scaleLabel = (scale: number) => `${Math.round(scale * 10) / 10}x`;
export const sentence = (text: string) => text && `${text[0]!.toUpperCase()}${text.slice(1).replace(/\.$/, '')}.`;
export const SECONDS = (n: number) => Math.round(n * 100) / 100;
