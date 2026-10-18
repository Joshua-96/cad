// ISO explorer: metric standard parts (bd_warehouse) built on demand by the server (/api/iso/*) and opened
// as normal models (_iso/<key>). Panel in the sidebar plus window.cad.iso for agents.

export interface IsoType {
  type: string;
  label: string;
  alias: string | null;
  sizes: string[];
}

export interface IsoClass {
  group: string;
  cls: string;
  name: string;
  kind: "screw" | "nut" | "washer" | "insert" | "bearing";
  types: IsoType[];
}

export interface IsoSpec {
  cls: string;
  type: string;
  size: string;
  length?: number | null;
  thread?: boolean;
}

export interface IsoPart {
  id: string;
  key: string;
  title: string;
  name: string;
  kind: string;
  norm: string;
  alias: string | null;
  length: number | null;
  lengths: number[] | null;
  size: number[];
  dims: { label: string; value: number | string; unit: string }[];
  snippet: string;
}

interface Hooks {
  open: (id: string) => Promise<unknown>;
  message: (text: string | null, kind?: "error" | "info") => void;
}

const STORE = "cadview.iso";
let catalog: IsoClass[] | null = null;
let last: IsoPart | null = null;
let spec: IsoSpec | null = null;
let seq = 0;

export async function getCatalog(): Promise<IsoClass[]> {
  if (!catalog) {
    const res = await fetch("/api/iso/catalog");
    if (!res.ok) throw new Error(await res.text());
    catalog = (await res.json()) as IsoClass[];
  }
  return catalog;
}

async function make(s: IsoSpec): Promise<IsoPart> {
  const res = await fetch("/api/iso/make", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(s),
  });
  if (!res.ok) throw new Error(await res.text());
  return (await res.json()) as IsoPart;
}

export function exportUrl(s: IsoSpec, fmt: "step" | "stl") {
  const q = new URLSearchParams({ cls: s.cls, type: s.type, size: s.size, fmt });
  if (s.length) q.set("length", String(s.length));
  if (s.thread) q.set("thread", "1");
  return `/api/iso/export?${q}`;
}

/** "M4-0.7" -> "M4", "M8-1" -> "M8×1" (fine pitch), bearings "M8-22-7" -> "8×22×7", inserts as given. */
export function sizeLabel(c: IsoClass, size: string, all: string[]) {
  if (c.kind === "bearing") return size.slice(1).split("-").join("×");
  if (c.kind === "insert") return size.replace(/^(M[\d.]+)-[\d.]+-/, "$1 · ");
  const [d, p] = size.split("-");
  if (!p) return d;
  const pitches = all.filter((s) => s.split("-")[0] === d);
  if (pitches.length < 2) return d;
  const coarse = pitches.map((s) => parseFloat(s.split("-")[1])).reduce((a, b) => Math.max(a, b));
  return parseFloat(p) === coarse ? d : `${d}×${p}`;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, props: Record<string, unknown> = {},
  ...kids: (Node | string)[]) {
  const e = Object.assign(document.createElement(tag), props) as HTMLElementTagNameMap[K];
  e.append(...kids);
  return e;
}

function fmt(v: number | string) {
  return typeof v === "number" ? v.toLocaleString("de-DE", { maximumFractionDigits: 2 }) : v;
}

export function initIso(root: HTMLElement, hooks: Hooks) {
  const search = el("input", { type: "search", placeholder: "Suchen: senk, 7991, M4, insert …", className: "iso-search" });
  const normSel = el("select", { className: "iso-norm", size: 12 });
  const sizeSel = el("select");
  const lenSel = el("select");
  const lenRow = el("label", { className: "iso-row" }, "Länge ", lenSel);
  const thread = el("input", { type: "checkbox" });
  const threadRow = el("label", { className: "iso-check", title: "Echtes Gewinde (langsamer, große Dateien)" },
    thread, " Gewinde modellieren");
  const title = el("div", { className: "iso-title" });
  const dims = el("dl", { className: "iso-dims" });
  const step = el("a", { className: "iso-btn", textContent: "STEP" });
  const stl = el("a", { className: "iso-btn", textContent: "STL" });
  const copy = el("button", { className: "iso-btn", textContent: "Code kopieren" });
  const code = el("pre", { className: "iso-code" });
  const out = el("div", { className: "iso-out", hidden: true }, title, dims,
    el("div", { className: "iso-actions" }, step, stl, copy), code);
  root.append(search, normSel, el("label", { className: "iso-row" }, "Größe ", sizeSel), lenRow, threadRow, out);

  let saved: Partial<IsoSpec> & { q?: string } = {};
  try {
    saved = JSON.parse(localStorage.getItem(STORE) ?? "{}");
  } catch {
    /* storage unavailable */
  }

  const current = () => {
    const [ci, ti] = normSel.value.split(":").map(Number);
    const c = catalog![ci];
    return c ? { c, t: c.types[ti] } : null;
  };

  function fillNorms(keep?: string) {
    const q = search.value.trim().toLowerCase();
    const words = q.split(/\s+/).filter((w) => w && !/^m\d/.test(w));
    normSel.replaceChildren();
    let group: HTMLOptGroupElement | null = null;
    catalog!.forEach((c, ci) =>
      c.types.forEach((t, ti) => {
        const hay = `${c.group} ${c.name} ${c.cls} ${t.label} ${t.alias ?? ""} ${t.type}`.toLowerCase()
          .replace(/\s+(\d)/g, "$1");
        if (!words.every((w) => hay.includes(w) || hay.replace(/[^a-z0-9äöüß]/g, "").includes(w))) return;
        if (!group || group.label !== c.group) {
          group = el("optgroup", { label: c.group });
          normSel.append(group);
        }
        const alias = t.alias ? ` (${t.alias})` : "";
        group.append(el("option", { value: `${ci}:${ti}`, textContent: `${c.name} · ${t.label}${alias}` }));
      }),
    );
    const opts = [...normSel.options];
    const pick = opts.find((o) => o.value === keep) ?? opts[0];
    if (pick) pick.selected = true;
  }

  function fillSizes(prefer?: string) {
    const cur = current();
    sizeSel.replaceChildren();
    if (!cur) return;
    const m = search.value.match(/\bm(\d+(?:[.,]\d+)?)\b/i);
    const fromQuery = m ? `M${m[1].replace(",", ".")}` : null;
    for (const s of cur.t.sizes) sizeSel.append(el("option", { value: s, textContent: sizeLabel(cur.c, s, cur.t.sizes) }));
    const opts = [...sizeSel.options];
    const pick = opts.find((o) => o.value === prefer)
      ?? (fromQuery && opts.find((o) => o.value.split("-")[0] === fromQuery))
      ?? opts.find((o) => /^M4\b|^M4-/.test(o.value))
      ?? opts[Math.floor(opts.length / 2)];
    if (pick) pick.selected = true;
    const screw = cur.c.kind === "screw";
    lenRow.hidden = !screw;
    threadRow.hidden = cur.c.kind === "washer" || cur.c.kind === "bearing";
  }

  function fillLengths(p: IsoPart) {
    lenSel.replaceChildren();
    for (const l of p.lengths ?? []) lenSel.append(el("option", { value: String(l), textContent: `${fmt(l)} mm` }));
    if (p.length !== null) lenSel.value = String(p.length);
  }

  function showResult(p: IsoPart, s: IsoSpec) {
    title.textContent = `${p.name} ${p.title}` + (p.alias ? `  ·  ≈ ${p.alias}` : "");
    dims.replaceChildren(...p.dims.flatMap((d) => [
      el("dt", { textContent: d.label }),
      el("dd", { textContent: `${fmt(d.value)}${d.unit ? " " + d.unit : ""}` }),
    ]));
    step.href = exportUrl(s, "step");
    stl.href = exportUrl(s, "stl");
    code.textContent = p.snippet;
    out.hidden = false;
  }

  async function apply(keepLength: boolean) {
    const cur = current();
    if (!cur) return null;
    const s: IsoSpec = {
      cls: cur.c.cls,
      type: cur.t.type,
      size: sizeSel.value,
      length: keepLength && cur.c.kind === "screw" && lenSel.value ? Number(lenSel.value) : null,
      thread: !threadRow.hidden && thread.checked,
    };
    const my = ++seq;
    root.classList.add("busy");
    try {
      const p = await make(s);
      if (my !== seq) return p;
      s.length = p.length;
      spec = s;
      last = p;
      fillLengths(p);
      showResult(p, s);
      try {
        localStorage.setItem(STORE, JSON.stringify({ ...s, q: search.value }));
      } catch {
        /* storage unavailable */
      }
      await hooks.open(p.id);
      return p;
    } catch (e) {
      if (my === seq) hooks.message(`ISO-Teil: ${(e as Error).message}`, "error");
      throw e;
    } finally {
      if (my === seq) root.classList.remove("busy");
    }
  }

  const run = (keepLength: boolean) => void apply(keepLength).catch(() => undefined);
  search.addEventListener("input", () => {
    const keep = normSel.value;
    fillNorms(keep);
    if (normSel.value !== keep) fillSizes();
  });
  search.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      fillSizes(sizeSel.value);
      run(false);
    }
  });
  normSel.addEventListener("change", () => {
    fillSizes(sizeSel.value);
    run(false);
  });
  sizeSel.addEventListener("change", () => run(false));
  lenSel.addEventListener("change", () => run(true));
  thread.addEventListener("change", () => run(true));
  copy.addEventListener("click", () => {
    void navigator.clipboard.writeText(code.textContent ?? "").then(() => {
      copy.textContent = "kopiert ✓";
      setTimeout(() => (copy.textContent = "Code kopieren"), 1200);
    });
  });

  let loaded: Promise<void> | null = null;
  /** Load the catalog on first use and restore the last selection (without opening it). */
  function load() {
    loaded ??= getCatalog().then(() => {
      search.value = saved.q ?? "";
      fillNorms();
      const ci = catalog!.findIndex((c) => c.cls === saved.cls);
      const ti = ci >= 0 ? catalog![ci].types.findIndex((t) => t.type === saved.type) : -1;
      if (ti >= 0) fillNorms(`${ci}:${ti}`);
      fillSizes(saved.size);
      thread.checked = !!saved.thread;
      if (saved.length) lenSel.replaceChildren(el("option", { value: String(saved.length) }));
    }).catch((e) => {
      loaded = null;
      hooks.message(`ISO-Katalog: ${(e as Error).message}`, "error");
    });
    return loaded;
  }

  return {
    load,
    /** Agent API: open a part by spec, e.g. {cls: "CounterSunkScrew", type: "iso10642", size: "M4-0.7", length: 20}. */
    async show(s: IsoSpec) {
      await load();
      const ci = catalog!.findIndex((c) => c.cls === s.cls);
      const ti = ci >= 0 ? catalog![ci].types.findIndex((t) => t.type === s.type) : -1;
      if (ti < 0) throw new Error(`unbekannt: ${s.cls} / ${s.type}`);
      search.value = "";
      fillNorms(`${ci}:${ti}`);
      fillSizes(s.size);
      if (sizeSel.value !== s.size) throw new Error(`Größe ${s.size} gibt es nicht`);
      thread.checked = !!s.thread;
      lenSel.replaceChildren(el("option", { value: String(s.length ?? "") }));
      return apply(!!s.length);
    },
    catalog: getCatalog,
    current: () => ({ spec, part: last }),
  };
}
