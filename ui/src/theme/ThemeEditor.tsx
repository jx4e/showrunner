import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { TextArea } from '@astryxdesign/core/TextArea';
import { TextInput } from '@astryxdesign/core/TextInput';
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';

import './theme.css';
import { CONTROLS } from './controls';
import { PART_IDS, PARTS, type SampleId, type Setting } from './parts';
import type { Session } from './session';

function Control({ session, setting }: { session: Session; setting: Setting }) {
  const { selected, preview, config } = session;
  const fixed = preview.overridden(selected, setting);
  const Kind = CONTROLS[setting.kind], reset = setting.kind === 'logo' ? 'Remove' : 'Reset';
  const value = setting.kind === 'logo' || setting.kind === 'place' ? session.value(setting.name) : preview.read(selected, setting);
  return <div className="control">
    <div className="row">
      <Text weight="medium">{setting.label}</Text>
      {!session.isDefault(setting.name) && <Button size="sm" variant="ghost" label={`${reset} ${setting.label}`}
        onClick={() => session.edit(setting.name, config.defaults[setting.name]!)}>{reset}</Button>}
    </div>
    <Kind setting={setting} value={value} isDisabled={fixed} onChange={(next) => session.edit(setting.name, next)}
      fonts={session.fonts} fontProblem={session.fontProblem} uploadProblem={session.uploadProblem(setting.name)}
      onUpload={(files) => session.upload(setting.name, files)} />
    {fixed && <Text color="secondary" size="sm">Set by a rule in Advanced, so it can't be changed here.</Text>}
  </div>;
}

function Sample({ session, id }: { session: Session; id: SampleId }) {
  const props = { label: 'Sample text', description: 'Only for this preview. Each video has its own text.',
    value: session.samples[id], onChange: (text: string) => session.setSample(id, text) };
  return id === 'caption' ? <TextArea {...props} rows={3} htmlMaxLength={session.config.captionChars} /> : <TextInput {...props} />;
}

function Simple({ session }: { session: Session }) {
  const { selected, preview } = session, part = PARTS[selected];
  return <>
    <nav className="parts" aria-label="Parts">
      {PART_IDS.map((id) => <Button key={id} size="sm" label={PARTS[id].label} aria-pressed={id === selected}
        variant={id === selected ? 'primary' : 'secondary'} onClick={() => session.select(id)} />)}
    </nav>
    <div>
      <Heading level={2}>{part.label}</Heading>
      {part.hint && <Text as="p" color="secondary" size="sm">{part.hint}</Text>}
    </div>
    <div className="controls" key={selected}>
      {selected in session.samples && <Sample session={session} id={selected as SampleId} />}
      {session.loaded && part.settings.filter((s) => !s.name.startsWith('--logo-') || preview.hasLogo).map((s) => <Control key={s.name} session={session} setting={s} />)}
    </div>
  </>;
}

function Advanced({ session }: { session: Session }) {
  return <>
    <Text as="p" className="path" color="secondary" size="sm">{session.config.path}</Text>
    <div className="css">
      <TextArea label="Theme CSS" isDisabled={!session.loaded} value={session.css} hasSpellCheck={false} onChange={(css) => session.editCss(css)} />
    </div>
  </>;
}

function Stage({ session }: { session: Session }) {
  const stage = useRef<HTMLElement>(null);
  const [scale, setScale] = useState(0.1);
  useLayoutEffect(() => {
    const el = stage.current!;
    const observer = new ResizeObserver(() =>
      setScale(Math.max(0.1, Math.min((el.clientWidth - 40) / 1920, (el.clientHeight - 40) / 2160))));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return <main className="stage" ref={stage}>
    <div style={{ width: 1920 * scale, height: 2160 * scale }}>
      <iframe title="Theme preview. Click a part to edit it." src={`/theme/${session.config.name}/frame`} ref={session.preview.attach}
        onLoad={session.frameLoaded} style={{ transform: `scale(${scale})` }} />
    </div>
  </main>;
}

export function ThemeEditor({ session }: { session: Session }) {
  useSyncExternalStore(session.subscribe, session.snapshot);
  useEffect(() => { session.open(); return () => session.close(); }, [session]);
  const { advanced, status, missing } = session;
  return <div className={advanced ? 'editor advanced' : 'editor'}>
    <aside className="panel">
      <div>
        <header className="row">
          <Heading level={1}>{session.config.name}</Heading>
          <Button size="sm" label="Undo" isDisabled={!session.canUndo && !session.refused} onClick={session.undo} />
        </header>
        <div role="status" data-testid="status"><Text size="sm" color="secondary">{status.bad ? '' : status.text}</Text></div>
      </div>
      {status.bad && <Banner status="error" title={status.text}
        endContent={session.conflict && <Button size="sm" label="Save mine" onClick={session.replaceFile} />} />}
      {missing.length > 0 && <Banner status="error" title={`Not found in the theme's folder: ${missing.join(', ')}`}
        description="Recording will fail until this is fixed." />}
      {advanced ? <Advanced session={session} /> : <Simple session={session} />}
      <footer>
        <Button label={advanced ? 'Back to simple editing' : 'Advanced'} aria-expanded={advanced}
          onClick={() => session.setAdvanced(!advanced)} />
      </footer>
    </aside>
    <Stage session={session} />
  </div>;
}
