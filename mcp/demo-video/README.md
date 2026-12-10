# Demo video source

`../docs/eidolum-mcp-demo.mp4` (and the GIF in the main README) is a real screen recording of Claude Desktop
using this MCP server, edited with [Remotion](https://www.remotion.dev).

- `src/RealDemo.tsx`: the edit (title card, framed footage, zooms, highlights, step captions, end card).
- `src/take.ts`: everything specific to one recording: which parts play at which speed, camera keyframes,
  highlight boxes, captions and the blur boxes over the timer and the computer's name. Times are seconds in the recording,
  positions are pixels in it.
- `src/Demo.tsx`: shared styling, plus an earlier stylised version (composition `Demo`).

Rules for the edit: the wait while Claude thinks and runs the tools may be removed (the footer says so), idle time before the
question may be trimmed, and nothing Claude wrote is cut or changed.

The raw recording is not in the repo (about 85 MB). To re-render, put it at `public/take.mp4`, then:

```bash
npm install
npm run studio                                         # preview and adjust src/take.ts
npx remotion render src/index.ts RealDemo ../docs/eidolum-mcp-demo.mp4 --codec=h264 --crf=26
npm run gif                                            # writes ../docs/eidolum-mcp-demo.gif (needs ffmpeg)
```
