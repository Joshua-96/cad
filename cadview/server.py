"""The cadview server: lists and serves projects/*/exports/*.tcv, pushes changes over SSE, serves viewer/dist."""
import asyncio
import gzip
import json
import os
import time
from collections import OrderedDict

import watchfiles
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .api import PROJECTS, ROOT

DIST = os.path.join(ROOT, "viewer", "dist")
SUFFIX = ".tcv"
GZIP_MAX = 8 * 1024 * 1024          # only small files are worth compressing on localhost
SERVER_ID = f"{os.getpid()}-{int(time.time())}"


def _split(path):
    """projects/<p>/exports/<part>.tcv -> (project, part) or None."""
    rel = os.path.relpath(os.path.abspath(path), PROJECTS)
    bits = rel.split(os.sep)
    if len(bits) == 3 and bits[1] == "exports" and bits[2].endswith(SUFFIX) and not bits[2].startswith("."):
        return bits[0], bits[2][:-len(SUFFIX)]
    return None


def _entry(project, part, st):
    return {"id": f"{project}/{part}", "project": project, "part": part, "mtime": st.st_mtime, "size": st.st_size}


def scan():
    out = []
    if not os.path.isdir(PROJECTS):
        return out
    for project in os.listdir(PROJECTS):
        folder = os.path.join(PROJECTS, project, "exports")
        if not os.path.isdir(folder):
            continue
        for fn in os.listdir(folder):
            if fn.endswith(SUFFIX) and not fn.startswith("."):
                try:
                    out.append(_entry(project, fn[:-len(SUFFIX)], os.stat(os.path.join(folder, fn))))
                except OSError:
                    pass
    out.sort(key=lambda e: e["mtime"], reverse=True)
    return out


def _model_path(project, part):
    for s in (project, part):
        if not s or s.startswith(".") or any(c in s for c in '/\\:') or ".." in s:
            return None
    return os.path.join(PROJECTS, project, "exports", part + SUFFIX)


class Hub:
    """Fan-out of model events to every connected SSE client."""

    def __init__(self):
        self.queues = set()

    def subscribe(self):
        q = asyncio.Queue(maxsize=256)
        self.queues.add(q)
        return q

    def unsubscribe(self, q):
        self.queues.discard(q)

    def publish(self, event):
        for q in list(self.queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


hub = Hub()
_cache = OrderedDict()               # path -> (etag, raw bytes, gzip bytes or None)
_CACHE_BYTES = 400 * 1024 * 1024


def _read(path):
    """Read a model file and its ETag from the same handle (retry while a writer replaces it)."""
    for i in range(40):
        try:
            with open(path, "rb") as fh:
                st = os.fstat(fh.fileno())
                etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
                hit = _cache.get(path)
                if hit and hit[0] == etag:
                    _cache.move_to_end(path)
                    return hit
                raw = fh.read()
            break
        except PermissionError:
            if i == 39:
                raise
            time.sleep(0.05)
    gz = gzip.compress(raw, compresslevel=1) if len(raw) <= GZIP_MAX else None
    _cache[path] = (etag, raw, gz)
    while sum(len(v[1]) + len(v[2] or b"") for v in _cache.values()) > _CACHE_BYTES and len(_cache) > 1:
        _cache.popitem(last=False)
    return _cache[path]


async def list_models(request):
    return JSONResponse({"server": SERVER_ID, "models": await run_in_threadpool(scan)})


async def get_model(request):
    path = _model_path(request.path_params["project"], request.path_params["part"])
    if path is None:
        return PlainTextResponse("bad model id", status_code=400)
    try:
        etag, raw, gz = await run_in_threadpool(_read, path)
    except FileNotFoundError:
        return PlainTextResponse("model not found", status_code=404)
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if gz is not None and "gzip" in request.headers.get("accept-encoding", ""):
        headers["Content-Encoding"] = "gzip"
        headers["Vary"] = "Accept-Encoding"
        return Response(gz, media_type="application/octet-stream", headers=headers)
    return Response(raw, media_type="application/octet-stream", headers=headers)


async def events(request):
    q = hub.subscribe()

    async def stream():
        try:
            yield f"retry: 1000\nevent: hello\ndata: {json.dumps({'server': SERVER_ID})}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"event: model\ndata: {json.dumps(ev)}\n\n"
        finally:
            hub.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _iso_spec(src):
    spec = {k: src.get(k) for k in ("cls", "type", "size", "length")}
    if spec["length"] not in (None, ""):
        spec["length"] = float(spec["length"])
    spec["thread"] = str(src.get("thread", "")).lower() in ("1", "true", "yes")
    return spec


async def _iso_call(fn, *args):
    from . import iso

    try:
        return await run_in_threadpool(getattr(iso, fn), *args)
    except ValueError as e:
        return PlainTextResponse(str(e), status_code=400)
    except Exception as e:                          # OCC failures for single sizes of the library
        return PlainTextResponse(f"{type(e).__name__}: {e}", status_code=500)


async def iso_catalog(request):
    res = await _iso_call("catalog")
    return res if isinstance(res, Response) else JSONResponse(res)


async def iso_make(request):
    res = await _iso_call("make", _iso_spec(await request.json()))
    return res if isinstance(res, Response) else JSONResponse(res)


async def iso_export(request):
    q = request.query_params
    res = await _iso_call("export", _iso_spec(q), q.get("fmt", "step"))
    if isinstance(res, Response):
        return res
    path, filename = res
    return FileResponse(path, filename=filename, media_type="application/octet-stream")


def _watch_filter(change, path):
    return path.endswith(SUFFIX) and not os.path.basename(path).startswith(".")


async def watch(stop):
    """watchfiles on projects/ -> one event per changed model, state taken from the disk (not the change type)."""
    os.makedirs(PROJECTS, exist_ok=True)
    async for changes in watchfiles.awatch(PROJECTS, watch_filter=_watch_filter, debounce=200, step=50,
                                           stop_event=stop):
        seen = {}
        for _, path in changes:
            key = _split(path)
            if key:
                seen[key] = path
        for (project, part), path in seen.items():
            try:
                ev = {**_entry(project, part, os.stat(path)), "change": "written"}
            except OSError:
                ev = {"id": f"{project}/{part}", "project": project, "part": part, "change": "deleted"}
            _cache.pop(path, None)
            hub.publish(ev)


class Static(StaticFiles):
    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path in ("", ".", "index.html"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


async def _no_dist(request):
    return PlainTextResponse(f"viewer/dist fehlt - im Ordner viewer: npm install; npm run build ({DIST})",
                             status_code=500)


def create_app():
    async def lifespan(app):
        stop = asyncio.Event()
        task = asyncio.create_task(watch(stop))
        try:
            yield
        finally:
            stop.set()
            task.cancel()

    routes = [
        Route("/api/models", list_models),
        Route("/api/models/{project}/{part}", get_model),
        Route("/api/events", events),
        Route("/api/iso/catalog", iso_catalog),
        Route("/api/iso/make", iso_make, methods=["POST"]),
        Route("/api/iso/export", iso_export),
    ]
    if os.path.isdir(DIST):
        routes.append(Mount("/", Static(directory=DIST, html=True)))
    else:
        routes.append(Route("/", _no_dist))
    return Starlette(routes=routes, lifespan=lifespan)
