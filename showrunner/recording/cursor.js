// Fake cursor overlay for recordings (Playwright videos show no pointer).
// Registered via context.add_init_script, so it runs before every page script.
// Only element.style / Web Animations are used (no <style> tag, no innerHTML), so
// strict CSPs and Trusted Types cannot block it. Everything is wrapped so it never
// throws on about:blank or odd pages.
(() => {
  try {
    if (window.top !== window || window.__showrunner) return;
    const ID = '__showrunner_cursor', KEY = '__showrunner_pos';
    const Z = '2147483647';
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
    };

    const init = () => { ensure(); };
    if (document.body) init(); else document.addEventListener('DOMContentLoaded', init, { once: true });
  } catch (e) {}
})();
