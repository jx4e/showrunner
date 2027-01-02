/** Talking to the app's server. */
import { useCallback, useEffect, useState } from 'react';

// on the same port, or this page couldn't find it
const STOPPED = `The app has stopped. Run \`showrunner app --port ${location.port}\` to carry on.`;

export class RequestError extends Error {
  constructor(message: string, readonly retry: boolean) { super(message); }
}

// A save can finish after the page has closed, but browsers allow that only for small ones.
export const outlivesPage = (body: object) => JSON.stringify(body).length < 15_000;

/** Gets `url`, or posts `body` to it. */
export async function request<T>(url: string, body?: object): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, body && { method: 'POST', body: JSON.stringify(body), keepalive: outlivesPage(body) });
  } catch {
    throw new RequestError(STOPPED, true);
  }
  const answer = await response.json();
  if (!response.ok) throw new RequestError(answer.error, response.status >= 500);
  return answer;
}

/** Asks again every second, so that what is new shows up by itself. */
export function usePolled<T>(url: string) {
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState('');
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    let timer = 0, shown = '', stopped = false;
    const poll = async () => {
      try {
        const answer = await request<T>(url), text = JSON.stringify(answer);
        if (stopped) return;
        setProblem('');
        if (text !== shown) { shown = text; setData(answer); }
      } catch (e) {
        if (stopped) return;
        setProblem((e as Error).message);
      }
      timer = window.setTimeout(poll, 1000);
    };
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [url, asked]);
  return { data, problem, refresh: useCallback(() => setAsked((n) => n + 1), []) };
}
