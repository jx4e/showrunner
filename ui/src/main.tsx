import '@astryxdesign/theme-neutral/fonts.css';
import '@astryxdesign/core/reset.css';
import '@astryxdesign/core/astryx.css';
import '@astryxdesign/theme-neutral/theme.css';
import './app.css';

import { Theme } from '@astryxdesign/core/theme';
import { neutralTheme } from '@astryxdesign/theme-neutral/built';
import { createRoot } from 'react-dom/client';

import { ThemeEditor } from './theme/ThemeEditor';
import { type Config, Session } from './theme/session';

const config: Config = await (await fetch('/config')).json();
document.title = `${config.name} - showrunner theme`;
const session = new Session(config);
addEventListener('keydown', session.undoKey);

createRoot(document.getElementById('root')!).render(
  <Theme theme={neutralTheme}>
    <ThemeEditor session={session} />
  </Theme>,
);
