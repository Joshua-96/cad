// cadview - shell around three-cad-viewer: model list, follow-newest / pinned mode, live reload via SSE,
// camera keeping, PNG export and the agent API on window.cad.
import { Display, Viewer, resolveInstances } from "three-cad-viewer";
import type { Shapes, Shape, VisibilityState, VisibilityValue, Vector3Tuple, QuaternionTuple } from "three-cad-viewer";
import "three-cad-viewer/css";
import "./style.css";
import { parseTcv, type BBox, type TcvDoc } from "./tcv";
import { VIEWS, renderOptions, viewerOptions, type ViewName } from "./options";
import { initIso } from "./iso";

interface ModelEntry {
  id: string;
  project: string;
  part: string;
  mtime: number;
  size: number;
}

interface PartInfo {
  id: string;
  name: string;
  type: string;
  triangles: number;
  faces: number;
  edges: number;
}

interface Current {
  id: string;
  doc: TcvDoc;
  shapes: Shapes;
  parts: PartInfo[];
  bytes: number;
  loadMs: number;
  mtime: number;
}

const params = new URLSearchParams(location.search);
const UI = params.get("ui") !== "0";
const URL_VIEW = params.get("view") as ViewName | null;
const URL_ORTHO = params.has("ortho") ? params.get("ortho") !== "0" : null;
const TREE_WIDTH = 240;

let models: ModelEntry[] = [];
let follow = !params.get("model");
let pinned: string | null = params.get("model");
let current: Current | null = null;
let error: string | null = null;
let display: Display | null = null;
let viewer: Viewer | null = null;
let seq = 0;
let busy: Promise<unknown> = Promise.resolve();
let connected = false;
let serverId: string | null = null;

// ---------------------------------------------------------------- DOM shell

const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;
document.body.classList.toggle("no-ui", !UI);
const sidebar = $<HTMLElement>("#sidebar");
const stage = $<HTMLElement>("#stage");
const cadEl = $<HTMLDivElement>("#cad");
const msgEl = $<HTMLDivElement>("#message");
const listEl = $<HTMLDivElement>("#models");
const searchEl = $<HTMLInputElement>("#search");
const followEl = $<HTMLInputElement>("#follow");
const statusEl = $<HTMLDivElement>("#status");
const infoEl = $<HTMLDivElement>("#modelinfo");

function setMessage(text: string | null, kind: "error" | "info" = "info") {
  msgEl.textContent = text ?? "";
  msgEl.className = text ? `show ${kind}` : "";
}

function ago(t: number) {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "gerade eben";
  if (s < 3600) return `vor ${Math.round(s / 60)} min`;
  if (s < 86400) return `vor ${Math.round(s / 3600)} h`;
  return new Date(t * 1000).toLocaleDateString("de-DE");
}

function mb(n: number) {
  return n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} kB`;
}

/** Projects starting with "_" (e.g. _iso, the ISO explorer's parts) are not listed and never followed. */
const listed = (m: { project: string }) => !m.project.startsWith("_");

function renderList() {
  const q = searchEl.value.trim().toLowerCase();
  const groups = new Map<string, ModelEntry[]>();
  for (const m of models) {
    if (!listed(m) || (q && !m.id.toLowerCase().includes(q))) continue;
    if (!groups.has(m.project)) groups.set(m.project, []);
    groups.get(m.project)!.push(m);
  }
  const projects = [...groups.keys()].sort((a, b) => a.localeCompare(b, "de"));
  listEl.replaceChildren();
  if (!projects.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = models.length ? "Keine Treffer" : "Noch keine Modelle. Ein Skript mit show() ausführen.";
    listEl.append(empty);
  }
  for (const p of projects) {
    const h = document.createElement("div");
    h.className = "project";
    h.textContent = p;
    listEl.append(h);
    for (const m of groups.get(p)!.sort((a, b) => a.part.localeCompare(b.part, "de"))) {
      const a = document.createElement("a");
      a.className = "model" + (current?.id === m.id ? " active" : "");
      a.href = `?model=${encodeURI(m.id)}`;
      a.title = `${m.id} - ${mb(m.size)} - ${new Date(m.mtime * 1000).toLocaleString("de-DE")}`;
      const name = document.createElement("span");
      name.className = "name";
      name.textContent = m.part;
      const time = document.createElement("span");
      time.className = "time";
      time.textContent = ago(m.mtime);
      a.append(name, time);
      a.addEventListener("click", (ev) => {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button !== 0) return;
        ev.preventDefault();
        void openModel(m.id);
      });
      listEl.append(a);
    }
  }
  followEl.checked = follow;
}

function renderStatus() {
  const mode = follow ? "folgt dem neuesten Modell" : "angeheftet";
  statusEl.textContent = `${connected ? "verbunden" : "Server getrennt"} · ${mode}`;
  statusEl.classList.toggle("offline", !connected);
  if (current) {
    const m = current.doc.meta;
    const bb = m.bbox;
    const size = bb ? `${(bb.xmax - bb.xmin).toFixed(1)} × ${(bb.ymax - bb.ymin).toFixed(1)} × ${(bb.zmax - bb.zmin).toFixed(1)} mm` : "";
    infoEl.textContent = `${m.id}\n${size}\n${m.triangles.toLocaleString("de-DE")} Dreiecke · ${mb(current.bytes)} · ${current.loadMs} ms\n${m.created_iso.replace("T", " ")}`;
  } else {
    infoEl.textContent = "";
  }
  document.title = current ? `${current.doc.meta.name} – cadview` : "cadview";
}

function updateUrl() {
  const p = new URLSearchParams(location.search);
  if (follow || !pinned) p.delete("model");
  else p.set("model", pinned);
  const qs = p.toString().replace(/%2F/g, "/");
  history.replaceState(null, "", qs ? `?${qs}` : location.pathname);
}

// ---------------------------------------------------------------- viewer

function geometry() {
  const tools = UI;
  const treeWidth = tools ? TREE_WIDTH : 0;
  const width = Math.max(300, stage.clientWidth);
  const height = Math.max(200, stage.clientHeight);
  let chrome = tools ? 50 : 0;
  const canvas = cadEl.querySelector(".tcv_cad_view, .tcv_cad_view_glass");
  if (tools && canvas) {
    const off = canvas.getBoundingClientRect().top - cadEl.getBoundingClientRect().top;
    if (off > 0) chrome = Math.round(off);
  }
  return { cadWidth: Math.max(200, width - treeWidth - 26), treeWidth, height: height - chrome - 16, tools };
}

function displayOptions() {
  const g = geometry();
  return {
    cadWidth: g.cadWidth,
    height: g.height,
    treeWidth: g.treeWidth,
    theme: "browser" as const,
    glass: false,
    tools: g.tools,
    pinning: false,
    newTreeBehavior: true,
    measureTools: true,
    selectTool: true,
    explodeTool: true,
    zscaleTool: false,
    zebraTool: true,
    studioTool: true,
    externalMeasurementBackend: false, // three-cad-viewer's own mesh measure backend
  };
}

function ensureViewer(): Viewer {
  if (viewer) return viewer;
  const opts = displayOptions();
  cadEl.replaceChildren();
  display = new Display(cadEl, opts);
  viewer = new Viewer(display, opts, null);
  return viewer;
}

function resize() {
  if (!viewer || !viewer.ready) return;
  const g = geometry();
  viewer.resizeCadView(g.cadWidth, g.treeWidth, g.height, false);
  viewer.update(true, false);
}

function boxInfo(bb: BBox | null | undefined) {
  if (!bb) return null;
  const c = [(bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2];
  const r = Math.hypot(bb.xmax - bb.xmin, bb.ymax - bb.ymin, bb.zmax - bb.zmin) / 2;
  return { c, r };
}

function similarBox(a: BBox | null | undefined, b: BBox | null | undefined) {
  const A = boxInfo(a), B = boxInfo(b);
  if (!A || !B) return false;
  const ratio = (A.r + 1e-9) / (B.r + 1e-9);
  return ratio > 0.8 && ratio < 1.25 && Math.hypot(A.c[0] - B.c[0], A.c[1] - B.c[1], A.c[2] - B.c[2]) < 0.25 * A.r;
}

function collectParts(shapes: Shapes): PartInfo[] {
  const out: PartInfo[] = [];
  const walk = (n: Shapes) => {
    if (n.parts) {
      n.parts.forEach(walk);
      return;
    }
    const s = n.shape as (Shape & Record<string, ArrayLike<number> | undefined>) | null | undefined;
    const len = (k: string) => (s && s[k] ? (s[k] as ArrayLike<number>).length : 0);
    out.push({
      id: n.id,
      name: n.name,
      type: String(n.subtype ?? n.type ?? ""),
      triangles: Math.floor(len("triangles") / 3),
      faces: len("triangles_per_face"),
      edges: len("segments_per_edge"),
    });
  };
  walk(shapes);
  return out;
}

/** Everything the user may have changed that should survive a reload of the same model. */
function snapshot(v: Viewer) {
  return {
    position: v.getCameraPosition() as Vector3Tuple,
    quaternion: v.getCameraQuaternion() as QuaternionTuple,
    target: v.getCameraTarget(),
    zoom: v.getCameraZoom(),
    ortho: v.getOrtho(),
    transparent: v.getTransparent(),
    blackEdges: v.getBlackEdges(),
    grid: v.getGrids(),
    axes: v.getAxes(),
    clipIntersection: v.getClipIntersection(),
    clipPlaneHelpers: v.getClipPlaneHelpers(),
    clipObjectColors: v.getObjectColorCaps(),
    clipNormal0: v.getClipNormal(0),
    clipNormal1: v.getClipNormal(1),
    clipNormal2: v.getClipNormal(2),
    clipSlider0: v.getClipSlider(0),
    clipSlider1: v.getClipSlider(1),
    clipSlider2: v.getClipSlider(2),
    states: v.getStates(),
    tab: v.state.get("activeTab") as string,
  };
}

async function fetchModel(id: string): Promise<{ doc: TcvDoc; bytes: number }> {
  const res = await fetch(`/api/models/${id.split("/").map(encodeURIComponent).join("/")}`, { cache: "no-cache" });
  if (!res.ok) throw new Error(res.status === 404 ? "Datei nicht gefunden" : `HTTP ${res.status}`);
  const buf = await res.arrayBuffer();
  return { doc: parseTcv(buf), bytes: buf.byteLength };
}

function draw(id: string, doc: TcvDoc, bytes: number, t0: number, mtime: number) {
  const v = ensureViewer();
  const same = current?.id === id && v.ready && similarBox(current.doc.meta.bbox, doc.meta.bbox);
  const keep = same ? snapshot(v) : null;
  const config = doc.config ?? {};
  const shapes = (doc.data.instances
    ? resolveInstances(doc.data.shapes as unknown as Shapes, doc.data.instances as Shape[])
    : (doc.data.shapes as unknown as Shapes));
  const ro = renderOptions(config);
  const vo = viewerOptions(config);
  if (URL_ORTHO !== null) vo.ortho = URL_ORTHO;
  if (keep) {
    const { states: _s, tab: _t, ...rest } = keep;
    Object.assign(vo, rest);
  } else {
    // fresh model: camera from the file's config (position/target/zoom) or the default fit
    if (vo.zoom === undefined) vo.zoom = 1;
  }
  if (v.ready) v.clear();
  v.render(shapes, ro, vo);
  if (keep) {
    const restore: Record<string, VisibilityState> = {};
    const now = v.getStates();
    for (const [k, s] of Object.entries(keep.states)) {
      if (now[k] && (now[k][0] !== s[0] || now[k][1] !== s[1])) restore[k] = s;
    }
    if (Object.keys(restore).length) v.setStates(restore);
    if (keep.tab && keep.tab !== "tree" && keep.tab !== "studio") v.setActiveTab(keep.tab as "clip");
  } else {
    const reset = typeof config.resetCamera === "string" ? config.resetCamera : null;
    const view = URL_VIEW ?? (reset && (VIEWS as readonly string[]).includes(reset) ? (reset as ViewName) : null);
    if (view && !config.position) v.setView(view, false);
    if (config.explode) v.setExplode(true);
  }
  current = { id, doc, shapes, parts: collectParts(shapes), bytes, loadMs: Math.round(performance.now() - t0), mtime };
  error = null;
  setMessage(null);
  resize();
}

function load(id: string): Promise<void> {
  const my = ++seq;
  const t0 = performance.now();
  setMessage(current ? null : `lade ${id} …`);
  statusEl.dataset.loading = "1";
  const p = (async () => {
    try {
      const { doc, bytes } = await fetchModel(id);
      if (my !== seq) return;
      const mtime = models.find((m) => m.id === id)?.mtime ?? doc.meta.created;
      draw(id, doc, bytes, t0, mtime);
    } catch (e) {
      if (my !== seq) return;
      error = `${id}: ${(e as Error).message}`;
      console.error("cadview: load failed", e);
      setMessage(`Konnte ${id} nicht laden: ${(e as Error).message}`, "error");
    } finally {
      if (my === seq) delete statusEl.dataset.loading;
      renderList();
      renderStatus();
    }
  })();
  busy = Promise.allSettled([busy, p]);
  return p;
}

async function settle() {
  let b: Promise<unknown>;
  do {
    b = busy;
    await b;
  } while (b !== busy);
}

function frame(): Promise<void> {
  return new Promise((resolve) => {
    let done = false;
    const finish = () => {
      if (!done) {
        done = true;
        resolve();
      }
    };
    requestAnimationFrame(() => requestAnimationFrame(finish));
    setTimeout(finish, 300); // background tabs throttle rAF
  });
}

async function refreshList() {
  const res = await fetch("/api/models", { cache: "no-store" });
  const j = await res.json();
  models = j.models as ModelEntry[];
  renderList();
  return models;
}

function newest() {
  return models.filter(listed).reduce<ModelEntry | null>((a, m) => (!a || m.mtime > a.mtime ? m : a), null);
}

async function openModel(id: string) {
  follow = false;
  pinned = id;
  updateUrl();
  renderStatus();
  await load(id);
}

async function setFollow(flag: boolean) {
  follow = flag;
  if (!flag) pinned = current?.id ?? pinned;
  updateUrl();
  renderList();
  renderStatus();
  if (flag) {
    const n = newest();
    if (n && n.id !== current?.id) await load(n.id);
  }
}

function onModelEvent(ev: ModelEntry & { change: "written" | "deleted" }) {
  if (ev.change === "deleted") {
    models = models.filter((m) => m.id !== ev.id);
    if (current?.id === ev.id) setMessage(`${ev.id} wurde gelöscht (Anzeige ist der letzte Stand)`, "info");
  } else {
    models = [...models.filter((m) => m.id !== ev.id), ev];
    if (current?.id === ev.id || (follow && ev.id !== current?.id && listed(ev)) || (!current && pinned === ev.id)) {
      void load(ev.id);
    }
  }
  renderList();
  renderStatus();
}

function connect() {
  const es = new EventSource("/api/events");
  es.addEventListener("hello", (e) => {
    connected = true;
    const sid = JSON.parse((e as MessageEvent).data).server as string;
    const restarted = serverId !== null && sid !== serverId;
    serverId = sid;
    renderStatus();
    // after a reconnect: catch up with what was written meanwhile
    void refreshList().then(() => {
      if (!restarted && !current) return;
      const target = follow ? newest() : models.find((m) => m.id === current?.id);
      if (target && (target.id !== current?.id || target.mtime > (current?.mtime ?? 0))) void load(target.id);
    });
  });
  es.addEventListener("model", (e) => onModelEvent(JSON.parse((e as MessageEvent).data)));
  es.onerror = () => {
    connected = false;
    renderStatus();
  };
}

async function screenshot(): Promise<string> {
  await settle();
  if (!viewer || !viewer.ready) throw new Error("kein Modell geladen");
  const res = await viewer.getImage("cadview");
  const url = res.dataUrl as string;
  // the canvas is transparent - put it on the page background
  const img = new Image();
  img.src = url;
  await img.decode();
  const c = document.createElement("canvas");
  c.width = img.width;
  c.height = img.height;
  const ctx = c.getContext("2d")!;
  ctx.fillStyle = getComputedStyle(stage).backgroundColor || "#ffffff";
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.drawImage(img, 0, 0);
  return c.toDataURL("image/png");
}

async function downloadPng() {
  const url = await screenshot();
  const a = document.createElement("a");
  a.href = url;
  a.download = `${(current?.id ?? "cadview").replace("/", "_")}.png`;
  a.click();
}

// ---------------------------------------------------------------- agent API

function needViewer(): Viewer {
  if (!viewer || !viewer.ready) throw new Error("kein Modell geladen");
  return viewer;
}

function info() {
  const v = viewer && viewer.ready ? viewer : null;
  return {
    id: current?.id ?? null,
    follow,
    error,
    connected,
    kind: current?.doc.meta.kind ?? null,
    bbox: current?.doc.meta.bbox ?? null,
    created: current?.doc.meta.created_iso ?? null,
    script: current?.doc.meta.script ?? null,
    triangles: current?.doc.meta.triangles ?? 0,
    bytes: current?.bytes ?? 0,
    loadMs: current?.loadMs ?? null,
    parts: current?.parts ?? [],
    camera: v
      ? { position: v.getCameraPosition(), target: v.getCameraTarget(), zoom: v.getCameraZoom(), ortho: v.getOrtho() }
      : null,
  };
}

function strip(r: unknown) {
  if (!r || typeof r !== "object") return r;
  const { type: _a, subtype: _b, tool_type: _c, ...rest } = r as Record<string, unknown>;
  return rest;
}

const cad = {
  /** Resolves when the current model is loaded and a frame is drawn; returns info(). */
  async ready() {
    await settle();
    if (viewer?.ready) viewer.update(true, false);
    await frame();
    return info();
  },
  info,
  async list() {
    return refreshList();
  },
  async open(id: string) {
    await openModel(id);
    return cad.ready();
  },
  async follow(flag = true) {
    await setFollow(flag);
    return cad.ready();
  },
  view(name: ViewName) {
    needViewer().setView(name, false);
    return info().camera;
  },
  camera(c?: { position?: Vector3Tuple; target?: Vector3Tuple; zoom?: number; quaternion?: QuaternionTuple }) {
    const v = needViewer();
    if (c) v.setCameraLocationSettings(c.position ?? null, c.quaternion ?? null, c.target ?? null, c.zoom ?? null);
    return info().camera;
  },
  ortho(flag = true) {
    needViewer().setOrtho(flag);
    return flag;
  },
  /** clip({index, normal, value, caps}) - keeps points p with dot(normal, p) + value >= 0. clip(null) ends clipping. */
  clip(c: { index?: 0 | 1 | 2; normal?: Vector3Tuple; value?: number; caps?: boolean; helpers?: boolean;
    intersection?: boolean } | null) {
    const v = needViewer();
    if (c === null) {
      v.resetClip();
      v.setActiveTab("tree");
      return null;
    }
    v.setActiveTab("clip");
    const i = c.index ?? 0;
    if (c.normal) v.setClipNormal(i, c.normal, c.value ?? null);
    else if (c.value !== undefined) v.setClipSlider(i, c.value);
    if (c.caps !== undefined) v.setClipObjectColorCaps(c.caps);
    if (c.helpers !== undefined) v.setClipPlaneHelpers(c.helpers);
    if (c.intersection !== undefined) v.setClipIntersection(c.intersection);
    return { index: i, normal: v.getClipNormal(i), value: v.getClipSlider(i) };
  },
  /** explode(true|false) or explode(0..1) for a partial explosion. */
  explode(x: boolean | number = true) {
    const v = needViewer();
    v.setExplode(x !== false && x !== 0);
    if (typeof x === "number" && x > 0) v.setRelativeTime(Math.min(1, x));
    return x;
  },
  /** Show/hide every part whose path contains the substring; returns the matched paths. */
  visibility(sub: string, flag: boolean) {
    const v = needViewer();
    const states = v.getStates();
    const val: VisibilityValue = flag ? 1 : 0;
    const change: Record<string, VisibilityState> = {};
    for (const [k, s] of Object.entries(states)) {
      if (k.includes(sub)) change[k] = [s[0] === 3 ? 3 : val, s[1] === 3 ? 3 : val];
    }
    if (Object.keys(change).length) v.setStates(change);
    return Object.keys(change);
  },
  transparent(flag = true) {
    needViewer().setTransparent(flag);
    return flag;
  },
  blackEdges(flag = true) {
    needViewer().setBlackEdges(flag);
    return flag;
  },
  /** Mesh-based properties of e.g. "/Group/Halter/faces/faces_3", "/Group/Halter/edges/edges_0" or "/Group/Halter". */
  props(id: string) {
    return strip(needViewer().meshBackend.properties(id));
  },
  distance(id1: string, id2: string, center = false) {
    return strip(needViewer().meshBackend.distance(id1, id2, center));
  },
  screenshot,
  download: downloadPng,
  /** ISO explorer: cad.iso.catalog(), cad.iso.show({cls, type, size, length?, thread?}), cad.iso.current() */
  iso: null as unknown as ReturnType<typeof initIso>,
};

declare global {
  interface Window {
    cad: typeof cad;
    tcv: Viewer | null;
  }
}
window.cad = cad;
Object.defineProperty(window, "tcv", { get: () => viewer, configurable: true });

// ---------------------------------------------------------------- boot

// ---------------------------------------------------------------- tabs: models | ISO parts

const iso = initIso($<HTMLElement>("#pane-iso"), { open: openModel, message: setMessage });
cad.iso = iso;

function setTab(tab: string) {
  if (tab !== "iso") tab = "models";
  for (const b of document.querySelectorAll<HTMLButtonElement>(".tabs button")) {
    b.classList.toggle("active", b.dataset.tab === tab);
  }
  $<HTMLElement>("#pane-models").hidden = tab !== "models";
  $<HTMLElement>("#pane-iso").hidden = tab !== "iso";
  if (tab === "iso") void iso.load();
  try {
    localStorage.setItem("cadview.tab", tab);
  } catch {
    /* storage unavailable */
  }
}
for (const b of document.querySelectorAll<HTMLButtonElement>(".tabs button")) {
  b.addEventListener("click", () => setTab(b.dataset.tab!));
}
let savedTab = "models";
try {
  savedTab = localStorage.getItem("cadview.tab") ?? "models";
} catch {
  /* storage unavailable */
}
setTab(params.get("tab") ?? savedTab);

followEl.addEventListener("change", () => void setFollow(followEl.checked));
searchEl.addEventListener("input", renderList);
$<HTMLButtonElement>("#png").addEventListener("click", () => void downloadPng().catch((e) => setMessage(String(e), "error")));
$<HTMLButtonElement>("#collapse").addEventListener("click", () => {
  const c = document.body.classList.toggle("collapsed");
  try {
    localStorage.setItem("cadview.collapsed", c ? "1" : "0");
  } catch {
    /* storage unavailable */
  }
  requestAnimationFrame(resize);
});
try {
  if (localStorage.getItem("cadview.collapsed") === "1") document.body.classList.add("collapsed");
} catch {
  /* storage unavailable */
}
let resizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = window.setTimeout(resize, 100);
});
setInterval(() => renderList(), 30000); // keep the "vor x min" labels fresh
sidebar.hidden = !UI;

const boot = (async () => {
  try {
    await refreshList();
  } catch (e) {
    setMessage(`Server nicht erreichbar: ${(e as Error).message}`, "error");
    error = "server unreachable";
    return;
  }
  const target = pinned ?? newest()?.id ?? null;
  if (target) await load(target);
  else setMessage("Noch keine Modelle – ein Skript mit show() ausführen.");
  renderStatus();
})();
busy = Promise.allSettled([busy, boot]);
connect();
