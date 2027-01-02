/** Plays a recording as its video will be, by following the server's plan.
 *
 * What is shown when, and how it is drawn, all comes from the code that builds the video: see app/preview.py. */
import { type Hold, inVideo, nextKept, type Overlay, type Plan } from './state';

const FPS = 30;
const WIDTH = 1920, HEIGHT = 1080;
const AHEAD = 3;  // seconds: when to get the next caption's frame ready

interface FrameWindow extends Window { draw(given: object): Promise<string>; seek(ms: number): void }

interface Layer { overlay: Overlay; frame: HTMLIFrameElement; asked: string; ready: boolean }

const block = (className: string) => Object.assign(document.createElement('div'), { className });

export class Player {
  at = 0;  // in the recording's time
  hold: Hold | null = null;  // the picture is standing still at its moment
  private heldFor = 0;  // seconds of that so far
  private heldSince = 0;  // on the browser's clock, while playing
  hearing = '';  // the address of the one line that is playing by itself
  private voice: HTMLAudioElement | null = null;
  playing = false;
  failed = false;  // the raw video can't be played
  readonly problems = new Map<string, string>();  // by slide: why the video would stop on it
  private plan: Plan | null = null;
  private readonly root = block('playback');
  private readonly page = block('page');
  private readonly video = document.createElement('video');
  private layers = new Map<string, Layer>();
  private sounds = new Map<string, HTMLAudioElement>();  // by line and address, as lines can share a file
  private version = '';
  private listeners = new Set<() => void>();
  private revision = 0;

  constructor(private readonly url: string) {
    this.video.muted = true;  // the sound is the narration's own files
    this.video.preload = 'auto';
    this.video.disablePictureInPicture = true;
    for (const event of ['seeked', 'loadeddata']) this.video.addEventListener(event, () => this.update());
    this.video.addEventListener('error', () => { this.failed = true; this.playing = false; this.changed(); });
    this.video.addEventListener('ended', () => { if (this.playing) this.finish(); });
    this.page.append(this.video);
    this.root.append(this.page);
  }

  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener); }; };
  snapshot = () => this.revision;
  private changed() { this.revision++; for (const listener of this.listeners) listener(); }

  attach = (place: HTMLElement | null) => {
    if (!place) { this.pause(); this.root.remove(); return; }
    for (const { frame } of this.layers.values()) frame.remove();  // they would load again anyway
    this.layers.clear();
    place.append(this.root);
    this.update();
  };

  setPlan(plan: Plan, version: string) {
    this.plan = plan;
    if (this.hold) {
      this.hold = plan.holds.find(({ at }) => Math.abs(at - this.at) < 1e-3) ?? null;
      if (!this.hold && this.playing) this.resume();
    }
    if (version !== this.version) {
      this.version = version;
      this.failed = false;
      this.video.src = `${this.url}/raw?v=${version}`;
      this.silence();
      this.sounds.clear();
      this.hold = null;
      this.at = Math.min(this.at, plan.length);
      this.show();
    }
    this.update();
  }

  get length() { return this.plan?.length ?? 0; }

  /** Where this is in the video. */
  get now() {
    if (!this.plan) return 0;
    return inVideo(this.plan, this.at) - (this.hold ? this.hold.seconds - this.heldFor : 0);
  }

  seek(at: number, heldFor?: number) {
    if (!this.plan) return;
    this.hold = heldFor === undefined ? null : this.plan.holds.find((h) => h.at === at) ?? null;
    this.heldFor = heldFor ?? 0;
    this.at = Math.max(0, Math.min(at, this.plan.length));
    this.silence();
    this.show();
    this.update();
  }

  /** Move by so many seconds, which can end part way through a held picture. */
  step(by: number) {
    if (!this.plan) return;
    const before = (at: number) => this.plan!.holds.reduce((sum, h) => h.at <= at + 1e-6 ? sum + h.seconds : sum, 0);
    const to = this.at + before(this.at) + by - (this.hold ? this.hold.seconds - this.heldFor : 0);
    for (const { at, seconds } of this.plan.holds) {
      const begins = at + before(at) - seconds;
      if (to >= begins && to < begins + seconds) return this.seek(at, to - begins);
    }
    this.seek(to - this.plan.holds.reduce((sum, h) => h.at + before(h.at) <= to ? sum + h.seconds : sum, 0));
  }

  /** The number of the frame that is on screen, as the finished video would have it without cuts. */
  private get frame() {
    if (this.hold) return Math.round(this.hold.at * FPS) - 1;
    return Math.floor(Math.max(0, Math.min(this.at, this.length - 1 / FPS)) * FPS + 1e-3);
  }

  private show() { this.video.currentTime = (this.frame + Math.round(this.plan!.zero * FPS) + 0.5) / FPS; }

  play() {
    if (!this.plan || this.failed) return;
    this.silence();
    if (this.hold) {
      this.playing = true;
      this.heldSince = performance.now() - this.heldFor * 1000;
      requestAnimationFrame(this.follow);
      return this.changed();
    }
    const start = this.at >= this.plan.length - 1 / FPS ? 0 : this.at;
    const at = nextKept(this.plan, start) ?? nextKept(this.plan, 0);
    if (at === null) return;
    this.at = at;
    this.show();
    this.playing = true;
    this.video.play().catch(() => this.pause());
    requestAnimationFrame(this.follow);
    this.changed();
  }

  pause() {
    if (!this.playing) return;
    this.playing = false;
    this.video.pause();
    this.silence();
    this.show();
    this.changed();
  }

  toggle = () => { if (this.playing) this.pause(); else this.play(); };

  private finish() { this.at = this.plan!.length; this.pause(); this.update(); }

  /** Carry on after a hold. */
  private resume() {
    const next = nextKept(this.plan!, this.at);
    if (next === null) return this.finish();
    this.at = next;
    this.show();
    this.video.play().catch(() => this.pause());
  }

  private follow = () => {
    if (!this.playing || !this.plan) return;
    if (this.hold) {
      this.heldFor = (performance.now() - this.heldSince) / 1000;
      if (this.heldFor >= this.hold.seconds) { this.hold = null; this.resume(); }
    } else if (!this.video.seeking) {
      const at = this.video.currentTime - this.plan.zero, next = nextKept(this.plan, at);
      const hold = this.plan.holds.find((h) => this.at < h.at && at >= h.at - 1 / FPS);
      if (hold) {
        this.hold = hold;
        this.at = hold.at;
        this.heldFor = 0;
        this.heldSince = performance.now();
        this.video.pause();
        this.show();
      } else if (next === null) return this.finish();
      else {
        this.at = next;
        if (next > at + 1 / FPS) this.show();  // skip a cut
      }
    }
    this.update();
    requestAnimationFrame(this.follow);
  };

  // ---- Showing one moment

  private update() {
    const { plan } = this;
    if (!plan || !this.root.isConnected) return;
    const moment = this.frame / FPS;
    const [, x, y, width] = this.view(plan.camera, moment);
    this.page.style.transform = `scale(${WIDTH / width!}) translate(${-x!}px, ${-y!}px)`;
    const now = this.hold ? Math.floor(this.now * FPS + 1e-3) / FPS : inVideo(plan, moment);
    const wanted = new Set<string>();
    plan.overlays.forEach((overlay, i) => {
      const at = overlay.onPage ? moment : now;
      // every slide is kept, to know if its text fits
      if (!overlay.draw.tooLong && (at < overlay.start - AHEAD || at > overlay.end + 0.5)) return;
      wanted.add(overlay.id);
      const layer = this.layer(overlay);
      const since = at - overlay.start, left = overlay.end - at;
      const visible = since >= -1e-3 && left > 1e-3;
      layer.frame.style.zIndex = String(i + 1);
      layer.frame.style.visibility = visible ? 'visible' : 'hidden';
      if (!visible) return;
      const fade = (by: number, seconds: number) => seconds ? Math.max(0, Math.min(1, by / seconds)) : 1;
      layer.frame.style.opacity = String(fade(since, overlay.fadeIn) * fade(left, overlay.fadeOut));
      if (layer.ready) (layer.frame.contentWindow as FrameWindow).seek(Math.max(0, since) * 1000);
    });
    for (const [id, { frame }] of this.layers) if (!wanted.has(id)) { frame.remove(); this.layers.delete(id); this.problems.delete(id); }
    this.sound(plan, this.now);
    const ready = this.video.readyState >= 2 && !this.video.seeking
      && [...this.layers.values()].every((l) => l.ready || l.frame.style.visibility === 'hidden');
    this.root.dataset.ready = String(ready);
    this.changed();
  }

  private view(camera: Plan['camera'], moment: number): Plan['camera'][number] {
    const next = camera.findIndex(([at]) => at > moment);
    const after = camera[next === -1 ? camera.length - 1 : next] ?? [0, 0, 0, WIDTH];
    if (next === -1) return after;
    const before = camera[next - 1];
    if (!before) return [0, 0, 0, WIDTH];
    const part = (moment - before[0]) / (after[0] - before[0]);
    return before.map((value, i) => value + (after[i]! - value) * part) as typeof after;
  }

  private layer(overlay: Overlay): Layer {
    let layer = this.layers.get(overlay.id);
    if (layer && layer.frame.getAttribute('src') !== overlay.frame) { layer.frame.remove(); layer = undefined; }
    if (!layer) {
      const frame = document.createElement('iframe');
      frame.src = overlay.frame;
      frame.tabIndex = -1;
      frame.setAttribute('aria-hidden', 'true');
      const made: Layer = layer = { overlay, frame, asked: '', ready: false };
      frame.addEventListener('load', () => this.draw(made));
      this.layers.set(overlay.id, layer);
      (overlay.onPage ? this.page : this.root).append(frame);
    }
    layer.overlay = overlay;
    if (layer.asked && layer.asked !== JSON.stringify(overlay.draw)) void this.draw(layer);
    return layer;
  }

  private async draw(layer: Layer) {
    const { overlay, frame } = layer, given = JSON.stringify(overlay.draw);
    layer.asked = given;
    let problem = '';
    try {
      problem = await (frame.contentWindow as FrameWindow).draw(overlay.draw);
    } catch {
      problem = 'it can\'t be drawn here';
    }
    if (layer.asked !== given || this.layers.get(overlay.id) !== layer) return;  // overtaken
    layer.ready = true;
    if (problem) this.problems.set(overlay.id, problem);
    else this.problems.delete(overlay.id);
    this.update();
  }

  // ---- The narration

  private silence() {
    for (const sound of this.sounds.values()) sound.pause();
    this.voice?.pause();
    this.voice = null;
    this.hearing = '';
  }

  /** Play one line by itself, or stop it. */
  hear(url: string) {
    const again = this.hearing === url;
    this.pause();
    this.silence();
    if (!again) {
      const voice = this.voice = new Audio(url), stop = () => { if (this.voice === voice) { this.silence(); this.changed(); } };
      this.hearing = url;
      voice.addEventListener('ended', stop);
      voice.play().catch(stop);
    }
    this.changed();
  }

  private sound(plan: Plan, now: number) {
    const sounds = new Map(plan.sounds.map((x) => [`${x.line} ${x.url}`, x]));
    for (const [id, sound] of this.sounds) if (!sounds.has(id)) { sound.pause(); this.sounds.delete(id); }
    for (const [id, { url, start, end }] of sounds) {
      if (now < start - AHEAD || now >= end) { this.sounds.get(id)?.pause(); continue; }
      let sound = this.sounds.get(id);
      if (!sound) this.sounds.set(id, sound = new Audio(url));
      const at = now - start;
      if (!this.playing || at < 0) { sound.pause(); continue; }
      if (Math.abs(sound.currentTime - at) > 0.15) sound.currentTime = at;
      if (sound.paused && !sound.ended) sound.play().catch(() => {});
    }
  }
}

export { HEIGHT, WIDTH };
