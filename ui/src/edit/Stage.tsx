import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Text } from '@astryxdesign/core/Text';
import { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';

import { HEIGHT, type Player, WIDTH } from './player';
import type { EditSession } from './session';
import { type EditState, newCut, nextKept, SECONDS } from './state';

/** Follows the player, which changes at every frame while it plays. */
export function usePlayer(player: Player) {
  useSyncExternalStore(player.subscribe, player.snapshot);
  return player;
}

export const clock = (seconds: number) => {
  const tenths = Math.round(seconds * 10);
  return `${Math.floor(tenths / 600)}:${String(Math.floor(tenths / 10) % 60).padStart(2, '0')}.${tenths % 10}`;
};

function Transport({ session, state }: { session: EditSession; state: EditState }) {
  const { at, now, hold, playing, toggle, failed } = usePlayer(session.player);
  const { plan, sections } = state, isCut = !hold && (nextKept(plan, at) ?? at) !== at || at >= plan.length;
  const addZoom = async () => {
    const section = sections.findLast(({ start }) => start <= at) ?? sections[0]!;
    const entry = { line: section.line, offset: Math.max(0, SECONDS(at - section.start)), scale: 2, x: WIDTH / 2, y: HEIGHT / 2 };
    const added = state.zooms.filter((z) => z.change === 'added').length;
    if (await session.act([['add_zooms', null], entry])) session.select({ lane: 'zoom', id: `added${added}` }, at + 0.7);
  };
  const addCut = async () => {
    if (await session.act([['cuts', null], newCut(state, at)])) session.select({ lane: 'cut', id: String(state.cuts.length) });
  };
  return <div className="transport">
    <Button size="sm" label={playing ? 'Pause' : 'Play'} isDisabled={failed} onClick={toggle} />
    <span className="time"><Text size="sm">{clock(now)} of {clock(plan.duration)}</Text></span>
    {isCut && at < plan.length && <Text size="sm" color="secondary">This moment is cut out</Text>}
    {hold && <Text size="sm" color="secondary">The picture is held here</Text>}
    <span className="gap" />
    <Button size="sm" variant="secondary" label="Add a zoom" isDisabled={!!state.problem} onClick={() => void addZoom()} />
    <Button size="sm" variant="secondary" label="Add a cut" isDisabled={!!state.problem || at >= plan.length - 0.04} onClick={() => void addCut()} />
  </div>;
}

export function Stage({ session, state }: { session: EditSession; state: EditState }) {
  const stage = useRef<HTMLDivElement>(null), picture = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0.1);
  const { failed } = usePlayer(session.player);
  useLayoutEffect(() => {
    const el = stage.current!;
    const observer = new ResizeObserver(() =>
      setScale(Math.max(0.1, Math.min(el.clientWidth / WIDTH, el.clientHeight / HEIGHT))));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  useLayoutEffect(() => {
    session.player.attach(picture.current);
    return () => session.player.attach(null);
  }, [session]);
  return <section className="watch" aria-label="Preview">
    <div className="viewer" ref={stage}>
      <div style={{ width: WIDTH * scale, height: HEIGHT * scale }}>
        <div ref={picture} data-testid="picture" style={{ transform: `scale(${scale})` }} onClick={session.player.toggle} />
      </div>
    </div>
    {failed && <Banner status="error" title="The recording can't be played in this browser" description="You can still edit and render. Chrome can play it." />}
    <Transport session={session} state={state} />
    <Text as="p" size="sm" color="secondary">This is a live preview, not the finished video: it can pause for a moment at a cut, a caption can sit
      a pixel or two off, strong colors can look slightly different, and so can text outside Chrome.{session.kind === 'dry' && ' A dry run has no sound.'} Render to get the video itself.</Text>
  </section>;
}
