// Timings for the real recording (OBS, Claude Desktop window, 10 Dec 2026).
// Times are seconds in the source video; positions are source pixels (1920 x 1008 visible window).
// doc: y is in page coordinates (screen y + how far the page was scrolled), so the box follows the scroll
export type Box = {a: number; b: number; x: number; y: number; w: number; h: number; doc?: boolean};
export type Take = {
  file: string;
  srcW: number;
  srcH: number;
  footer: string;
  // page: show a still image of the finished page instead of the video (scrolled by vscroll)
  segments: {a: number; b: number; rate: number; xfade?: number; badge?: string; page?: string}[];
  zooms: {t: number; fx: number; fy: number; s: number}[];
  blurs?: Box[];
  highlights: Box[];
  captions: {a: number; b: number; num: string; text: string}[];
  scroll?: {t0: number; fps: number; y: number[]};
  // [source second, px scrolled] keyframes with eased moves between them; used by page segments and doc boxes
  vscroll?: [number, number][];
};
export const take: Take = {
  file: 'take.mp4',
  srcW: 1920,
  srcH: 1008,
  footer:
    'Real screen recording of Claude Desktop with the Eidolum MCP server, 10 Dec 2026. Waiting time removed; nothing Claude wrote is cut or changed.',
  // ~16 s of footage: paste + send, the answer (with its Used Eidolum line), the link.
  segments: [
    {a: 26.6, b: 29.4, rate: 1}, // paste the question, send
    // the ~30 s while Claude thinks and calls the tools is removed: crossfade straight to the answer
    {a: 59.6, b: 66.4, rate: 1, xfade: 14}, // the answer arrives; key lines highlighted
    {a: 66.4, b: 68.0, rate: 2}, // idle
    {a: 68.0, b: 72.6, rate: 1}, // scroll to the profile link
  ],
  zooms: [
    {t: 26.6, fx: 812, fy: 560, s: 1.5},
    {t: 27.9, fx: 812, fy: 560, s: 1.5},
    {t: 29.4, fx: 930, fy: 470, s: 1.12},
    {t: 59.6, fx: 930, fy: 470, s: 1.12},
    {t: 61.6, fx: 930, fy: 470, s: 1.12},
    {t: 62.6, fx: 945, fy: 520, s: 1.3},
    {t: 68.0, fx: 945, fy: 520, s: 1.3},
    {t: 69.3, fx: 960, fy: 504, s: 1.0},
    {t: 69.6, fx: 960, fy: 504, s: 1.0},
    {t: 70.6, fx: 860, fy: 590, s: 1.35},
    {t: 72.6, fx: 860, fy: 590, s: 1.35},
  ],
  // hide Claude Desktop's running timer and the computer's name next to the running tool
  // (boxes measured from the recording every 1/8 s)
  blurs: [
    {a: 37.875, b: 39.125, x: 530, y: 290, w: 300, h: 48},
    {a: 38.875, b: 39.250, x: 530, y: 290, w: 660, h: 48},
    {a: 39.000, b: 39.375, x: 690, y: 290, w: 500, h: 48},
    {a: 39.125, b: 39.500, x: 690, y: 290, w: 520, h: 48},
    {a: 39.250, b: 40.000, x: 880, y: 290, w: 330, h: 48},
    {a: 39.750, b: 41.000, x: 874, y: 290, w: 325, h: 48},
    {a: 40.750, b: 43.750, x: 873, y: 290, w: 326, h: 48},
    {a: 43.500, b: 43.875, x: 824, y: 290, w: 326, h: 48},
    {a: 43.625, b: 45.000, x: 798, y: 290, w: 326, h: 48},
    {a: 44.750, b: 45.750, x: 800, y: 290, w: 339, h: 48},
    {a: 45.500, b: 45.875, x: 556, y: 290, w: 339, h: 48},
    {a: 45.625, b: 50.000, x: 484, y: 290, w: 339, h: 48},
    {a: 49.750, b: 50.125, x: 808, y: 290, w: 339, h: 48},
    {a: 49.875, b: 55.000, x: 826, y: 290, w: 339, h: 48},
    {a: 54.750, b: 55.250, x: 825, y: 290, w: 340, h: 48},
    {a: 55.000, b: 55.375, x: 538, y: 290, w: 340, h: 48},
    {a: 55.125, b: 57.125, x: 535, y: 290, w: 340, h: 48},
    {a: 56.875, b: 57.250, x: 541, y: 290, w: 340, h: 48},
    {a: 57.000, b: 59.500, x: 548, y: 290, w: 340, h: 48},
    {a: 59.250, b: 59.500, x: 615, y: 290, w: 300, h: 48},
  ] as Box[],
  highlights: [
    {a: 59.9, b: 61.8, x: 300, y: 292, w: 200, h: 36}, // Used Eidolum
    {a: 62.4, b: 63.8, x: 362, y: 422, w: 1162, h: 78},
    {a: 63.8, b: 65.1, x: 362, y: 504, w: 1150, h: 78},
    {a: 65.1, b: 66.4, x: 362, y: 587, w: 1165, h: 78},
    {a: 70.5, b: 72.6, x: 302, y: 638, w: 410, h: 44},
  ] as Box[],
  captions: [
    {a: 26.6, b: 29.4, num: '1', text: 'Ask in plain English'},
    {a: 59.6, b: 61.8, num: '2', text: 'Claude looks it up with the Eidolum tools'},
    {a: 61.8, b: 66.4, num: '3', text: "It answers from Eidolum's scored track record"},
    {a: 68.0, b: 72.6, num: '✓', text: 'With a link to the evidence on eidolum.com'},
  ],
};

// Second take: "UBS analyst Stephen Ju says buy META. Using Eidolum, should I trust him? Keep it short."
// The scorecard card renders inside Claude Desktop. The answer was complete when it was scrolled by hand, and the hand scroll
// at 30 fps looked jerky, so the finished page is shown as one still image stitched from the recording's own frames
// (scripts/stitch_page.py) and scrolled smoothly; rendered at 60 fps.
export const takeMeta: Take = {
  // 2x Lanczos upscales (+ light sharpening) of the recording and the stitched page, so zoomed-in text stays crisp
  file: 'take_meta_2x.mp4',
  srcW: 1920,
  srcH: 1008,
  footer:
    'Real screen recording of Claude Desktop with the Eidolum MCP server, 10 Dec 2026. Waiting time removed and scrolling smoothed; nothing Claude wrote is cut or changed.',
  segments: [
    {a: 14.2, b: 17.0, rate: 1}, // paste the question, send
    // the wait while Claude thinks and calls the tools is removed: crossfade straight to the scorecard
    {a: 31.2, b: 47.9, rate: 1, xfade: 14, page: 'page_meta_2x.png'},
  ],
  // The camera tours the finished answer at its own steady pace: 1.1 s moves, then it holds on each key point
  // (1.6 s per highlighted line). Page scroll and camera move together on the same easing.
  vscroll: [
    [31.2, 0],
    [31.5, 0],
    [32.6, 129], // stop 1: card, "On META"
    [35.0, 129],
    [36.1, 646], // stop 2: "All stocks" and the S&P tile
    [39.3, 646],
    [40.4, 1190], // stop 3: the answer, "Lately" and "Overall"
    [43.6, 1190],
    [44.7, 1474], // stop 4: bottom line and the link
    [47.9, 1474],
  ],
  zooms: [
    {t: 14.2, fx: 920, fy: 560, s: 1.2},
    {t: 17.0, fx: 920, fy: 560, s: 1.2},
    {t: 31.2, fx: 920, fy: 560, s: 1.2},
    {t: 31.5, fx: 920, fy: 560, s: 1.2},
    {t: 32.6, fx: 800, fy: 466, s: 1.85},
    {t: 35.0, fx: 800, fy: 466, s: 1.85},
    {t: 36.1, fx: 800, fy: 466, s: 1.85},
    {t: 39.3, fx: 800, fy: 466, s: 1.85},
    {t: 40.4, fx: 922, fy: 466, s: 1.5},
    {t: 43.6, fx: 922, fy: 466, s: 1.5},
    {t: 44.7, fx: 922, fy: 466, s: 1.5},
    {t: 47.9, fx: 922, fy: 466, s: 1.5},
  ],
  // hide the user's first name in the greeting
  blurs: [{a: 0, b: 16.55, x: 1076, y: 520, w: 206, h: 72}],
  highlights: [
    {a: 32.8, b: 34.9, x: 314, y: 614, w: 976, h: 106, doc: true}, // On META 68.6% on 35 calls
    {a: 36.2, b: 37.7, x: 314, y: 950, w: 976, h: 104, doc: true}, // All stocks 49.2% on 318
    {a: 37.7, b: 39.2, x: 322, y: 1078, w: 474, h: 158, doc: true}, // up calls vs S&P -6.8%
    {a: 40.5, b: 42.0, x: 350, y: 1522, w: 1180, h: 80, doc: true}, // Lately: last 4 wrong
    {a: 42.0, b: 43.5, x: 350, y: 1606, w: 1180, h: 116, doc: true}, // Overall
    {a: 44.8, b: 46.3, x: 296, y: 1804, w: 1250, h: 78, doc: true}, // Bottom line
    {a: 46.3, b: 47.9, x: 296, y: 1994, w: 290, h: 42, doc: true}, // Full record on Eidolum
  ],
  captions: [
    {a: 14.2, b: 17.0, num: '1', text: 'Ask about a real analyst call'},
    {a: 31.2, b: 36.1, num: '2', text: "Eidolum's scorecard shows up in the chat"},
    {a: 36.1, b: 39.3, num: '3', text: 'Strong on META, weaker on everything else'},
    {a: 39.3, b: 44.7, num: '4', text: 'Claude answers from the checked record'},
    {a: 44.7, b: 47.9, num: '✓', text: 'With a link to the evidence on eidolum.com'},
  ],
};
