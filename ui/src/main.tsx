import '@astryxdesign/theme-neutral/fonts.css';
import '@astryxdesign/core/reset.css';
import '@astryxdesign/core/astryx.css';
import '@astryxdesign/theme-neutral/theme.css';

import { Theme } from '@astryxdesign/core/theme';
import { TopNav, TopNavItem } from '@astryxdesign/core/TopNav';
import { neutralTheme } from '@astryxdesign/theme-neutral/built';
import { useEffect } from 'react';
import { createRoot } from 'react-dom/client';

import './app.css';
import { EditScreen } from './edit/EditScreen';
import { link, useRoute } from './route';
import { ThemeScreen } from './theme/ThemeScreen';
import { Themes } from './themes/Themes';
import { Videos } from './videos/Videos';

function App() {
  const { section, name, edit } = useRoute();
  const title = edit ? `Edit ${name}` : section === 'videos' ? 'Videos' : name || 'Themes';
  useEffect(() => { document.title = `${title} - showrunner`; }, [title]);
  return <div className="app">
    <TopNav label="Sections">
      <TopNavItem label="Videos" href={link('videos')} isSelected={section === 'videos'} />
      <TopNavItem label="Themes" href={link('themes')} isSelected={section === 'themes'} />
    </TopNav>
    <div className="screen">
      {edit ? <EditScreen key={`${edit}/${name}`} name={name} kind={edit} /> : section === 'videos' ? <Videos name={name} /> : name ? <ThemeScreen key={name} name={name} /> : <Themes />}
    </div>
  </div>;
}

createRoot(document.getElementById('root')!).render(<Theme theme={neutralTheme}><App /></Theme>);
