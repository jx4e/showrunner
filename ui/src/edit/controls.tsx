/** The simple controls for what is selected in the timeline, or for the whole video if nothing is. */
import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Heading } from '@astryxdesign/core/Heading';
import { NumberInput } from '@astryxdesign/core/NumberInput';
import { Selector } from '@astryxdesign/core/Selector';
import { Slider } from '@astryxdesign/core/Slider';
import { Text } from '@astryxdesign/core/Text';
import { TextArea } from '@astryxdesign/core/TextArea';
import { TextInput } from '@astryxdesign/core/TextInput';
import { type PointerEvent, type ReactNode, useEffect, useRef } from 'react';

import { link } from '../route';
import { usePolled } from '../server';
import { HEIGHT, WIDTH } from './player';
import type { EditSession } from './session';
import { clock, usePlayer } from './Stage';
import { type Change, type Cut, type EditState, type Field, type Line, type Place, scaleLabel, SECONDS, sentence, type SlidePart, type Span, zoomId, type ZoomPart } from './state';

interface Props { session: EditSession; state: EditState }

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const Hint = ({ children }: { children: ReactNode }) => <Text as="p" size="sm" color="secondary">{children}</Text>;

function Part({ session, title, children }: { session: EditSession; title: string; children: ReactNode }) {
  return <section className="part">
    <div className="row">
      <Heading level={2}>{title}</Heading>
      <Button size="sm" variant="ghost" label="Done" onClick={() => session.select(null)} />
    </div>
    {children}
  </section>;
}

const tenths = (seconds: number) => (Math.round(seconds * 10) / 10).toFixed(1);

/** How long the line takes now, and what the video does about that. */
function LineLength({ state, line }: { state: EditState; line: Line }) {
  const before = line.end - line.start, { length, removed, held } = line;
  const stays = before - length - removed;  // of the pause that it leaves
  const isSame = Math.abs(length - before) < 0.05;
  return <div className="field">
    <Text as="p" data-testid="length">{line.isEstimate ? 'About ' : ''}{tenths(length)} s{line.isEstimate && ', estimated from the words'}.{!isSame && ` It was ${tenths(before)} s.`}</Text>
    {line.isCut ? <Hint>This line is cut out of the video.</Hint>
      : state.working ? <Hint>Working out how the video makes room for it.</Hint>
        : line.warning ? <Banner status="warning" title="It would be better to record this again" description={sentence(line.warning)} />
          : !isSame && <Hint>
            {removed > 0.05 && `${tenths(removed)} s of the pause it leaves are taken out. `}
            {stays > 0.25 && `${tenths(stays)} s of the pause stay, as something moves then or needs time to be seen.`}
            {held > 0 && (line.heldOnSlide ? `The slide stays for ${tenths(held)} s longer.` : `The picture is held still for ${tenths(held)} s, until the line is over.`)}
            {length > before && !held && 'It runs on into the quiet time after it. The picture stays as it was.'}
          </Hint>}
  </div>;
}

function LinePart({ session, state, line }: Props & { line: Line }) {
  const at: Place = ['narration', line.key], text = session.value(at, line.text, line.recorded);
  const set = (next: string) => session.edit([at, next === line.recorded ? null : next]);
  const { player, speaking } = session, { hearing } = usePlayer(player);
  const isNew = text !== line.recorded, isHeard = line.sound !== '' && hearing === line.sound;
  const canListen = line.sound !== '' || (line.characters > 0 && !state.speech.problem);
  return <Part session={session} title="Narration line">
    <TextArea label="Words to say" description={state.captions ? 'The caption shows them too. Saving costs nothing.' : 'Saving costs nothing.'} rows={5} value={text} onChange={set} />
    <LineLength state={state} line={line} />
    {session.kind === 'dry' ? <Hint>A dry run has no sound and never spends credits.</Hint>
      : line.characters > 0 && <Hint>{line.sound ? `It will be spoken again when you render, to sound right beside the new words: ${line.characters} characters. Until then you hear the recording.`
        : `The new words aren't generated yet. They take ${line.characters} characters of your ElevenLabs credits. You are asked first.`}</Hint>}
    <div className="buttons">
      {canListen && <Button size="sm" label={speaking === line.key ? 'Generating' : isHeard ? 'Stop' : line.sound ? 'Listen' : 'Generate and listen'}
        isDisabled={speaking !== '' || (state.render?.running && !line.sound)} onClick={() => void session.listen(line.key)} />}
      {isNew && <Button size="sm" label="Use the recorded words" onClick={() => set(line.recorded)} />}
      {state.captions && <Button size="sm" label="Change its caption" onClick={() => session.select({ lane: 'caption', id: line.key })} />}
    </div>
    {state.captions && line.caption !== line.text && <Hint>Its caption is different: {line.caption || 'none is shown'}</Hint>}
  </Part>;
}

function CaptionPart({ session, line }: { session: EditSession; line: Line }) {
  const at: Place = ['captions', line.key], text = session.value(at, line.caption, line.text);
  const set = (next: string) => session.edit([at, next === line.text ? null : next]);
  return <Part session={session} title="Caption">
    <TextArea label="Words on screen" description="Leave it empty to show no caption for this line." rows={4} value={text} onChange={set} />
    {text !== line.text && <>
      <Hint>The voice still says: {line.text}</Hint>
      <div><Button size="sm" label="Use what is said" onClick={() => set(line.text)} /></div>
    </>}
  </Part>;
}

const NAMES: Record<string, string> = { title: 'Title card', bullets: 'Bullet slide', number: 'Number slide', chart: 'Chart slide',
  diagram: 'Diagram slide', compare: 'Before and after slide', image: 'Image slide' };
const named = (name: string) => `${name[0]!.toUpperCase()}${name.slice(1)}`;

function SlideField({ session, slide, field }: { session: EditSession; slide: SlidePart; field: Field }) {
  const at: Place = ['slides', slide.ref, 'settings', field.name];
  const value = session.value(at, field.value, field.recorded);
  const set = (next: string | string[]) => session.edit(
    ...(same(next, field.recorded) ? [[at, null]] : [[['slides', slide.ref, 'component'], slide.component], [at, next]]) as Change[]);
  return <div className="field">
    {typeof value === 'string' ? <TextInput label={named(field.name)} value={value} onChange={set} />
      : value.map((text, i) => <TextInput key={i} label={`${named(field.name.replace(/s$/, ''))} ${i + 1}`} value={text}
        onChange={(next) => set(value.map((x, j) => j === i ? next : x))} />)}
    {!same(value, field.recorded) && <div><Button size="sm" variant="ghost" label={`Reset ${field.name}`} onClick={() => set(field.recorded)} /></div>}
  </div>;
}

function SlideEditor({ session, slide }: { session: EditSession; slide: SlidePart }) {
  const problem = usePlayer(session.player).problems.get(slide.ref);
  return <Part session={session} title={NAMES[slide.component] ?? `${named(slide.component)} slide`}>
    {slide.fields.map((field) => <SlideField key={field.name} session={session} slide={slide} field={field} />)}
    {problem && <Text as="p" className="wrong">The video can't be made like this: {problem}.</Text>}
    {slide.component === 'chart' && <Hint>The chart's values and type can't be changed here.</Hint>}
    {slide.hasImages && <Hint>Images are copied into the recording, so they can't be changed here. Change them in the demo script and record again.</Hint>}
  </Part>;
}

/** The whole page at that moment, and the part of it that fills the video. */
function PlacePicker({ session, state, zoom, x, y, width, onPick }: Props & { zoom: ZoomPart; x: number; y: number; width: number; onPick: (x: number, y: number) => void }) {
  const video = useRef<HTMLVideoElement>(null), height = width * HEIGHT / WIDTH;
  useEffect(() => { video.current!.currentTime = state.plan.zero + Math.min(zoom.end, state.plan.length - 0.04); }, [zoom.end, state.recording]);
  const follow = (e: PointerEvent<HTMLDivElement>) => {
    if (e.type === 'pointerdown') e.currentTarget.setPointerCapture(e.pointerId);
    else if (!e.buttons) return;
    const box = e.currentTarget.getBoundingClientRect();
    onPick((e.clientX - box.left) / box.width * WIDTH, (e.clientY - box.top) / box.height * HEIGHT);
  };
  return <div className="picker" data-testid="picker" onPointerDown={follow} onPointerMove={follow}>
    <video ref={video} src={`/edit/${encodeURIComponent(session.name)}/${session.kind}/raw?v=${state.recording}`} muted preload="auto" />
    <div style={{ left: `${(x - width / 2) / WIDTH * 100}%`, top: `${(y - height / 2) / HEIGHT * 100}%`, width: `${width / WIDTH * 100}%`, height: `${height / HEIGHT * 100}%` }} />
  </div>;
}

function ZoomEditor({ session, state, zoom }: Props & { zoom: ZoomPart }) {
  const isAdded = zoom.entry !== null;
  const base: Place = isAdded ? ['add_zooms', zoom.entry] : ['zooms', zoom.ref];
  const remove = async () => { if (await session.act([base, isAdded ? null : { remove: true }]) && isAdded) session.select(null); };
  const reset = () => session.act([base, null]);
  if (zoom.change === 'removed') {
    return <Part session={session} title="Zoom">
      <Hint>This zoom is removed.</Hint>
      <div><Button size="sm" label="Bring it back" onClick={() => void reset()} /></div>
    </Part>;
  }
  return <Part session={session} title={zoom.scale > 1.001 ? 'Zoom in' : 'Zoom out'}>
    <ZoomView key={isAdded ? 'added' : zoom.ref} session={session} state={state} zoom={zoom} base={base} isAdded={isAdded} />
    {isAdded && zoom.scale > 1.001 && <Hint>It stays until the next zoom or slide. To go back out sooner, move to that moment, press Add a zoom, and set the amount to 1x.</Hint>}
    <div className="buttons">
      <Button size="sm" label="Remove this zoom" onClick={() => void remove()} />
      {zoom.change === 'edited' && <Button size="sm" variant="ghost" label="Reset" onClick={() => void reset()} />}
    </div>
  </Part>;
}

/** An added zoom's place in the file is the whole entry, so each change of it sends all of it. */
function ZoomView({ session, state, zoom, base, isAdded }: Props & { zoom: ZoomPart; base: Place; isAdded: boolean }) {
  const typed = session.value<Record<string, unknown>>(base, {}, {});
  const read = (name: 'scale' | 'x' | 'y') => isAdded ? (typed[name] as number | undefined) ?? zoom[name] : session.value<number>([...base, name], zoom[name], zoom[name]);
  const scale = read('scale'), width = WIDTH / scale, height = HEIGHT / scale;
  const clamp = (at: number, size: number, page: number) => Math.round(Math.min(Math.max(at, size / 2), page - size / 2));
  const x = clamp(read('x'), width, WIDTH), y = clamp(read('y'), height, HEIGHT);
  const set = (values: { scale?: number; x?: number | null; y?: number | null }) => {
    if (!isAdded) return session.edit(...Object.entries(values).map(([name, value]): Change => [[...base, name], value]));
    const entry = { ...zoom.entry, ...typed, ...values };
    session.edit([base, Object.fromEntries(Object.entries(entry).filter(([, value]) => value !== null))]);
  };
  const amount = (next: number) => set(next === 1 ? { scale: 1, x: null, y: null } : { scale: next });
  const percent = (at: number, size: number, page: number) => Math.round((at - size / 2) / (page - size) * 100);
  return <>
    <Slider label="Amount" value={Math.round(scale * 10) / 10} min={1} max={Math.max(4, scale)} step={0.1} valueDisplay="text" formatValue={scaleLabel} onChange={amount} />
    {scale > 2.001 && <Hint>Recordings are sharp up to 2x. Above that the picture gets softer.</Hint>}
    {scale > 1.001 ? <>
      <div className="field">
        <Text weight="medium">Place</Text>
        <PlacePicker session={session} state={state} zoom={zoom} x={x} y={y} width={width}
          onPick={(px, py) => set({ x: clamp(px, width, WIDTH), y: clamp(py, height, HEIGHT) })} />
        <Hint>Click the picture to choose what fills the video.</Hint>
      </div>
      <Slider label="Left to right" value={percent(x, width, WIDTH)} valueDisplay="text" formatValue={(v) => `${Math.round(v)}%`}
        onChange={(v: number) => set({ x: Math.round(width / 2 + v / 100 * (WIDTH - width)), y })} />
      <Slider label="Top to bottom" value={percent(y, height, HEIGHT)} valueDisplay="text" formatValue={(v) => `${Math.round(v)}%`}
        onChange={(v: number) => set({ x, y: Math.round(height / 2 + v / 100 * (HEIGHT - height)) })} />
    </> : <Hint>At 1x the whole page is shown.</Hint>}
  </>;
}

/** Everything else follows its narration line, but cuts are times, and the two kinds of run share them. */
function CutNote({ session, state }: Props) {
  const other = state.others[0];
  if (other) {
    return <Banner status="warning" title={`This also cuts the ${other.kind} run's video`}
      description={`It is cut at the same times, where something else may be happening. Check it there, and keep only the cuts that suit the video you will use.`} />;
  }
  return <Hint>{session.kind === 'dry' ? "Cuts are times in this dry run, and a real run's times differ. It is best to cut after recording with real audio."
    : 'Cuts are times in this recording. If you record again, check them.'}</Hint>;
}

function CutEditor({ session, state, cut }: Props & { cut: Cut }) {
  const { at } = usePlayer(session.player);
  const set = (values: Partial<Cut>) => void session.act([['cuts', cut], { ...cut, ...values }]);
  return <Part session={session} title="Cut">
    <Text as="p" size="sm">{SECONDS(cut.to - cut.from)} s are left out of the video.</Text>
    <div className="row ends">
      <NumberInput label="From" units="s" value={cut.from} min={0} max={SECONDS(state.plan.length)} step={0.1} onChange={(from) => set({ from })} />
      <NumberInput label="To" units="s" value={cut.to} min={0} max={SECONDS(state.plan.length)} step={0.1} onChange={(to) => set({ to })} />
    </div>
    <div className="buttons">
      <Button size="sm" label="Start at this moment" isDisabled={SECONDS(at) >= cut.to} onClick={() => set({ from: SECONDS(at) })} />
      <Button size="sm" label="End at this moment" isDisabled={SECONDS(at) <= cut.from} onClick={() => set({ to: SECONDS(at) })} />
    </div>
    <div><Button size="sm" label="Remove this cut" onClick={async () => { if (await session.act([['cuts', cut], null])) session.select(null); }} /></div>
    <CutNote session={session} state={state} />
  </Part>;
}

const MARGIN = 0.5;  // what to leave of a wait at each end, so that the lines around it don't run together

function QuietPart({ session, state, wait }: Props & { wait: Span }) {
  const cut = { from: SECONDS(wait.start + MARGIN), to: SECONDS(wait.end - MARGIN) };
  return <Part session={session} title="Quiet wait">
    <Text as="p">Nobody speaks for {SECONDS(wait.end - wait.start)} s, from {clock(wait.start)}.</Text>
    <Hint>Something may still be moving, so look before you cut. Half a second is left at each end.</Hint>
    <div><Button size="sm" label="Cut this wait" onClick={async () => {
      if (await session.act([['cuts', null], cut])) session.select({ lane: 'cut', id: String(state.cuts.length) });
    }} /></div>
    <CutNote session={session} state={state} />
  </Part>;
}

function WholeVideo({ session, state }: Props) {
  const { data } = usePolled<{ themes: { name: string }[] }>('/themes');
  const { chosen, recorded } = state.theme, used = chosen ?? recorded;
  const names = [...new Set([...(data?.themes.map((t) => t.name) ?? []), recorded, used])];
  return <section className="part">
    <Heading level={2}>Whole video</Heading>
    <Hint>Click anything in the timeline to change just that.</Hint>
    <Selector label="Theme" value={used} options={names.map((name) => ({ value: name, label: name === recorded ? `${name} (as recorded)` : name }))}
      onChange={(name) => void session.act([['theme'], name === recorded ? null : name])} />
    {used !== 'default' && <div><Button size="sm" variant="ghost" label="Edit this theme" href={link('themes', used)} /></div>}
  </section>;
}

export function Controls({ session, state }: Props) {
  const { selected } = session;
  if (selected) {
    const { lane, id } = selected, key = lane + id;
    const line = state.lines.find((x) => x.key === id);
    if (lane === 'line' && line) return <LinePart key={key} session={session} state={state} line={line} />;
    if (lane === 'caption' && line) return <CaptionPart key={key} session={session} line={line} />;
    const slide = lane === 'slide' && state.slides.find((x) => x.ref === id);
    if (slide) return <SlideEditor key={key} session={session} slide={slide} />;
    let added = 0;
    const zoom = lane === 'zoom' && state.zooms.find((x) => zoomId(x, x.change === 'added' ? added++ : 0) === id);
    if (zoom) return <ZoomEditor key={key} session={session} state={state} zoom={zoom} />;
    const cut = lane === 'cut' && state.cuts[Number(id)];
    if (cut) return <CutEditor key={key} session={session} state={state} cut={cut} />;
    const wait = lane === 'quiet' && state.quiet.find((x) => String(x.start) === id);
    if (wait) return <QuietPart key={key} session={session} state={state} wait={wait} />;
  }
  return <WholeVideo session={session} state={state} />;
}
