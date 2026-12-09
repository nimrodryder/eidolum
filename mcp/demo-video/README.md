# Demo video source

The demo at `../docs/eidolum-mcp-demo.mp4` (and the GIF in the main README) is rendered with
[Remotion](https://www.remotion.dev) from `src/Demo.tsx`.

The numbers on screen are the real output of `eidolum_ticker_calls("NVDA")` and
`eidolum_get_forecaster("UBS")`, pulled from api.eidolum.com on 9 Dec 2026. The chat window is a
stylised recreation, not a screen recording.

```bash
npm install
npm run studio   # preview and edit
npm run render   # writes ../docs/eidolum-mcp-demo.mp4
npm run gif      # writes ../docs/eidolum-mcp-demo.gif (needs ffmpeg)
```
