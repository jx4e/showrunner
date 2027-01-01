export function length(seconds: number | null): string {
  if (seconds === null) return 'Unknown length';
  const s = Math.round(seconds), pad = (n: number) => String(n).padStart(2, '0');
  const hours = Math.floor(s / 3600), minutes = Math.floor(s / 60) % 60;
  return hours ? `${hours}:${pad(minutes)}:${pad(s % 60)}` : `${minutes}:${pad(s % 60)}`;
}

export function size(bytes: number): string {
  const mb = bytes / 1e6;  // as `showrunner check` counts them
  return mb < 0.1 ? `${Math.max(1, Math.round(bytes / 1e3))} KB` : `${mb.toFixed(mb < 10 ? 1 : 0)} MB`;
}

const DAY = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });
const MINUTE = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });
export const day = (seconds: number) => DAY.format(seconds * 1000);
export const minute = (seconds: number) => MINUTE.format(seconds * 1000);
