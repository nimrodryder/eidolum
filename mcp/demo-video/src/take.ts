// Timings for the real recording (OBS, Claude Desktop window, 10 Dec 2026).
// Times are seconds in the source video; positions are source pixels (1920 x 1008 visible window).
type Box = {a: number; b: number; x: number; y: number; w: number; h: number};
export const take = {
  file: 'take.mp4',
  srcW: 1920,
  srcH: 1008,
  footer:
    'Real screen recording of Claude Desktop with the Eidolum MCP server, 10 Dec 2026. Waiting time cut; nothing Claude wrote is cut or changed.',
  // ~20 s of footage: paste + send, two glimpses of the tools running, the answer, the link.
  segments: [
    {a: 26.6, b: 29.3, rate: 1}, // paste the question, send
    {a: 40.6, b: 42.4, rate: 1}, // "Using Eidolum: search forecasters"
    {a: 50.6, b: 52.2, rate: 1}, // "Using Eidolum: get forecaster"
    {a: 58.8, b: 66.4, rate: 1}, // the answer arrives; key lines highlighted
    {a: 68.0, b: 72.6, rate: 1}, // scroll to the profile link
  ],
  zooms: [
    {t: 26.6, fx: 812, fy: 560, s: 1.5},
    {t: 28.0, fx: 812, fy: 560, s: 1.5},
    {t: 29.0, fx: 1300, fy: 190, s: 1.5},
    {t: 29.3, fx: 1300, fy: 190, s: 1.5},
    {t: 40.0, fx: 820, fy: 280, s: 1.6},
    {t: 59.3, fx: 820, fy: 280, s: 1.6},
    {t: 60.3, fx: 930, fy: 470, s: 1.12},
    {t: 61.4, fx: 930, fy: 470, s: 1.12},
    {t: 62.4, fx: 945, fy: 520, s: 1.3},
    {t: 68.0, fx: 945, fy: 520, s: 1.3},
    {t: 69.3, fx: 960, fy: 504, s: 1.0},
    {t: 69.6, fx: 960, fy: 504, s: 1.0},
    {t: 70.6, fx: 860, fy: 590, s: 1.35},
    {t: 72.6, fx: 860, fy: 590, s: 1.35},
  ],
  // hide the computer's name that Claude Desktop shows next to the running tool
  blurs: [
    {a: 38.0, b: 39.1, x: 530, y: 290, w: 300, h: 48},
    {a: 39.0, b: 39.25, x: 690, y: 290, w: 500, h: 48},
    {a: 39.25, b: 39.8, x: 880, y: 290, w: 330, h: 48},
    {a: 39.7, b: 43.4, x: 940, y: 290, w: 265, h: 48},
    {a: 43.35, b: 45.8, x: 865, y: 290, w: 300, h: 48},
    {a: 45.7, b: 49.8, x: 565, y: 290, w: 270, h: 48},
    {a: 49.7, b: 49.9, x: 790, y: 290, w: 400, h: 48},
    {a: 49.85, b: 55.1, x: 906, y: 290, w: 280, h: 48},
    {a: 55.0, b: 59.5, x: 615, y: 290, w: 300, h: 48},
  ] as Box[],
  highlights: [
    {a: 62.4, b: 63.8, x: 362, y: 422, w: 1162, h: 78},
    {a: 63.8, b: 65.1, x: 362, y: 504, w: 1150, h: 78},
    {a: 65.1, b: 66.4, x: 362, y: 587, w: 1165, h: 78},
    {a: 70.5, b: 72.6, x: 302, y: 638, w: 410, h: 44},
  ] as Box[],
  captions: [
    {a: 26.6, b: 29.3, num: '1', text: 'Ask in plain English'},
    {a: 40.6, b: 52.2, num: '2', text: 'Claude calls the Eidolum tools'},
    {a: 58.8, b: 66.4, num: '3', text: "It answers from Eidolum's scored track record"},
    {a: 68.0, b: 72.6, num: '✓', text: 'With a link to the evidence on eidolum.com'},
  ],
};
