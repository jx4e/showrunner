import { AlertDialog } from '@astryxdesign/core/AlertDialog';
import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { Heading } from '@astryxdesign/core/Heading';
import { Link } from '@astryxdesign/core/Link';
import { ProgressBar } from '@astryxdesign/core/ProgressBar';
import { Text } from '@astryxdesign/core/Text';
import { useEffect, useState, useSyncExternalStore } from 'react';

import { editLink, link } from '../route';
import type { Kind } from '../videos/demos';
import { Agreement } from './Agreement';
import { Controls } from './controls';
import './edit.css';
import { type EditSession, findSession } from './session';
import { Stage } from './Stage';
import { type EditState, sentence } from './state';
import { Timeline } from './Timeline';

const RUN: Record<Kind, string> = { real: 'Real run', dry: 'Dry run' };

function RenderStatus({ session, state }: { session: EditSession; state: EditState }) {
  const { render, version } = state;
  if (!render) return null;
  if (render.running) {
    return <div className="rendering">
      <ProgressBar label={render.cancelled ? 'Stopping' : render.what} value={render.part} max={1} isIndeterminate={render.cancelled} />
      <Button size="sm" label="Cancel" isDisabled={render.cancelled} onClick={() => void session.cancel()} />
    </div>;
  }
  if (render.error) return <Banner status="error" title="The video wasn't made" description={<>{render.error} Any earlier video is still there.</>} />;
  if (render.cancelled) return <Banner status="info" title="Stopped" description="Any earlier video is still there." />;
  return <Banner status="success" title="The video is ready"
    description={<>
      {render.version !== version && <>You have changed things since. Render again to include them.</>}
      {render.warnings.map((text) => <div key={text}>{sentence(text)}</div>)}
    </>}
    endContent={<Button size="sm" label="Watch it" href={link('videos', session.name)} />} />;
}

const count = (n: number, one: string, several: string) => (n === 0 ? '' : n === 1 ? `a ${one}` : `${n} ${several}`);

function unseenTitle(unseen: string[]) {
  const all = new Intl.ListFormat('en').format(unseen);
  const verb = unseen.length === 1 && all.startsWith('a ') ? "isn't" : "aren't";
  return `${sentence(all).replace(/\.$/, '')} ${verb} in the preview`;
}

/** What doesn't fit, and how a dry run and a real one differ. */
function Notes({ session, state }: { session: EditSession; state: EditState }) {
  const { callouts, spotlights, steps } = state.unseen;
  const unseen = [count(callouts, 'callout', 'callouts'), count(spotlights, 'spotlight', 'spotlights'),
    count(steps, 'set of steps', 'sets of steps')].filter(Boolean);
  const silent = state.lines.filter((x) => x.characters && !x.sound).map((x) => x.key);
  return <>
    {state.theme.problem && <Banner status="warning" title="The theme can't be shown" description={`${sentence(state.theme.problem)} This preview has the built-in look.`} />}
    {state.speech.problem ? <Banner status="warning" title="The new narration can't be generated" description={sentence(state.speech.problem)} />
      : silent.length > 0 && <Banner status="info" title="New narration isn't generated yet"
        description={`The preview is silent for ${silent.join(', ')}, and the length is an estimate. Render asks you before it spends any credits.`} />}
    {unseen.length > 0 && <Banner status="info" title={unseenTitle(unseen)}
      description="Callouts, spotlights and steps can't be shown or changed here yet. Render includes them." />}
    {state.skipped.map(({ what, at }) => <Banner key={what} status="warning" title="This change doesn't fit this recording, so it is left out"
      description={sentence(what)} endContent={<Button size="sm" label="Remove it" onClick={() => void session.act([at, null])} />} />)}
    {state.others.map(({ kind, skipped }) => skipped.length > 0 && <Banner key={kind} status="warning"
      title={`Not all of this fits the ${RUN[kind].toLowerCase()}`}
      description={<>The {RUN[kind].toLowerCase()}'s video has the same changes, but leaves these out:{skipped.map((what) => <div key={what}>{sentence(what)}</div>)}</>} />)}
  </>;
}

function Editor({ session, state }: { session: EditSession; state: EditState }) {
  const [asking, setAsking] = useState(false);
  const { status, conflict, kind, name } = session, other = state.others[0]?.kind;
  const running = state.render?.running ?? false, bad = status.bad || session.problem !== '';
  return <div className="edit">
    <aside>
      <header>
        <Link size="sm" href={link('videos', name)}>Back to the video</Link>
        <div className="row">
          <Heading level={1}>{name}</Heading>
          <Badge variant={kind === 'real' ? 'success' : 'neutral'} label={RUN[kind]} />
        </div>
        <div role="status" data-testid="status"><Text size="sm" color="secondary">{status.bad ? '' : status.text}</Text></div>
      </header>
      <div className="buttons">
        <Button size="sm" label="Undo" isDisabled={!state.undo && !session.refused} onClick={() => void session.undo()} />
        <Button size="sm" label="Redo" isDisabled={!state.redo || session.stuck} onClick={() => void session.redo()} />
        <Button size="sm" variant="primary" label="Render" isDisabled={running || !!state.problem || session.speaking !== ''} onClick={() => void session.render()} />
      </div>
      <RenderStatus session={session} state={state} />
      {bad && <Banner status="error" title={conflict ? 'Your change isn\'t saved yet' : sentence(status.bad ? status.text : session.problem)}
        description={conflict && status.text}
        endContent={conflict && <Button size="sm" label="Keep mine" onClick={session.keepMine} />} />}
      {state.problem && <Banner status="error" title="The edits can't be used until this is put right" description={<span className="path">{state.problem}</span>} />}
      <Notes session={session} state={state} />
      {!state.problem && <Controls session={session} state={state} />}
      <footer>
        {other && <Text as="p" size="sm" color="secondary">Your changes also go into the {RUN[other].toLowerCase()}'s video. <Link size="sm" href={editLink(name, other)}>Edit the {RUN[other].toLowerCase()}</Link></Text>}
        <div><Button size="sm" label="Back to the original recording" isDisabled={!state.edited || running} onClick={() => setAsking(true)} /></div>
        <Text as="p" size="sm" color="secondary">Changes are kept in <span className="path">{state.path}</span></Text>
      </footer>
      {session.asking && <Agreement session={session} asking={session.asking} />}
      <AlertDialog isOpen={asking} onOpenChange={setAsking} title="Go back to the original recording?"
        description={`This removes every change to ${name}'s video, for dry and real runs alike. You can undo it while the app is running.`}
        actionLabel="Remove my changes" actionVariant="destructive" onAction={() => { setAsking(false); void session.reset(); }} />
    </aside>
    <main>
      <Stage session={session} state={state} />
      <Timeline session={session} state={state} />
    </main>
  </div>;
}

export function EditScreen({ name, kind }: { name: string; kind: Kind }) {
  const [session] = useState(() => findSession(name, kind));
  useSyncExternalStore(session.subscribe, session.snapshot);
  useEffect(() => { session.open(); return () => session.close(); }, [session]);
  const { state, missing, status } = session;
  if (state && !missing) return <Editor session={session} state={state} />;
  if (!missing && !status.bad) return <main className="noedit"><Text color="secondary">Loading</Text></main>;
  return <main className="noedit">
    <EmptyState headingLevel={1} title={`${name} can't be edited`} description={sentence(missing || status.text)}
      actions={<Button label="Go to your videos" href={link('videos')} />} />
  </main>;
}
