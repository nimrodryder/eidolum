import React from 'react';
import {
  AbsoluteFill,
  Easing,
  OffthreadVideo,
  Sequence,
  Img,
  interpolate,
  staticFile,
  useCurrentFrame,
} from 'remotion';
import {C, SANS, Grid, Title, EndCard, useFonts} from './Demo';
import {take as ubsTake, takeMeta, Take} from './take';

// Edit of a REAL screen recording of Claude Desktop using the Eidolum MCP server.
// Rules: nothing Claude wrote is cut or changed. The wait while Claude thinks and the tools run is removed (crossfade; the footer says so),
// idle time before the question is trimmed, and the camera zooms/highlights.

export const buildReal = (take: Take, mul = 1) => {
// mul: output frames per 30 fps frame (2 = render at 60 fps). Timing below is in 30 fps units; f may be fractional.
const FPS = 30;
const TITLE = 54; // frames of title card (its animation runs at 2x)
const OUTRO = 96; // frames of end card (its animation runs at 1.6x)
const K = 1600 / take.srcW;
const FRAME = {x: 160, y: 118, w: 1600, h: Math.round(take.srcH * K)};

type Seg = {a: number; b: number; rate: number; badge?: string; xfade?: number; page?: string};
const segs: (Seg & {from: number; len: number})[] = [];
{
  let from = TITLE - 10;
  for (const s of take.segments as Seg[]) {
    const len = Math.round(((s.b - s.a) * FPS) / s.rate);
    segs.push({...s, from, len});
    from += len;
  }
}
const FOOT_END = segs[segs.length - 1].from + segs[segs.length - 1].len;
const total = FOOT_END + OUTRO - 10;

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
// how far the page has been scrolled at source time t (px), for boxes given in page ("doc") coordinates
const scrollAt = (t: number) => {
  const v = take.vscroll;
  if (v) {
    // smooth scroll of a still page: eased moves between keyframes
    if (t <= v[0][0]) return v[0][1];
    for (let i = 0; i < v.length - 1; i++) {
      if (t <= v[i + 1][0]) {
        const p = Easing.inOut(Easing.cubic)((t - v[i][0]) / (v[i + 1][0] - v[i][0]));
        return v[i][1] + (v[i + 1][1] - v[i][1]) * p;
      }
    }
    return v[v.length - 1][1];
  }
  const sc = take.scroll;
  if (!sc) return 0;
  const i = (t - sc.t0) * sc.fps;
  if (i <= 0) return sc.y[0];
  if (i >= sc.y.length - 1) return sc.y[sc.y.length - 1];
  const a = Math.floor(i);
  return sc.y[a] + (sc.y[a + 1] - sc.y[a]) * (i - a);
};

// output frame -> source seconds
const srcTime = (f: number) => {
  const s = segs.find((x) => f >= x.from && f < x.from + x.len) ?? (f < segs[0].from ? segs[0] : segs[segs.length - 1]);
  const local = Math.min(Math.max(f - s.from, 0), s.len);
  return {t: s.a + (local / FPS) * s.rate, rate: s.rate, badge: s.badge};
};

const camera = (t: number) => {
  const k = take.zooms;
  if (t <= k[0].t) return k[0];
  for (let i = 0; i < k.length - 1; i++) {
    if (t >= k[i].t && t <= k[i + 1].t) {
      // move during the first 1.2s after a keyframe change, then hold
      const a = k[i];
      const b = k[i + 1];
      const p2 = interpolate(t, [b.t - Math.min(1.2, b.t - a.t), b.t], [0, 1], {
        ...clamp,
        easing: Easing.inOut(Easing.cubic),
      });
      return {t, fx: a.fx + (b.fx - a.fx) * p2, fy: a.fy + (b.fy - a.fy) * p2, s: a.s + (b.s - a.s) * p2};
    }
  }
  return k[k.length - 1];
};

const Footage: React.FC<{f: number}> = ({f}) => {
  const {t, rate, badge} = srcTime(f);
  const cam = camera(t);
  const {w, h} = FRAME;
  let tx = w / 2 - cam.fx * K * cam.s;
  let ty = h / 2 - cam.fy * K * cam.s;
  tx = Math.min(0, Math.max(w - w * cam.s, tx));
  ty = Math.min(0, Math.max(h - h * cam.s, ty));
  const inO = interpolate(f, [TITLE - 10, TITLE + 8], [0, 1], clamp);
  const outO = interpolate(f, [FOOT_END - 12, FOOT_END + 4], [1, 0], clamp);
  return (
    <AbsoluteFill style={{opacity: Math.min(inO, outO)}}>
      <div
        style={{
          position: 'absolute',
          left: FRAME.x,
          top: FRAME.y,
          width: w,
          height: h,
          borderRadius: 22,
          overflow: 'hidden',
          border: `1px solid ${C.border}`,
          boxShadow: '0 40px 120px rgba(0,0,0,0.6)',
          background: '#fff',
        }}
      >
        <div
          style={{
            position: 'absolute',
            width: w,
            height: take.srcH * K,
            transformOrigin: '0 0',
            transform: `translate(${tx}px, ${ty}px) scale(${cam.s})`,
          }}
        >
          {segs.map((s, i) => (
            // a segment with xfade fades in over the previous one, which keeps playing underneath
            <Sequence
              key={i}
              from={Math.round(s.from * mul)}
              durationInFrames={Math.round((s.len + (segs[i + 1]?.xfade ?? 0)) * mul)}
              layout="none"
            >
              <div
                style={{
                  position: 'absolute',
                  inset: 0,
                  opacity: s.xfade ? interpolate(f, [s.from, s.from + s.xfade], [0, 1], clamp) : 1,
                }}
              >
                {s.page ? (
                  // the finished answer as one still page (stitched from the recording's own frames), scrolled smoothly
                  <div style={{position: 'absolute', inset: 0, background: '#fff'}}>
                    <div style={{position: 'absolute', left: 0, right: 0, top: 80 * K, height: (take.srcH - 80) * K, overflow: 'hidden'}}>
                      <Img
                        src={staticFile(s.page)}
                        style={{position: 'absolute', left: 0, width: w, top: -(scrollAt(t) + 80) * K}}
                      />
                    </div>
                    <Img src={staticFile(s.page.replace('page_', 'bar_top_'))} style={{position: 'absolute', left: 0, top: 0, width: w}} />
                    <Img src={staticFile(s.page.replace('page_', 'bar_bot_'))} style={{position: 'absolute', left: 0, top: 860 * K, width: w}} />
                  </div>
                ) : (
                  <OffthreadVideo
                    src={staticFile(take.file)}
                    startFrom={Math.round(s.a * FPS * mul)}
                    playbackRate={s.rate}
                    muted
                    style={{position: 'absolute', top: 0, left: 0, width: w, height: (w * 9) / 16}}
                  />
                )}
              </div>
            </Sequence>
          ))}
          {(take.blurs ?? []).map((b, i) =>
            t >= b.a && t < b.b ? (
              <div
                key={'b' + i}
                style={{
                  position: 'absolute',
                  left: b.x * K,
                  top: b.y * K,
                  width: b.w * K,
                  height: b.h * K,
                  backdropFilter: 'blur(12px)',
                  background: 'rgba(250,250,250,0.88)',
                  borderRadius: 6,
                }}
              />
            ) : null,
          )}
          {take.highlights.map((hl, i) => {
            const o = Math.min(
              interpolate(t, [hl.a, hl.a + 0.4], [0, 1], clamp),
              interpolate(t, [hl.b - 0.3, hl.b], [1, 0], clamp),
            );
            if (o <= 0) return null;
            const pad = 4;
            return (
              <div
                key={i}
                style={{
                  position: 'absolute',
                  left: hl.x * K - pad,
                  top: (hl.y - (hl.doc ? scrollAt(t) : 0)) * K - pad,
                  width: hl.w * K + pad * 2,
                  height: hl.h * K + pad * 2,
                  border: `${3 / cam.s}px solid ${C.gold}`,
                  borderRadius: 8 / cam.s,
                  background: 'rgba(212,168,67,0.10)',
                  boxShadow: `0 0 ${18 / cam.s}px rgba(212,168,67,0.55)`,
                  opacity: o,
                }}
              />
            );
          })}
        </div>
        {badge ? (
          <div
            style={{
              position: 'absolute',
              right: 22,
              bottom: 20,
              fontFamily: SANS,
              fontSize: 24,
              fontWeight: 600,
              color: C.cream,
              background: 'rgba(13,15,19,0.85)',
              padding: '8px 18px',
              borderRadius: 999,
            }}
          >
            {badge ?? `⏩ ${rate}× speed`}
          </div>
        ) : null}
      </div>
      <div
        style={{
          position: 'absolute',
          bottom: 22,
          left: 0,
          right: 0,
          textAlign: 'center',
          fontFamily: SANS,
          fontSize: 19,
          color: C.muted,
        }}
      >
        {take.footer}
      </div>
    </AbsoluteFill>
  );
};

const Caption: React.FC<{f: number}> = ({f}) => {
  if (f < TITLE || f >= FOOT_END) return null;
  const {t} = srcTime(f);
  const cur = take.captions.find((c) => t >= c.a && t < c.b);
  if (!cur) return null;
  const o = Math.min(
    interpolate(t, [cur.a, cur.a + 0.35], [0, 1], clamp),
    interpolate(t, [cur.b - 0.3, cur.b], [1, 0], clamp),
  );
  return (
    <div style={{position: 'absolute', top: 30, left: 0, right: 0, display: 'flex', justifyContent: 'center', opacity: o}}>
      <div
        style={{
          fontFamily: SANS,
          fontSize: 30,
          fontWeight: 600,
          color: C.bg,
          background: C.gold,
          padding: '10px 30px 10px 12px',
          borderRadius: 999,
          display: 'flex',
          alignItems: 'center',
          gap: 16,
        }}
      >
        <span
          style={{
            width: 40,
            height: 40,
            borderRadius: 20,
            background: C.bg,
            color: C.gold,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 22,
          }}
        >
          {cur.num}
        </span>
        {cur.text}
      </div>
    </div>
  );
};

  const Comp: React.FC = () => {
  useFonts();
  const f = useCurrentFrame() / mul;
  return (
    <AbsoluteFill>
      <Grid />
      {f < TITLE ? <Title f={f * 2} end={TITLE * 2} /> : null}
      <Footage f={f} />
      <Caption f={f} />
      <EndCard f={FOOT_END - 6 + (f - FOOT_END + 6) * 1.6} start={FOOT_END - 6} />
    </AbsoluteFill>
  );
};
  return {Comp, total: Math.round(total * mul), fps: FPS * mul};
};

const ubs = buildReal(ubsTake);
export const RealDemo = ubs.Comp;
export const REAL_TOTAL = ubs.total;
const meta = buildReal(takeMeta, 2);
export const RealDemoMeta = meta.Comp;
export const REAL_META_TOTAL = meta.total;
export const REAL_META_FPS = meta.fps;
