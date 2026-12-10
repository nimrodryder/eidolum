# Demo video source

`../docs/eidolum-mcp-demo.mp4` and `../docs/eidolum-mcp-demo-meta.mp4` (and the GIFs in the main README) are real screen
recordings of Claude Desktop using this MCP server, edited with [Remotion](https://www.remotion.dev).

- `src/RealDemo.tsx`: the edit (title card, framed footage, zooms, highlights, step captions, end card).
- `src/take.ts`: everything specific to each recording (`take` = UBS, composition `RealDemo`; `takeMeta` = Stephen Ju on
  META, composition `RealDemoMeta`): which parts play at which speed, camera keyframes,
  highlight boxes, captions and the blur boxes over the timer and the computer's name. Times are seconds in the recording,
  positions are pixels in it. Boxes marked `doc: true` follow the page as it scrolls: `src/scroll_meta.json` holds how far
  the page was scrolled in each frame of the META recording (measured by matching consecutive frames).
- `src/Demo.tsx`: shared styling, plus an earlier stylised version (composition `Demo`).

Rules for the edit: the wait while Claude thinks and runs the tools may be removed (the footer says so), idle time before the
question may be trimmed, and nothing Claude wrote is cut or changed.

The raw recordings are not in the repo (about 85 MB each). To re-render, put them at `public/take.mp4` and
`public/take_meta.mp4`, then:

```bash
npm install
npm run studio                                         # preview and adjust src/take.ts
npx remotion render src/index.ts RealDemo ../docs/eidolum-mcp-demo.mp4 --codec=h264 --crf=26
npm run gif                                            # writes ../docs/eidolum-mcp-demo.gif (needs ffmpeg)
npm run render:meta && npm run gif:meta                # the META video; the GIF also needs gifsicle (keeps it under 10 MB)
```
