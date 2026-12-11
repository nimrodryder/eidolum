# Demo video source

`../docs/eidolum-mcp-demo.mp4` and `../docs/eidolum-mcp-demo-meta.mp4` (and the GIFs in the main README) are real screen
recordings of Claude Desktop using this MCP server, edited with [Remotion](https://www.remotion.dev).

- `src/RealDemo.tsx`: the edit (title card, framed footage, zooms, highlights, step captions, end card).
- `src/take.ts`: everything specific to each recording (`take` = UBS, composition `RealDemo`; `takeMeta` = Stephen Ju on
  META, composition `RealDemoMeta`): which parts play at which speed, camera keyframes,
  highlight boxes, captions and the blur boxes over the timer and the computer's name. Times are seconds in the recording,
  positions are pixels in it. Boxes marked `doc: true` follow the page as it scrolls.
- META take: the answer was complete while it was scrolled by hand, and the 30 fps hand scroll looked jerky. So
  `scripts/stitch_page.py` rebuilds the finished page as one tall image from the recording's own frames (no pixel is
  redrawn), and the edit tours it at its own steady pace (`vscroll` keyframes: 1.1 s moves, then a hold on each key point), rendered
  at 60 fps. For a sharp image the recording and the page are upscaled 2x (Lanczos + light unsharp) before the edit:
  `ffmpeg -t 17.6 -i public/take_meta.mp4 -vf "scale=3840:2160:flags=lanczos,unsharp=5:5:0.7" -crf 10 public/take_meta_2x.mp4`
  and the same with Pillow for the three PNGs (`*_2x.png`). Render with `--scale=2` (4K), then scale to 1080p with Lanczos.
- `src/Demo.tsx`: shared styling, plus an earlier stylised version (composition `Demo`).

Rules for the edit: the wait while Claude thinks and runs the tools may be removed (the footer says so), idle time before the
question may be trimmed, and nothing Claude wrote is cut or changed.

The raw recordings are not in the repo (about 85 MB each). To re-render, put them at `public/take.mp4` and
`public/take_meta.mp4`, make the page images for the META take (see the top of `scripts/stitch_page.py`), then:

```bash
npm install
npm run studio                                         # preview and adjust src/take.ts
npx remotion render src/index.ts RealDemo ../docs/eidolum-mcp-demo.mp4 --codec=h264 --crf=26
npm run gif                                            # writes ../docs/eidolum-mcp-demo.gif (needs ffmpeg)
npm run render:meta && npm run gif:meta                # the META video; the GIF also needs gifsicle (keeps it under 10 MB)
```
