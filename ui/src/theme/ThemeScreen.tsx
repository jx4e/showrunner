import { Button } from '@astryxdesign/core/Button';
import { EmptyState } from '@astryxdesign/core/EmptyState';
import { useEffect, useState } from 'react';

import { link } from '../route';
import { request } from '../server';
import { type Config, findSession, startSession } from './session';
import { ThemeEditor } from './ThemeEditor';

/** The editor for the theme in the address, once the server has said there is one. */
export function ThemeScreen({ name }: { name: string }) {
  const [session, setSession] = useState(() => findSession(name));
  const [problem, setProblem] = useState('');
  useEffect(() => {
    if (session) return;
    let left = false;
    request<Config>(`/theme/${encodeURIComponent(name)}/config`).then(
      (config) => { if (!left) setSession(startSession(config)); },
      (e: Error) => { if (!left) setProblem(e.message); });
    return () => { left = true; };
  }, [name]);
  if (session) return <ThemeEditor session={session} />;
  if (!problem) return null;
  return <main className="notheme">
    <EmptyState headingLevel={1} title={`${name} can't be opened`}
      description={name === 'default' ? 'It is the built-in look. Create a theme of your own to change it.' : problem}
      actions={<Button label="Go to your themes" href={link('themes')} />} />
  </main>;
}
