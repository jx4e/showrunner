/** The demos on disk, as the server describes them. */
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
  edit: Partial<Record<Kind, string>>;  // why each can't be edited, or '' if it can
  error: { summary: string; text: string; date: number; image: string | null } | null;
}

// The version makes the browser load a changed file again.
export const videoUrl = (name: string, v: Video) => `/video/${encodeURIComponent(name)}/${v.kind}?v=${v.version}`;
export const thumbnailUrl = (name: string, v: Video) => `/thumbnail/${encodeURIComponent(name)}/${v.kind}?v=${v.version}`;
export const errorImageUrl = (name: string, version: string) => `/error/${encodeURIComponent(name)}?v=${version}`;
