"""Local server for viewer.html and the GLB previews: python serve.py [--port 8765]

Serves C:\\Users\\joshu\\cad on 127.0.0.1 without caching. / opens the viewer, /api/models lists every
projects/*/exports/**/*.glb (newest first) so the viewer can browse them and follow the latest preview.
"""
import argparse
import glob
import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))


def models():
    out = []
    for p in glob.glob(os.path.join(ROOT, "projects", "*", "exports", "**", "*.glb"), recursive=True):
        rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
        st = os.stat(p)
        out.append({"path": rel, "project": rel.split("/")[1], "name": os.path.basename(p)[:-4],
                    "size": st.st_size, "mtime": st.st_mtime})
    return sorted(out, key=lambda m: -m["mtime"])


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/viewer.html" + (f"?{query}" if query else ""))
            self.end_headers()
        elif path == "/api/models":
            body = json.dumps(models()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def log_message(self, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    port = ap.parse_args().port
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=ROOT))
    print(f"CAD Viewer: http://127.0.0.1:{port}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
