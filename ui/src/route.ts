/** Where you are is in the address after the #, so that reload, back and links work:
 * #videos, #videos/<demo>, #videos/<demo>/edit/<real or dry>, #themes or #themes/<theme>. */
import { useSyncExternalStore } from 'react';

export type Section = 'videos' | 'themes';

export const link = (section: Section, name = '') => `#${section}${name && `/${encodeURIComponent(name)}`}`;

export const editLink = (name: string, kind: 'real' | 'dry') => `${link('videos', name)}/edit/${kind}`;

const followHash = (changed: () => void) => {
  addEventListener('hashchange', changed);
  return () => removeEventListener('hashchange', changed);
};

export function useRoute(): { section: Section; name: string; edit?: 'real' | 'dry' } {
  const hash = useSyncExternalStore(followHash, () => location.hash);
  const [, section, rest = '', edit] = hash.match(/^#(videos|themes)(?:\/(.*?))??(?:\/edit\/(real|dry))?$/) ?? [];
  let name = rest;
  try { name = decodeURIComponent(rest); } catch { /* typed by hand */ }
  return { section: section === 'themes' ? 'themes' : 'videos', name, edit: edit as 'real' | 'dry' | undefined };
}
