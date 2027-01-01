/** The demos on disk, as the server describes them, and which one is open. */
import { useEffect, useState, useSyncExternalStore } from 'react';

export type Kind = 'real' | 'dry';

export interface Video {
  kind: Kind;
  version: string;         // changes when the file does
  size: number;            // bytes
  date: number;            // seconds, like every time here
  seconds: number | null;  // null if the file can't be read
}

export interface Demo {
  name: string;
  date: number;
  videos: Video[];  // newest first
  error: { summary: string; text: string; date: number; image: string | null } | null;
}

// The version makes the browser load a changed file again.
export const videoUrl = (name: string, v: Video) => `/video/${encodeURIComponent(name)}/${v.kind}?v=${v.version}`;
export const thumbnailUrl = (name: string, v: Video) => `/thumbnail/${encodeURIComponent(name)}/${v.kind}?v=${v.version}`;
export const errorImageUrl = (name: string, version: string) => `/error/${encodeURIComponent(name)}?v=${version}`;

/** Asks again every second, so that new recordings show up by themselves. */
export function useDemos() {
  const [demos, setDemos] = useState<Demo[] | null>(null);
  const [problem, setProblem] = useState('');
  useEffect(() => {
    let timer = 0, shown = '', stopped = false;
    const poll = async () => {
      try {
        const response = await fetch('/demos'), text = await response.text();
        if (stopped) return;
        if (!response.ok) setProblem(JSON.parse(text).error);
        else {
          setProblem('');
          if (text !== shown) setDemos(JSON.parse(shown = text));
        }
      } catch {
        if (stopped) return;
        setProblem('The app has stopped. Run `showrunner app` again to keep browsing.');
      }
      timer = window.setTimeout(poll, 1000);
    };
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, []);
  return { demos, problem };
}

const followHash = (changed: () => void) => {
  addEventListener('hashchange', changed);
  return () => removeEventListener('hashchange', changed);
};

/** The open demo is in the address, so that reloading and the back button work. */
export function useOpenName(): string {
  const hash = useSyncExternalStore(followHash, () => location.hash.slice(1));
  try { return decodeURIComponent(hash); } catch { return hash; }
}
