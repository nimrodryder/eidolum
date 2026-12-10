// Timings for the real recording (OBS, Claude Desktop window, 10 Dec 2026).
// Times are seconds in the source video; positions are source pixels (1920 x 1008 visible window).
type Box = {a: number; b: number; x: number; y: number; w: number; h: number};
export const take = {
  file: 'take.mp4',
  srcW: 1920,
  srcH: 1008,
  footer:
    'Real screen recording of Claude Desktop with the Eidolum MCP server, 10 Dec 2026. Waiting sped up; nothing Claude wrote is cut or changed.',
  // ~19 s of footage: paste + send, the tools running (fast), the answer, the link.
  segments: [
    {a: 26.6, b: 30.4, rate: 1}, // paste the question, send
    {a: 30.4, b: 58.8, rate: 8}, // the tools run (search forecasters, get forecaster), fast-forwarded
    {a: 58.8, b: 66.4, rate: 1}, // the answer arrives; key lines highlighted
    {a: 66.4, b: 68.0, rate: 2}, // idle
    {a: 68.0, b: 72.6, rate: 1}, // scroll to the profile link
  ],
  zooms: [
    {t: 26.6, fx: 812, fy: 560, s: 1.5},
    {t: 28.0, fx: 812, fy: 560, s: 1.5},
    {t: 29.0, fx: 1300, fy: 190, s: 1.5},
    {t: 29.2, fx: 1300, fy: 190, s: 1.5},
    {t: 30.4, fx: 820, fy: 280, s: 1.6},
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
    {a: 59.250, b: 59.750, x: 615, y: 290, w: 300, h: 48},
  ] as Box[],
  highlights: [
    {a: 62.4, b: 63.8, x: 362, y: 422, w: 1162, h: 78},
    {a: 63.8, b: 65.1, x: 362, y: 504, w: 1150, h: 78},
    {a: 65.1, b: 66.4, x: 362, y: 587, w: 1165, h: 78},
    {a: 70.5, b: 72.6, x: 302, y: 638, w: 410, h: 44},
  ] as Box[],
  captions: [
    {a: 26.6, b: 29.4, num: '1', text: 'Ask in plain English'},
    {a: 29.4, b: 58.8, num: '2', text: 'Claude calls the Eidolum tools'},
    {a: 58.8, b: 66.4, num: '3', text: "It answers from Eidolum's scored track record"},
    {a: 68.0, b: 72.6, num: '✓', text: 'With a link to the evidence on eidolum.com'},
  ],
};
