import { Text } from '@astryxdesign/core/Text';
import { type KeyboardEvent, type PointerEvent, type ReactNode, useEffect, useLayoutEffect, useRef, useState } from 'react';

import type { Player } from './player';
import type { EditSession } from './session';
import { clock, usePlayer } from './Stage';
import { type EditState, type Selected, scaleLabel, type Span, zoomId } from './state';

type Lane = NonNullable<Selected>['lane'];

interface Item extends Span {
  lane: Lane;
  id: string;
  label: string;
  isChanged?: boolean;
  isGone?: boolean;  // cut out, removed or not shown
  at: number;  // the moment to look at when it is chosen
}

const PER_SECOND = 14;  // at least so many pixels, or short things couldn't be clicked
const PER_LABEL = 36;  // pixels for each time on the ruler, or they would run together

function lanes(state: EditState): [title: string, items: Item[]][] {
  const { length } = state.plan;
  const middle = ({ start, end }: Span) => (start + end) / 2;
  const camera = state.zooms.filter((z) => z.change !== 'removed').map((z) => z.start);
  const until = (start: number) => Math.min(length, ...[...camera, ...state.slides.map((s) => s.start)].filter((t) => t > start + 0.01));
  const uncut = state.quiet.filter((q) => !state.cuts.some((c) => c.from < q.end && c.to > q.start));
  return [
    ['Narration', state.lines.map((x) => ({ ...x, lane: 'line', id: x.key, label: x.text, isGone: x.isCut, isChanged: x.text !== x.recorded, at: x.start + 0.01 }))],
    ['Slides', state.slides.map((x) => ({ ...x, lane: 'slide', id: x.ref, isGone: x.isCut, isChanged: x.change !== '',
      label: String(x.fields.find((f) => typeof f.value === 'string' && f.value)?.value ?? x.component), at: Math.max(x.start, x.end - 0.4) }))],
    ['Captions', !state.captions ? [] : state.lines.map((x) => ({ ...x, lane: 'caption', id: x.key, label: x.caption || 'No caption', isGone: x.isCut || !x.caption,
      isChanged: x.caption !== x.text, at: x.start + 0.05 }))],
    ['Zooms', state.zooms.map((x, i) => ({ ...x, lane: 'zoom', id: zoomId(x, addedBefore(state, i)), label: x.scale > 1.001 ? scaleLabel(x.scale) : 'Out',
      end: x.scale > 1.001 ? until(x.start) : x.end, isGone: x.isCut || x.change === 'removed', isChanged: x.change !== '', at: x.end }))],
    ['Cuts', [
      ...state.cuts.map((x, i): Item => ({ lane: 'cut', id: String(i), start: x.from, end: x.to, label: 'Cut', isChanged: true, at: x.from })),
      ...uncut.map((x): Item => ({ ...x, lane: 'quiet', id: String(x.start), label: 'Quiet', at: middle(x) }))].sort((a, b) => a.start - b.start)],
  ] as [string, Item[]][];
}

/** How many of the zooms before this one were added, which is what an added one is called by. */
const addedBefore = (state: EditState, i: number) => state.zooms.slice(0, i).filter((z) => z.change === 'added').length;

const KINDS: Record<Lane, string> = { line: 'Line', slide: 'Slide', caption: 'Caption', zoom: 'Zoom', cut: 'Cut', quiet: 'Quiet wait' };

function Row({ title, items, session, length }: { title: string; items: Item[]; session: EditSession; length: number }) {
  const { selected } = session;
  const isOn = (x: Item) => x.lane === selected?.lane && x.id === selected.id;
  const entry = Math.max(0, items.findIndex(isOn));  // one Tab for the row, then the arrows
  const move = (e: KeyboardEvent<HTMLButtonElement>) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!by) return;
    e.preventDefault();
    const next = e.currentTarget.parentElement!.children[items.indexOf(items[Number(e.currentTarget.dataset.i)]!) + by];
    (next as HTMLElement | undefined)?.focus();
  };
  return <div className="lane" role="group" aria-label={title}>
    {items.map((x, i) => <button key={x.lane + x.id} type="button" data-i={i} tabIndex={i === entry ? 0 : -1} aria-pressed={isOn(x)}
      aria-label={`${KINDS[x.lane]} at ${clock(x.start)}: ${x.label}${x.isGone ? ', not in the video' : x.isChanged && x.lane !== 'cut' ? ', changed' : ''}`}
      className={`item ${x.lane}${x.isGone ? ' gone' : ''}${x.isChanged ? ' changed' : ''}`} title={x.label}
      style={{ left: `${x.start / length * 100}%`, width: `${(x.end - x.start) / length * 100}%` }}
      onKeyDown={move} onClick={() => session.select({ lane: x.lane, id: x.id }, x.at)}>{x.label}</button>)}
  </div>;
}

function Ruler({ player, length }: { player: Player; length: number }) {
  const { at } = usePlayer(player);
  const ruler = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(length * PER_SECOND);
  useLayoutEffect(() => {
    const observer = new ResizeObserver(() => setWidth(ruler.current!.clientWidth));
    observer.observe(ruler.current!);
    return () => observer.disconnect();
  }, []);
  const every = [1, 2].find((s) => s * width / length >= PER_LABEL) ?? 5;
  const ticks = Array.from({ length: Math.ceil(length / every) }, (_, i) => i * every);
  const follow = (e: PointerEvent<HTMLDivElement>) => {
    if (e.type === 'pointerdown') e.currentTarget.setPointerCapture(e.pointerId);
    else if (!e.buttons) return;
    const box = e.currentTarget.getBoundingClientRect();
    player.pause();
    player.seek((e.clientX - box.left) / box.width * length);
  };
  const step = (e: KeyboardEvent) => {
    const by = { ArrowLeft: e.shiftKey ? -1 : -0.1, ArrowRight: e.shiftKey ? 1 : 0.1, PageDown: -5, PageUp: 5, Home: -Infinity, End: Infinity }[e.key];
    if (!by) return;
    e.preventDefault();
    player.pause();
    player.step(by);
  };
  return <>
    <div className="ruler" ref={ruler} role="slider" tabIndex={0} aria-label="Moment" aria-valuemin={0} aria-valuemax={Math.round(length * 10) / 10}
      aria-valuenow={Math.round(at * 10) / 10} aria-valuetext={clock(at)} onPointerDown={follow} onPointerMove={follow} onKeyDown={step}>
      {ticks.map((t) => <span key={t} style={{ left: `${t / length * 100}%` }}>{clock(t).split('.')[0]}</span>)}
    </div>
    <div className="playhead" style={{ left: `${at / length * 100}%` }} />
  </>;
}

/** Keeps the playhead in sight while it plays. */
function useFollowing(player: Player, length: number) {
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => player.subscribe(() => {
    const el = scroll.current!, x = player.at / length * el.scrollWidth;
    if (player.playing && (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 20)) el.scrollLeft = x - 40;
  }), [player, length]);
  return scroll;
}

export function Timeline({ session, state }: { session: EditSession; state: EditState }) {
  const { length } = state.plan, rows = lanes(state);
  const scroll = useFollowing(session.player, length);
  const line = (content: ReactNode) => <div className="title"><Text size="sm" color="secondary">{content}</Text></div>;
  return <section className="timeline" aria-label="Timeline">
    <div className="titles">{line('')}{rows.map(([title]) => <div key={title}>{line(title)}</div>)}</div>
    <div className="scroll" ref={scroll}>
      <div className="track" style={{ minWidth: length * PER_SECOND }}>
        <Ruler player={session.player} length={length} />
        {rows.map(([title, items]) => <Row key={title} title={title} items={items} session={session} length={length} />)}
        {state.cuts.map((c, i) => <div key={i} className="cutout" style={{ left: `${c.from / length * 100}%`, width: `${(c.to - c.from) / length * 100}%` }} />)}
        {state.pauses.map((p) => <div key={p.start} className="cutout pause" style={{ left: `${p.start / length * 100}%`, width: `${(p.end - p.start) / length * 100}%` }} />)}
        {state.plan.holds.map((h) => <div key={h.at} className="hold" style={{ left: `${h.at / length * 100}%` }} />)}
      </div>
    </div>
  </section>;
}
