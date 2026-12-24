// Finds text that overlaps other text or leaves the screen, in a rendered page.
// Plain browser code with no imports: layout-check.mjs runs it in Playwright,
// and it can be pasted into any browser console as findLayoutProblems(window).
//
// What counts as a problem:
//   - "sideways": the page itself scrolls sideways (something is wider than the screen).
//   - "offscreen": a piece of text sits past the left or right edge of the screen.
//   - "overlap": two different pieces of text are drawn on top of each other.
//   - "cut": text runs past the side of a box that hides what sticks out.
// What is left alone on purpose: text inside a box that scrolls sideways
// (overflow auto/scroll), text cut with an ellipsis, screen-reader-only text,
// hidden text, and fixed or sticky bars (content scrolls under them by design).
function findLayoutProblems(win) {
  win = win || window;
  const doc = win.document;
  const W = doc.documentElement.clientWidth;
  const out = [];
  const css = (el) => win.getComputedStyle(el);

  const describe = (node) => {
    const el = node.nodeType === 1 ? node : node.parentElement;
    const parts = [];
    for (let e = el; e && e !== doc.body && parts.length < 3; e = e.parentElement) {
      let p = e.tagName.toLowerCase();
      const cls = (typeof e.className === "string" ? e.className : "").trim().split(/\s+/).filter(Boolean).slice(0, 3).join(".");
      if (cls) p += "." + cls;
      parts.unshift(p);
    }
    return parts.join(" > ");
  };

  // Walk up once per element and cache: is it shown, which box clips it, is it in a fixed bar.
  const info = new Map();
  const infoOf = (el) => {
    if (!el || el === doc.documentElement) return { shown: true, clip: null, fixed: false };
    if (info.has(el)) return info.get(el);
    const up = infoOf(el.parentElement);
    let res = up;
    if (up.shown) {
      const s = css(el);
      const r = el.getBoundingClientRect();
      const tiny = r.width <= 1 && r.height <= 1 && s.overflow !== "visible"; // sr-only
      // A closed <details> draws only its <summary>, though its other children still report boxes.
      const folded = el.parentElement && el.parentElement.tagName === "DETAILS" && !el.parentElement.open && el.tagName !== "SUMMARY";
      const shown = !(s.display === "none" || s.visibility === "hidden" || s.opacity === "0" || el.hidden || tiny || folded || s.contentVisibility === "hidden");
      let clip = up.clip;
      if (s.overflowX !== "visible") {
        clip = { el, rect: r, scrolls: s.overflowX === "auto" || s.overflowX === "scroll", ellipsis: s.textOverflow === "ellipsis" };
      }
      res = { shown, clip, fixed: up.fixed || s.position === "fixed" || s.position === "sticky" };
    }
    info.set(el, res);
    return res;
  };

  // 1. The page scrolls sideways.
  const sw = doc.documentElement.scrollWidth;
  if (sw > W + 1) {
    let widest = null, right = W;
    for (const el of doc.body.querySelectorAll("*")) {
      const i = infoOf(el);
      if (!i.shown || (i.clip && i.clip.el !== el)) continue;
      const r = el.getBoundingClientRect();
      if (r.right > right + 0.5) { right = r.right; widest = el; }
    }
    out.push({ kind: "sideways", px: Math.round(sw - W), where: widest ? describe(widest) : "?" });
  }

  // 2. Every visible line of text, as boxes.
  const boxes = [];
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const range = doc.createRange();
  const cut = new Set();
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!n.nodeValue || !n.nodeValue.trim()) continue;
    const el = n.parentElement;
    if (!el || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TITLE)$/.test(el.tagName)) continue;
    const i = infoOf(el);
    if (!i.shown) continue;
    range.selectNodeContents(n);
    for (const r of range.getClientRects()) {
      if (r.width < 1 || r.height < 1) continue;
      let box = { l: r.left, r: r.right, t: r.top, b: r.bottom };
      if (i.clip) {
        const c = i.clip.rect;
        // Text cut off sideways by a box that neither scrolls nor ends in an ellipsis.
        if (!i.clip.scrolls && !i.clip.ellipsis && (r.right > c.right + 1 || r.left < c.left - 1) && !cut.has(n)) {
          cut.add(n);
          out.push({ kind: "cut", px: Math.round(Math.max(r.right - c.right, c.left - r.left)), text: n.nodeValue.trim().slice(0, 40), where: describe(n) });
        }
        // Only the part inside the clipping box is drawn.
        box = { l: Math.max(box.l, c.left), r: Math.min(box.r, c.right), t: Math.max(box.t, c.top), b: Math.min(box.b, c.bottom) };
        if (box.r - box.l < 1 || box.b - box.t < 1) continue;
      }
      boxes.push({ ...box, node: n, fixed: i.fixed, scrolls: !!(i.clip && i.clip.scrolls), text: n.nodeValue.trim().slice(0, 40) });
    }
  }

  // 3. Text past the screen edge (not inside a sideways-scrolling box).
  const seenOff = new Set();
  for (const b of boxes) {
    if (b.scrolls) continue;
    if (b.r > W + 1 || b.l < -1) {
      if (seenOff.has(b.node)) continue;
      seenOff.add(b.node);
      out.push({ kind: "offscreen", px: Math.round(b.r > W ? b.r - W : -b.l), text: b.text, where: describe(b.node) });
    }
  }

  // 4. Two different pieces of text drawn over each other. Tight line spacing
  // makes neighbouring lines touch by a few pixels; that is not counted.
  const flow = boxes.filter((b) => !b.fixed).sort((a, b) => a.t - b.t);
  const seenPair = new Set();
  for (let i = 0; i < flow.length; i++) {
    const a = flow[i];
    for (let j = i + 1; j < flow.length && flow[j].t < a.b; j++) {
      const b = flow[j];
      if (a.node === b.node) continue;
      const w = Math.min(a.r, b.r) - Math.max(a.l, b.l);
      const h = Math.min(a.b, b.b) - Math.max(a.t, b.t);
      if (w <= 2 || h <= 0) continue;
      if (h < 0.35 * Math.min(a.b - a.t, b.b - b.t)) continue;
      const key = a.text + "|" + b.text;
      if (seenPair.has(key)) continue;
      seenPair.add(key);
      out.push({ kind: "overlap", px: Math.round(w), text: a.text + "  <>  " + b.text, where: describe(a.node) });
    }
  }
  return out;
}
if (typeof module !== "undefined") module.exports = { findLayoutProblems };
