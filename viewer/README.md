# cadview viewer (browser app)

The browser side of cadview: Vite + vanilla TypeScript around [three-cad-viewer](https://github.com/bernhard-42/three-cad-viewer)
5.0.7 (pinned). The Python server (`python -m cadview`, package `../cadview`) serves the built app from `dist/`,
which is committed. Node is only needed to change the app; there is no CDN at runtime.

## Develop

```powershell
cd C:\Users\joshu\cad\viewer
npm install          # node_modules is not in git
npm run dev          # http://localhost:5173 with hot reload; /api is proxied to the server on :8765
npm run build        # tsc --noEmit + vite build -> dist/  (commit dist afterwards)
```

The cadview server must run for `npm run dev` (it provides `/api/models`, `/api/models/<project>/<part>` and the
SSE stream `/api/events`). `index.html` is served with `Cache-Control: no-cache`; the assets have hashed names.

## Files

- `index.html`, `src/style.css`: sidebar with the model list, the stage, and light/dark themes.
- `src/main.ts`: list, follow/pinned mode, SSE reload, camera keeping, URL options (`model`, `view`, `ortho`,
  `ui=0`), PNG export, and the agent API `window.cad` (see the cad-modelling SKILL.md); `window.tcv` is the
  three-cad-viewer `Viewer`.
- `src/tcv.ts`: reader for the binary `.tcv` format written by `cadview/fmt.py` (zero-copy typed-array views).
- `src/options.ts`: render/viewer option defaults.
- `public/`: favicon and `THIRD_PARTY_LICENSES.txt`, copied into `dist/` as they are.

## Licences / notices

`dist/` bundles third-party code. The full licence texts are in `public/THIRD_PARTY_LICENSES.txt`, served as
`/THIRD_PARTY_LICENSES.txt`.

- three-cad-viewer 5.0.7, MIT, Copyright Bernhard Walter
- three.js 0.184.0 (the copy three-cad-viewer depends on), MIT, Copyright three.js authors
- postprocessing 6.39.0, Zlib, Copyright Raoul van Rüschen
- n8ao 1.10.1, package declared ISC, LICENSE file CC0 1.0
- `src/options.ts` is adapted from ocp-viewer-core's `options.js`, Apache-2.0, Copyright Bernhard Walter (notice in
  the file header)
