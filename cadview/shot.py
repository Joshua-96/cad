"""Headless screenshots of a model through the real viewer (Playwright + installed Microsoft Edge).

    python -m cadview.shot <project>/<part> [--view iso|front|top|...] [--out file.png] [--ortho 0|1]
                           [--clip "0,-1,0,0"] [--size 1400x1000] [--explode]

Needs the server (python -m cadview). Without --out the PNG goes to projects/<project>/renders/<part>_<view>.png.
--clip "nx,ny,nz,value[,caps]" cuts with plane 0: keeps points p with dot(n, p) + value >= 0.
Several --view values give one PNG each.
"""
import argparse
import base64
import os
import sys

from .api import PROJECTS, viewer_url

LAUNCH_ARGS = [
    ["--use-angle=d3d11", "--ignore-gpu-blocklist"],
    ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
    ["--use-gl=swiftshader", "--enable-unsafe-swiftshader"],
]


def _launch(pw):
    err = None
    for args in LAUNCH_ARGS:
        browser = pw.chromium.launch(channel="msedge", headless=True, args=args)
        page = browser.new_page()
        ok = page.evaluate("""() => { const c = document.createElement('canvas');
                                      return !!(c.getContext('webgl2') || c.getContext('webgl')); }""")
        page.close()
        if ok:
            return browser
        err = args
        browser.close()
    raise RuntimeError(f"no WebGL in headless Edge (last tried {err})")


def shoot(model, views=("iso",), out=None, ortho=None, clip=None, size=(1400, 1000), explode=False, timeout=120):
    from playwright.sync_api import sync_playwright

    project, part = model.split("/", 1)
    files = []
    with sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_page(viewport={"width": size[0], "height": size[1]})
        url = viewer_url(model) + "&ui=0" + ("" if ortho is None else f"&ortho={int(ortho)}")
        page.goto(url)
        page.wait_for_function("() => window.cad !== undefined", timeout=timeout * 1000)
        info = page.evaluate("() => cad.ready()")
        if info.get("error") or info.get("id") != model:
            raise RuntimeError(f"viewer could not load {model}: {info.get('error')}")
        if explode:
            page.evaluate("() => cad.explode(1)")
        if clip:
            nx, ny, nz, value, *rest = clip
            caps = bool(rest[0]) if rest else True
            page.evaluate("c => cad.clip(c)", {"index": 0, "normal": [nx, ny, nz], "value": value, "caps": caps})
        for view in views:
            page.evaluate("v => cad.view(v)", view)
            data = page.evaluate("async () => { await cad.ready(); return cad.screenshot(); }")
            if out and len(views) == 1:
                path = out
            elif out:
                root, ext = os.path.splitext(out)
                path = f"{root}_{view}{ext or '.png'}"
            else:
                path = os.path.join(PROJECTS, project, "renders", f"{part}_{view}.png")
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(base64.b64decode(data.split(",", 1)[1]))
            files.append(path)
        browser.close()
    return files, info


def main():
    ap = argparse.ArgumentParser(prog="python -m cadview.shot", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", help="<project>/<part>, as in the viewer URL")
    ap.add_argument("--view", action="append", help="iso, front, rear, left, right, top, bottom (repeatable)")
    ap.add_argument("--out", help="PNG path (default projects/<project>/renders/<part>_<view>.png)")
    ap.add_argument("--ortho", type=int, choices=(0, 1))
    ap.add_argument("--clip", help='"nx,ny,nz,value[,caps]"')
    ap.add_argument("--size", default="1400x1000")
    ap.add_argument("--explode", action="store_true")
    a = ap.parse_args()
    clip = [float(x) for x in a.clip.split(",")] if a.clip else None
    w, h = (int(x) for x in a.size.lower().split("x"))
    try:
        files, info = shoot(a.model, tuple(a.view or ["iso"]), a.out, a.ortho, clip, (w, h), a.explode)
    except Exception as e:  # noqa: BLE001 - CLI: one line instead of a traceback
        sys.exit(f"cadview.shot: {e}")
    bb = info.get("bbox") or {}
    print(f"{info['id']}: {len(info['parts'])} Teile, {info['triangles']} Dreiecke, "
          f"bbox {[round(bb.get(k, 0), 2) for k in ('xmin', 'ymin', 'zmin', 'xmax', 'ymax', 'zmax')]}")
    for f in files:
        print(f)
    print("viewer:", viewer_url(a.model))


if __name__ == "__main__":
    main()
