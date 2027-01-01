// Fake cursor overlay for recordings (Playwright videos show no pointer).
// Registered via context.add_init_script, so it runs before every page script.
// Only element.style / Web Animations are used (no <style> tag, no innerHTML), so
// strict CSPs and Trusted Types cannot block it. Everything is wrapped so it never
// throws on about:blank or odd pages.
(() => {
  try {
    if (window.top !== window || window.__showrunner) return;
    const ID = '__showrunner_cursor', RING = '__showrunner_ring', KEY = '__showrunner_pos';
    const Z = '2147483647';
    const RING_COLOR = '__RING_COLOR__', CLICK_COLOR = '__CLICK_COLOR__';  // filled in by capture.cursor_script
    const tint = (color, pct) => `color-mix(in srgb, ${color} ${pct}%, transparent)`;
    let pos = { x: 960, y: 540 };
    try {
      const s = JSON.parse(sessionStorage.getItem(KEY) || 'null');
      if (s && isFinite(s.x) && isFinite(s.y)) pos = s;
    } catch (e) {}
    const save = () => { try { sessionStorage.setItem(KEY, JSON.stringify(pos)); } catch (e) {} };

    let el = null;
    const place = () => {
      if (!el) return;
      el.style.left = pos.x + 'px';
      el.style.top = pos.y + 'px';
    };
    const ensure = () => {
      const body = document.body;
      if (!body) return null;
      if (el && el.isConnected) return el;
      el = document.createElement('div');
      el.id = ID;
      const st = el.style;
      st.position = 'fixed'; st.left = '0px'; st.top = '0px';
      st.width = '24px'; st.height = '24px'; st.margin = '0'; st.padding = '0';
      st.pointerEvents = 'none'; st.zIndex = Z;
      st.filter = 'drop-shadow(1px 2px 2px rgba(0,0,0,0.45))';
      const NS = 'http://www.w3.org/2000/svg';
      const svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('width', '24'); svg.setAttribute('height', '24');
      svg.setAttribute('viewBox', '0 0 24 24');
      const path = document.createElementNS(NS, 'path');
      path.setAttribute('d', 'M1 1 L1 19 L6 14.5 L9.5 22 L12.5 20.7 L9.2 13.3 L16 13.3 Z');
      path.setAttribute('fill', '#111'); path.setAttribute('stroke', '#fff');
      path.setAttribute('stroke-width', '1.5'); path.setAttribute('stroke-linejoin', 'round');
      svg.appendChild(path); el.appendChild(svg);
      body.appendChild(el);
      place();
      return el;
    };
    const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

    const overlay = (cls, x, y, w, h, styles) => {
      const body = document.body;
      if (!body) return null;
      const d = document.createElement('div');
      d.className = cls;
      const s = d.style;
      s.position = 'fixed'; s.left = x + 'px'; s.top = y + 'px';
      s.width = w + 'px'; s.height = h + 'px'; s.boxSizing = 'border-box';
      s.pointerEvents = 'none'; s.zIndex = Z; s.margin = '0';
      Object.assign(s, styles);
      body.appendChild(d);
      return d;
    };

    window.__showrunner = {
      moveTo(x, y, ms) {
        ensure();
        const from = { x: pos.x, y: pos.y };
        if (!(ms > 0)) { pos = { x, y }; place(); save(); return Promise.resolve(); }
        return new Promise((resolve) => {
          const t0 = performance.now();
          const step = (now) => {
            const t = Math.min(1, (now - t0) / ms);
            const k = ease(t);
            pos = { x: from.x + (x - from.x) * k, y: from.y + (y - from.y) * k };
            ensure(); place();
            if (t < 1) requestAnimationFrame(step); else { save(); resolve(); }
          };
          requestAnimationFrame(step);
        });
      },
      pulse() {
        const d = overlay('__showrunner_pulse', pos.x - 20, pos.y - 20, 40, 40, {
          borderRadius: '50%', border: `3px solid ${tint(CLICK_COLOR, 90)}`,
          background: tint(CLICK_COLOR, 25),
        });
        if (!d) return;
        const a = d.animate([{ transform: 'scale(0.3)', opacity: 1 },
                             { transform: 'scale(1.4)', opacity: 0 }], { duration: 450, easing: 'ease-out' });
        a.onfinish = () => d.remove();
        setTimeout(() => d.remove(), 600);
      },
      ring(rect, ms) {
        const pad = 6;
        const d = overlay(RING, rect.x - pad, rect.y - pad, rect.width + 2 * pad, rect.height + 2 * pad, {
          border: `4px solid ${RING_COLOR}`, borderRadius: '8px',
          boxShadow: `0 0 0 3px ${tint(RING_COLOR, 25)}, 0 0 14px ${tint(RING_COLOR, 60)}`,
        });
        if (!d) return;
        const fade = Math.min(300, ms / 2);
        d.animate([{ opacity: 1, offset: 0 }, { opacity: 1, offset: (ms - fade) / ms },
                   { opacity: 0, offset: 1 }], { duration: ms, fill: 'forwards' });
        setTimeout(() => d.remove(), ms);
      },
    };

    const init = () => { ensure(); };
    if (document.body) init(); else document.addEventListener('DOMContentLoaded', init, { once: true });
  } catch (e) {}
})();
