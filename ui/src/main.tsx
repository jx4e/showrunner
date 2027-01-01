import '@astryxdesign/theme-neutral/fonts.css';
import '@astryxdesign/core/reset.css';
import '@astryxdesign/core/astryx.css';
import '@astryxdesign/theme-neutral/theme.css';

import { Theme } from '@astryxdesign/core/theme';
import { neutralTheme } from '@astryxdesign/theme-neutral/built';
import type { ReactNode } from 'react';
import { createRoot } from 'react-dom/client';

import { type Config as ThemeConfig, Session } from './theme/session';
import { ThemeEditor } from './theme/ThemeEditor';
import { Videos } from './videos/Videos';

type Config = { screen: 'theme' } & ThemeConfig | { screen: 'videos' };

/** Each command serves this same page, and its server says which screen to show. */
function open(config: Config): ReactNode {
  if (config.screen === 'videos') {
    document.title = 'Videos - showrunner';
    return <Videos />;
  }
  document.title = `${config.name} - showrunner theme`;
  const session = new Session(config);
  addEventListener('keydown', session.undoKey);
  return <ThemeEditor session={session} />;
}

const screen = open(await (await fetch('/config')).json());
createRoot(document.getElementById('root')!).render(<Theme theme={neutralTheme}>{screen}</Theme>);
