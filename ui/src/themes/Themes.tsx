import { Badge } from '@astryxdesign/core/Badge';
import { Banner } from '@astryxdesign/core/Banner';
import { Button } from '@astryxdesign/core/Button';
import { Card } from '@astryxdesign/core/Card';
import { Heading } from '@astryxdesign/core/Heading';
import { Text } from '@astryxdesign/core/Text';
import { TextInput } from '@astryxdesign/core/TextInput';
import { useRef, useState } from 'react';

import { link } from '../route';
import { request, usePolled } from '../server';
import { useStuck } from '../theme/session';
import './themes.css';

const BUILT_IN = 'default';

interface ThemeInfo { name: string; version: string }  // the version changes when its files do

interface Library {
  themes: ThemeInfo[];
  default: string | null;
  problem: string | null;  // why the default can't be used
  setting: string | null;  // SHOWRUNNER_THEME
}

/** Drawn by the browser from the theme's own CSS, and only once scrolled near. */
function Picture({ name }: { name: string }) {
  return <div className="picture">
    <iframe src={`/theme/${name}/picture`} title={`${name} preview`} loading="lazy" inert />
  </div>;
}

function ThemeCard({ theme: { name, version }, isDefault, isFixed, onChoose, onCreate }: {
  theme: ThemeInfo; isDefault: boolean; isFixed: boolean; onChoose: () => void; onCreate: () => void;
}) {
  const builtIn = name === BUILT_IN, picture = <Picture key={version} name={name} />;
  return <li><Card padding={0}>
    {builtIn ? picture : <a href={link('themes', name)} tabIndex={-1} aria-hidden>{picture}</a>}
    <div className="about">
      <div className="row">
        <Heading level={2}>{name}</Heading>
        {isDefault && <Badge variant="success" label="Default" />}
      </div>
      {builtIn && <Text color="secondary" size="sm">Built in. To change it, create a theme: it starts out looking like this.</Text>}
      <div className="actions">
        {builtIn ? <Button size="sm" label="Create a theme" onClick={onCreate} />
          : <Button size="sm" label="Edit" aria-label={`Edit ${name}`} href={link('themes', name)} />}
        {!isDefault && !isFixed && <Button size="sm" variant="ghost" label="Make default"
          aria-label={`Make ${name} the default`} onClick={onChoose} />}
      </div>
    </div>
  </Card></li>;
}

export function Themes() {
  const { data, problem, refresh } = usePolled<Library>('/themes');
  const stuck = useStuck();
  const [name, setName] = useState('');
  const [refused, setRefused] = useState('');   // why the theme couldn't be created
  const [failed, setFailed] = useState('');     // why the default couldn't be changed
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const create = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await request('/themes/new', { name: name.trim() });
      location.hash = link('themes', name.trim());
    } catch (e) {
      setRefused((e as Error).message);
      setBusy(false);
    }
  };
  const choose = async (chosen: string) => {
    try {
      await request('/themes/default', { name: chosen });
      setFailed('');
      refresh();
    } catch (e) {
      setFailed((e as Error).message);
    }
  };

  return <main className="themes">
    <header>
      <div>
        <Heading level={1}>Themes</Heading>
        <Text color="secondary">How title cards, captions and highlights look. Videos that don't name a theme use the default.</Text>
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void create(); }}>
        <TextInput label="New theme" placeholder="Name" value={name} ref={input} autoComplete="off" hasSpellCheck={false}
          status={refused ? { type: 'error' } : undefined}
          onChange={(text) => { setName(text); setRefused(''); }} />
        <Button type="submit" variant="primary" label="Create" isDisabled={!name.trim() || busy} />
      </form>
    </header>
    {problem && <Banner status="error" title={problem} />}
    {refused && <Banner status="error" title={`The theme wasn't created: ${refused}`} />}
    {failed && <Banner status="error" title={`The default wasn't changed: ${failed}`} />}
    {stuck.map(([theme, why]) => <Banner key={theme} status="error" title={`Your last change to ${theme} isn't saved yet`}
      description={why} endContent={<Button size="sm" label={`Open ${theme}`} href={link('themes', theme)} />} />)}
    {data?.setting && <Banner status="info" title={`SHOWRUNNER_THEME is set to ${data.setting}, and it wins over a default chosen here`}
      description="To choose one here, remove it from the .env file in your showrunner folder, or from your shell, and start the app again." />}
    {data?.problem && <Banner status="error" title="Videos that don't name a theme can't be recorded" description={data.problem} />}
    {data ? <ul>{data.themes.map((t) => <ThemeCard key={t.name} theme={t} isDefault={t.name === data.default}
      isFixed={!!data.setting} onChoose={() => void choose(t.name)} onCreate={() => input.current!.focus()} />)}</ul>
      : !problem && <Text color="secondary">Loading</Text>}
  </main>;
}
