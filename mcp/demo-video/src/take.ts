// Timings for the real recording (OBS, Claude Desktop window, 10 Dec 2026).
// Times are seconds in the source video; positions are source pixels (1920 x 1008 visible window).
type Box = {a: number; b: number; x: number; y: number; w: number; h: number};
export const take = {
  file: 'take.mp4',
  srcW: 1920,
  srcH: 1008,
  footer:
    'Real screen recording of Claude Desktop with the Eidolum MCP server, 10 Dec 2026. 26 s of tool wait skipped; nothing Claude wrote is cut or changed.',
  segments: [
    {a: 25.5, b: 29.5, rate: 1},
    {a: 29.5, b: 31.6, rate: 1},
    // jump cut: the tools keep running for ~26 s with nothing new on screen
    {a: 57.6, b: 59.4, rate: 1},
    {a: 59.4, b: 68.1, rate: 0.5},
    {a: 68.1, b: 70.4, rate: 1},
    {a: 70.4, b: 78, rate: 0.6},
  ],
  zooms: [
    {t: 25.5, fx: 960, fy: 504, s: 1.0},
    {t: 27.0, fx: 812, fy: 560, s: 1.6},
    {t: 28.0, fx: 812, fy: 560, s: 1.6},
    {t: 29.0, fx: 1300, fy: 190, s: 1.6},
    {t: 29.6, fx: 1300, fy: 190, s: 1.6},
    {t: 31.0, fx: 820, fy: 280, s: 1.6},
    {t: 59.3, fx: 820, fy: 280, s: 1.6},
    {t: 60.4, fx: 930, fy: 470, s: 1.12},
    {t: 61.6, fx: 930, fy: 470, s: 1.12},
    {t: 62.6, fx: 935, fy: 462, s: 1.5},
    {t: 64.6, fx: 935, fy: 462, s: 1.5},
    {t: 65.2, fx: 935, fy: 542, s: 1.5},
    {t: 66.6, fx: 935, fy: 542, s: 1.5},
    {t: 67.2, fx: 935, fy: 624, s: 1.5},
    {t: 68.1, fx: 935, fy: 624, s: 1.5},
    {t: 69.4, fx: 960, fy: 504, s: 1.0},
    {t: 70.4, fx: 960, fy: 504, s: 1.0},
    {t: 71.4, fx: 860, fy: 590, s: 1.35},
    {t: 78, fx: 860, fy: 590, s: 1.35},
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
    {a: 62.8, b: 64.7, x: 362, y: 422, w: 1162, h: 78},
    {a: 65.2, b: 66.7, x: 362, y: 504, w: 1150, h: 78},
    {a: 67.2, b: 68.1, x: 362, y: 587, w: 1165, h: 78},
    {a: 71.4, b: 78, x: 302, y: 638, w: 410, h: 44},
  ] as Box[],
  captions: [
    {a: 25.5, b: 29.5, num: '1', text: 'Ask in plain English'},
    {a: 29.5, b: 59.4, num: '2', text: 'Claude calls the Eidolum tools'},
    {a: 59.4, b: 68.1, num: '3', text: "It answers from Eidolum's scored track record"},
    {a: 68.1, b: 78, num: '✓', text: 'With a link to the evidence on eidolum.com'},
  ],
};
