import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill,
  Easing,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
  delayRender,
  continueRender,
} from 'remotion';
import '@fontsource/sora/400.css';
import '@fontsource/sora/600.css';
import '@fontsource/sora/700.css';
import '@fontsource/instrument-serif/400.css';
import '@fontsource/jetbrains-mono/400.css';

// Real output of the Eidolum MCP tools, pulled 2026-12-09 from api.eidolum.com.
// eidolum_ticker_calls(NVDA) and eidolum_get_forecaster(6 = UBS).

export const C = {
  bg: '#0d0f13',
  panel: '#14161b',
  panel2: '#1a1d23',
  border: '#272b33',
  gold: '#D4A843',
  goldDim: 'rgba(212,168,67,0.14)',
  cream: '#F1ECDF',
  text: '#E6E2D8',
  muted: '#8d939c',
  green: '#22c55e',
  red: '#ef4444',
};
export const SANS = 'Sora, sans-serif';
export const SERIF = '"Instrument Serif", Georgia, serif';
export const MONO = '"JetBrains Mono", monospace';

// ---------- timeline (frames @30fps) ----------
const T = {
  titleEnd: 105,
  winIn: 95,
  q1Type: 125,
  q1Send: 205,
  tool1: 215,
  tool1Done: 275,
  a1: 285,
  q2Type: 550,
  q2Send: 605,
  scroll: 605,
  tool2: 615,
  tool2Done: 670,
  a2: 680,
  endIn: 990,
};
export const TOTAL = 1150;

const Q1 = "Who's actually been right about NVDA? Use Eidolum.";
const Q2 = 'Is UBS any good overall?';

const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const fade = (f: number, start: number, dur = 12) => interpolate(f, [start, start + dur], [0, 1], clamp);
const rise = (f: number, start: number, dur = 14) =>
  interpolate(f, [start, start + dur], [14, 0], {...clamp, easing: Easing.out(Easing.cubic)});
const typed = (text: string, f: number, start: number, cpf = 0.75) =>
  text.slice(0, Math.max(0, Math.floor((f - start) * cpf)));
const streamWords = (text: string, f: number, start: number, wpf = 0.55) => {
  const words = text.split(' ');
  const n = Math.max(0, Math.floor((f - start) * wpf));
  return words.slice(0, n).join(' ');
};

export const useFonts = () => {
  const [handle] = useState(() => delayRender('fonts'));
  useEffect(() => {
    Promise.all([
      document.fonts.load('400 32px Sora'),
      document.fonts.load('600 32px Sora'),
      document.fonts.load('700 32px Sora'),
      document.fonts.load('400 32px "Instrument Serif"'),
      document.fonts.load('400 32px "JetBrains Mono"'),
    ]).then(() => document.fonts.ready).then(() => continueRender(handle));
  }, [handle]);
};

// ---------- pieces ----------
export const Logo: React.FC<{size: number}> = ({size}) => (
  <svg width={size} height={size} viewBox="0 0 48 48">
    <circle cx="24" cy="24" r="20" fill="none" stroke={C.gold} strokeWidth="1.5" />
    <g transform="translate(9.5, 8.5) scale(0.72)" stroke={C.gold} strokeWidth="3.5" strokeLinecap="round">
      <line x1="5" y1="6" x2="5" y2="42" />
      <line x1="5" y1="6" x2="26" y2="6" />
      <line x1="5" y1="24" x2="20" y2="24" />
      <line x1="5" y1="42" x2="26" y2="42" />
    </g>
    <g fill={C.gold}>
      <circle cx={9.5 + 30 * 0.72} cy={8.5 + 6 * 0.72} r="1.3" />
      <circle cx={9.5 + 24 * 0.72} cy={8.5 + 24 * 0.72} r="1.3" />
      <circle cx={9.5 + 30 * 0.72} cy={8.5 + 42 * 0.72} r="1.3" />
    </g>
  </svg>
);

export const Grid: React.FC = () => (
  <AbsoluteFill
    style={{
      backgroundColor: C.bg,
      backgroundImage:
        'linear-gradient(rgba(255,255,255,0.025) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px)',
      backgroundSize: '60px 60px',
    }}
  />
);

const Spinner: React.FC<{f: number}> = ({f}) => (
  <div
    style={{
      width: 22,
      height: 22,
      borderRadius: 11,
      border: `3px solid ${C.border}`,
      borderTopColor: C.gold,
      transform: `rotate(${f * 14}deg)`,
    }}
  />
);

const Check: React.FC<{s: number}> = ({s}) => (
  <div
    style={{
      width: 24,
      height: 24,
      borderRadius: 12,
      background: C.green,
      color: '#0d0f13',
      fontSize: 16,
      fontWeight: 700,
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      transform: `scale(${s})`,
    }}
  >
    ✓
  </div>
);

const ToolChip: React.FC<{f: number; start: number; done: number; name: string; args: string; result: string}> = ({
  f,
  start,
  done,
  name,
  args,
  result,
}) => {
  const {fps} = useVideoConfig();
  if (f < start) return <div style={{height: 64}} />;
  const s = spring({frame: f - done, fps, config: {damping: 12}});
  return (
    <div style={{opacity: fade(f, start), transform: `translateY(${rise(f, start)}px)`, height: 64}}>
      <div
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 16,
          padding: '12px 22px',
          borderRadius: 14,
          background: C.panel2,
          border: `1px solid ${f >= done ? 'rgba(34,197,94,0.35)' : C.border}`,
        }}
      >
        <Logo size={30} />
        <span style={{fontFamily: SANS, fontSize: 24, color: C.cream, fontWeight: 600}}>eidolum</span>
        <span style={{fontFamily: MONO, fontSize: 22, color: C.gold}}>{name}</span>
        <span style={{fontFamily: MONO, fontSize: 22, color: C.muted}}>{args}</span>
        <span style={{width: 8}} />
        {f < done ? <Spinner f={f} /> : <Check s={s} />}
        {f >= done ? (
          <span style={{fontFamily: SANS, fontSize: 21, color: C.muted, opacity: fade(f, done, 8)}}>{result}</span>
        ) : null}
      </div>
    </div>
  );
};

const UserBubble: React.FC<{f: number; start: number; text: string}> = ({f, start, text}) => {
  const {fps} = useVideoConfig();
  if (f < start) return <div style={{height: 76}} />;
  const s = spring({frame: f - start, fps, config: {damping: 14}});
  return (
    <div style={{display: 'flex', justifyContent: 'flex-end', height: 76}}>
      <div
        style={{
          transform: `scale(${0.9 + 0.1 * s})`,
          transformOrigin: 'right center',
          opacity: s,
          background: C.goldDim,
          border: '1px solid rgba(212,168,67,0.35)',
          color: C.cream,
          fontFamily: SANS,
          fontSize: 28,
          padding: '16px 26px',
          borderRadius: 22,
          borderBottomRightRadius: 6,
        }}
      >
        {text}
      </div>
    </div>
  );
};

const LinkChip: React.FC<{f: number; start: number; url: string}> = ({f, start, url}) => (
  <div
    style={{
      opacity: fade(f, start),
      transform: `translateY(${rise(f, start)}px)`,
      display: 'inline-flex',
      alignItems: 'center',
      gap: 10,
      fontFamily: SANS,
      fontSize: 22,
      color: C.gold,
      padding: '10px 18px',
      borderRadius: 999,
      border: '1px solid rgba(212,168,67,0.45)',
    }}
  >
    {url} <span style={{fontSize: 20}}>↗</span>
  </div>
);

const Para: React.FC<{f: number; start: number; text: string; size?: number; color?: string}> = ({
  f,
  start,
  text,
  size = 28,
  color = C.text,
}) => (
  <div style={{fontFamily: SANS, fontSize: size, color, lineHeight: 1.45, minHeight: size * 1.45}}>
    {f >= start ? streamWords(text, f, start) : ''}
  </div>
);

const Pill: React.FC<{f: number; start: number; big: string; small: string; color?: string}> = ({
  f,
  start,
  big,
  small,
  color = C.cream,
}) => (
  <div
    style={{
      opacity: fade(f, start),
      transform: `translateY(${rise(f, start)}px)`,
      display: 'flex',
      alignItems: 'baseline',
      gap: 10,
      padding: '12px 20px',
      borderRadius: 14,
      background: C.panel2,
      border: `1px solid ${C.border}`,
    }}
  >
    <span style={{fontFamily: SANS, fontWeight: 700, fontSize: 30, color}}>{big}</span>
    <span style={{fontFamily: SANS, fontSize: 22, color: C.muted}}>{small}</span>
  </div>
);

const Dots: React.FC<{n: number; f: number; start: number}> = ({n, f, start}) => (
  <div style={{display: 'flex', gap: 8}}>
    {Array.from({length: n}).map((_, i) => (
      <div
        key={i}
        style={{
          width: 18,
          height: 18,
          borderRadius: 9,
          background: C.green,
          transform: `scale(${interpolate(f, [start + i * 3, start + i * 3 + 8], [0, 1], {
            ...clamp,
            easing: Easing.out(Easing.back(2)),
          })})`,
        }}
      />
    ))}
  </div>
);

const Row: React.FC<{f: number; start: number; name: string; n: number; label: string}> = ({f, start, name, n, label}) => (
  <div
    style={{
      opacity: fade(f, start),
      transform: `translateY(${rise(f, start)}px)`,
      display: 'flex',
      alignItems: 'center',
      gap: 22,
      height: 46,
    }}
  >
    <span style={{fontFamily: SANS, fontSize: 26, color: C.cream, width: 200, fontWeight: 600}}>{name}</span>
    <Dots n={n} f={f} start={start + 4} />
    <span style={{fontFamily: SANS, fontSize: 24, color: C.muted}}>{label}</span>
  </div>
);

const StatCard: React.FC<{f: number; start: number; big: string; color: string; line1: string; line2: string}> = ({
  f,
  start,
  big,
  color,
  line1,
  line2,
}) => {
  const {fps} = useVideoConfig();
  const s = spring({frame: f - start, fps, config: {damping: 14}});
  return (
    <div
      style={{
        flex: 1,
        opacity: f < start ? 0 : s,
        transform: `translateY(${(1 - s) * 24}px)`,
        background: C.panel2,
        border: `1px solid ${C.border}`,
        borderRadius: 18,
        padding: '22px 24px',
      }}
    >
      <div style={{fontFamily: SANS, fontWeight: 700, fontSize: 46, color}}>{big}</div>
      <div style={{fontFamily: SANS, fontSize: 21, color: C.text, marginTop: 8, lineHeight: 1.35}}>{line1}</div>
      <div style={{fontFamily: SANS, fontSize: 19, color: C.muted, marginTop: 4, lineHeight: 1.35}}>{line2}</div>
    </div>
  );
};

const Assistant: React.FC<{children: React.ReactNode}> = ({children}) => (
  <div style={{display: 'flex', flexDirection: 'column', gap: 16}}>{children}</div>
);

// ---------- exchanges ----------
const EmptyState: React.FC<{f: number}> = ({f}) => {
  const o = interpolate(f, [T.winIn + 10, T.winIn + 25, T.q1Send - 6, T.q1Send], [0, 1, 1, 0], clamp);
  if (o <= 0) return null;
  return (
    <div
      style={{
        position: 'absolute',
        top: 150,
        left: 0,
        right: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        opacity: o,
      }}
    >
      <Logo size={84} />
      <div style={{fontFamily: SERIF, fontSize: 60, color: C.cream, marginTop: 18}}>Who should you actually listen to?</div>
      <div style={{fontFamily: SANS, fontSize: 26, color: C.muted, marginTop: 10}}>
        Ask about any analyst, YouTuber, X account or ticker.
      </div>
    </div>
  );
};

const EX1_H = 650;

const Exchange1: React.FC<{f: number}> = ({f}) => {
  const a = T.a1;
  return (
    <div style={{height: EX1_H, display: 'flex', flexDirection: 'column', gap: 22}}>
      <UserBubble f={f} start={T.q1Send} text={Q1} />
      <ToolChip
        f={f}
        start={T.tool1}
        done={T.tool1Done}
        name="ticker_calls"
        args='{ ticker: "NVDA" }'
        result="1,525 calls found"
      />
      {f >= a ? (
        <Assistant>
          <Para f={f} start={a} text="Eidolum tracks every public call on NVDA and checks it against what the stock did." />
          <div style={{display: 'flex', gap: 14}}>
            <Pill f={f} start={a + 30} big="1,525" small="calls tracked" />
            <Pill f={f} start={a + 36} big="73%" small="said up" color={C.green} />
            <Pill f={f} start={a + 42} big="384" small="still open" color={C.gold} />
          </div>
          <div style={{fontFamily: SANS, fontSize: 22, color: C.gold, letterSpacing: 2, marginTop: 6, opacity: fade(f, a + 55)}}>
            BEST RECORD ON NVDA
          </div>
          <div>
            <Row f={f} start={a + 62} name="UBS" n={4} label="4 of 4 right" />
            <Row f={f} start={a + 72} name="RBC Capital" n={4} label="4 of 4 right" />
            <Row f={f} start={a + 82} name="Jefferies" n={3} label="3 of 3 right" />
          </div>
          <Para
            f={f}
            start={a + 100}
            size={24}
            color={C.muted}
            text="Small samples, so it's worth checking their record on every stock."
          />
          <div>
            <LinkChip f={f} start={a + 125} url="eidolum.com/asset/NVDA" />
          </div>
        </Assistant>
      ) : null}
    </div>
  );
};

const Exchange2: React.FC<{f: number}> = ({f}) => {
  const a = T.a2;
  return (
    <div style={{display: 'flex', flexDirection: 'column', gap: 22}}>
      <UserBubble f={f} start={T.q2Send} text={Q2} />
      <ToolChip
        f={f}
        start={T.tool2}
        done={T.tool2Done}
        name="get_forecaster"
        args='{ forecaster: "UBS" }'
        result="9,095 scored calls since 2012"
      />
      {f >= a ? (
        <Assistant>
          <Para f={f} start={a} text="Not really. UBS is 4 for 4 on NVDA, but across all stocks it is close to a coin flip:" />
          <div style={{display: 'flex', gap: 18}}>
            <StatCard f={f} start={a + 40} big="49.3%" color={C.cream} line1="accuracy" line2="9,095 scored calls since 2012" />
            <StatCard
              f={f}
              start={a + 52}
              big="−0.86%"
              color={C.red}
              line1="vs the S&P 500"
              line2="avg. up call, 13 weeks, last 2 yrs"
            />
            <StatCard
              f={f}
              start={a + 64}
              big="50.4%"
              color={C.cream}
              line1="right on direction"
              line2="last 2 yrs · always “up” got 54.9%"
            />
          </div>
          <Para
            f={f}
            start={a + 85}
            size={24}
            color={C.muted}
            text="A hot streak on one stock can hide an average record. Eidolum shows both, with the evidence."
          />
          <div style={{display: 'flex', gap: 14, alignItems: 'center'}}>
            <LinkChip f={f} start={a + 125} url="eidolum.com/forecaster/6" />
          </div>
        </Assistant>
      ) : null}
    </div>
  );
};

// ---------- scenes ----------
export const Title: React.FC<{f: number; end?: number}> = ({f, end = T.titleEnd}) => {
  const fps = 30; // f is always in 30 fps units (the real-demo edits may render at 60 fps)
  const s = spring({frame: f - 5, fps, config: {damping: 16}});
  const out = interpolate(f, [end - 18, end], [1, 0], clamp);
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center', opacity: out}}>
      <div style={{transform: `scale(${0.85 + 0.15 * s})`, opacity: s}}>
        <Logo size={120} />
      </div>
      <div
        style={{
          fontFamily: SERIF,
          fontSize: 128,
          color: C.gold,
          letterSpacing: 18,
          marginTop: 18,
          opacity: fade(f, 14, 16),
        }}
      >
        EIDOLUM
      </div>
      <div
        style={{
          fontFamily: SANS,
          fontSize: 34,
          color: C.cream,
          marginTop: 6,
          opacity: fade(f, 32, 14),
          transform: `translateY(${rise(f, 32)}px)`,
        }}
      >
        Ask your AI assistant who's actually been right.
      </div>
      <div style={{fontFamily: MONO, fontSize: 26, color: C.muted, marginTop: 26, opacity: fade(f, 48, 14)}}>
        MCP server · Claude Desktop · Claude Code · Cursor
      </div>
    </AbsoluteFill>
  );
};

const Caption: React.FC<{f: number}> = ({f}) => {
  const steps: [number, number, string, string][] = [
    [T.q1Type, T.tool1, '1', 'Ask in plain English'],
    [T.tool1, T.a1, '2', 'Your assistant calls Eidolum'],
    [T.a1, T.q2Type, '3', 'It answers with scored track records'],
    [T.q2Type, T.a2, '4', 'Dig deeper on anyone'],
    [T.a2, T.endIn, '✓', 'Every number links back to eidolum.com'],
  ];
  const cur = steps.find(([s, e]) => f >= s && f < e);
  if (!cur) return null;
  const [s, e, num, label] = cur;
  const o = Math.min(fade(f, s, 10), interpolate(f, [e - 8, e], [1, 0], clamp));
  return (
    <div
      style={{
        position: 'absolute',
        top: 34,
        left: 0,
        right: 0,
        display: 'flex',
        justifyContent: 'center',
        opacity: o,
      }}
    >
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
          {num}
        </span>
        {label}
      </div>
    </div>
  );
};

const ChatWindow: React.FC<{f: number}> = ({f}) => {
  const {fps} = useVideoConfig();
  const s = spring({frame: f - T.winIn, fps, config: {damping: 18}});
  const out = interpolate(f, [T.endIn - 15, T.endIn + 5], [1, 0], clamp);
  const scroll = interpolate(f, [T.scroll, T.scroll + 22], [0, EX1_H + 30], {
    ...clamp,
    easing: Easing.inOut(Easing.cubic),
  });
  const typingQ1 = f >= T.q1Type && f < T.q1Send;
  const typingQ2 = f >= T.q2Type && f < T.q2Send;
  const inputText = typingQ1 ? typed(Q1, f, T.q1Type) : typingQ2 ? typed(Q2, f, T.q2Type, 0.6) : '';
  const caret = Math.floor(f / 15) % 2 === 0 && (typingQ1 || typingQ2);
  return (
    <AbsoluteFill style={{opacity: Math.min(s, out)}}>
      <div
        style={{
          position: 'absolute',
          left: 260,
          top: 115,
          width: 1400,
          height: 925,
          transform: `translateY(${(1 - s) * 40}px)`,
          background: C.panel,
          border: `1px solid ${C.border}`,
          borderRadius: 26,
          overflow: 'hidden',
          boxShadow: '0 40px 120px rgba(0,0,0,0.55)',
        }}
      >
        {/* header */}
        <div
          style={{
            height: 62,
            borderBottom: `1px solid ${C.border}`,
            display: 'flex',
            alignItems: 'center',
            padding: '0 26px',
            gap: 10,
          }}
        >
          {['#3a3d44', '#3a3d44', '#3a3d44'].map((c, i) => (
            <div key={i} style={{width: 14, height: 14, borderRadius: 7, background: c}} />
          ))}
          <div style={{flex: 1}} />
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 10,
              fontFamily: SANS,
              fontSize: 20,
              color: C.muted,
            }}
          >
            <div style={{width: 10, height: 10, borderRadius: 5, background: C.green}} />
            Connected tool: eidolum
          </div>
        </div>
        {/* messages */}
        <div style={{position: 'absolute', top: 62, left: 0, right: 0, bottom: 112, overflow: 'hidden'}}>
          <div style={{position: 'absolute', top: 36, left: 64, right: 64, transform: `translateY(${-scroll}px)`}}>
            <EmptyState f={f} />
            <Exchange1 f={f} />
            <div style={{height: 30}} />
            <Exchange2 f={f} />
          </div>
        </div>
        {/* input */}
        <div style={{position: 'absolute', left: 40, right: 40, bottom: 24, height: 72}}>
          <div
            style={{
              height: '100%',
              borderRadius: 18,
              background: C.panel2,
              border: `1px solid ${typingQ1 || typingQ2 ? 'rgba(212,168,67,0.5)' : C.border}`,
              display: 'flex',
              alignItems: 'center',
              padding: '0 26px',
              fontFamily: SANS,
              fontSize: 27,
              color: inputText ? C.cream : C.muted,
            }}
          >
            {inputText || 'Ask anything…'}
            <span style={{opacity: caret ? 1 : 0, color: C.gold, marginLeft: 2}}>|</span>
            <div style={{flex: 1}} />
            <div
              style={{
                width: 44,
                height: 44,
                borderRadius: 12,
                background: inputText ? C.gold : C.border,
                color: C.bg,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                fontSize: 24,
                fontWeight: 700,
              }}
            >
              ↑
            </div>
          </div>
        </div>
      </div>
      <div
        style={{
          position: 'absolute',
          bottom: 10,
          left: 0,
          right: 0,
          textAlign: 'center',
          fontFamily: SANS,
          fontSize: 18,
          color: C.muted,
        }}
      >
        Real data from the Eidolum MCP server, 9 Dec 2026. Not investment advice.
      </div>
    </AbsoluteFill>
  );
};

export const EndCard: React.FC<{f: number; start?: number}> = ({f, start = T.endIn}) => {
  const fps = 30; // f is always in 30 fps units (the real-demo edits may render at 60 fps)
  const s = spring({frame: f - start, fps, config: {damping: 16}});
  if (f < start) return null;
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center', opacity: s}}>
      <div style={{display: 'flex', alignItems: 'center', gap: 26, transform: `scale(${0.92 + 0.08 * s})`}}>
        <Logo size={96} />
        <div style={{fontFamily: SERIF, fontSize: 96, color: C.gold, letterSpacing: 12}}>EIDOLUM</div>
      </div>
      <div style={{fontFamily: SANS, fontSize: 36, color: C.cream, marginTop: 16, opacity: fade(f, start + 12)}}>
        Track records for your AI assistant
      </div>
      <div
        style={{
          fontFamily: SANS,
          fontSize: 26,
          color: C.muted,
          marginTop: 12,
          opacity: fade(f, start + 20),
        }}
      >
        Free · read-only · no API key · runs on your machine
      </div>
      <div
        style={{
          marginTop: 44,
          fontFamily: MONO,
          fontSize: 24,
          color: C.cream,
          background: C.panel2,
          border: `1px solid ${C.border}`,
          borderRadius: 14,
          padding: '20px 30px',
          opacity: fade(f, start + 30),
          transform: `translateY(${rise(f, start + 30)}px)`,
        }}
      >
        <span style={{color: C.gold}}>uvx</span> --from "git+https://github.com/nimrodryder/eidolum#subdirectory=mcp"
        eidolum-mcp
      </div>
      <div
        style={{
          marginTop: 40,
          fontFamily: SANS,
          fontSize: 30,
          color: C.gold,
          opacity: fade(f, start + 42),
        }}
      >
        eidolum.com
      </div>
    </AbsoluteFill>
  );
};

export const Demo: React.FC = () => {
  useFonts();
  const f = useCurrentFrame();
  return (
    <AbsoluteFill>
      <Grid />
      {f < T.titleEnd ? <Title f={f} /> : null}
      {f >= T.winIn && f < T.endIn + 10 ? <ChatWindow f={f} /> : null}
      {f >= T.winIn && f < T.endIn ? <Caption f={f} /> : null}
      <EndCard f={f} />
    </AbsoluteFill>
  );
};
