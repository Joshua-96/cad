"""ISO explorer: metric standard parts from bd_warehouse (screws, nuts, washers, heat-set inserts, bearings).

catalog() lists what is available (imperial/ASME types and sizes are left out), make(spec) builds one part, writes
it as projects/_iso/exports/<key>.tcv for the viewer and returns its key dimensions plus a build123d snippet,
export(spec, "step"|"stl") writes a file for download. The server calls these in a worker thread; OCC is not
thread safe, so everything runs under one lock.
"""
import inspect
import os
import re
import threading

from .api import PROJECTS, show

PROJECT = "_iso"
EXPORTS = os.path.join(PROJECTS, PROJECT, "exports")
STEEL, BRASS = "#b9c0c8", "#c9a43a"

# (group, class name, German name); order = order in the explorer
CLASSES = [
    ("Schrauben", "SocketHeadCapScrew", "Zylinderschraube Innensechskant"),
    ("Schrauben", "CounterSunkScrew", "Senkschraube"),
    ("Schrauben", "ButtonHeadScrew", "Flachkopfschraube Innensechskant"),
    ("Schrauben", "ButtonHeadWithCollarScrew", "Flachkopfschraube mit Bund"),
    ("Schrauben", "PanHeadScrew", "Flachkopfschraube Schlitz/Torx"),
    ("Schrauben", "PanHeadWithCollarScrew", "Linsenschraube mit Bund"),
    ("Schrauben", "CheeseHeadScrew", "Zylinderkopfschraube Schlitz/Kreuz/Torx"),
    ("Schrauben", "RaisedCheeseHeadScrew", "Linsenkopfschraube Kreuz"),
    ("Schrauben", "RaisedCounterSunkOvalHeadScrew", "Linsensenkschraube"),
    ("Schrauben", "HexHeadScrew", "Sechskantschraube"),
    ("Schrauben", "HexHeadWithFlangeScrew", "Sechskantschraube mit Flansch"),
    ("Schrauben", "SetScrew", "Gewindestift"),
    ("Schrauben", "ShoulderScrew", "Passschraube"),
    ("Muttern", "HexNut", "Sechskantmutter"),
    ("Muttern", "UnchamferedHexagonNut", "Sechskantmutter ohne Fase"),
    ("Muttern", "HexNutWithFlange", "Sechskantmutter mit Flansch"),
    ("Muttern", "SquareNut", "Vierkantmutter"),
    ("Muttern", "DomedCapNut", "Hutmutter"),
    ("Scheiben", "PlainWasher", "Unterlegscheibe"),
    ("Scheiben", "ChamferedWasher", "Unterlegscheibe mit Fase"),
    ("Scheiben", "CheeseHeadWasher", "Scheibe für Zylinderschrauben"),
    ("Scheiben", "InternalToothLockWasher", "Zahnscheibe innen"),
    ("Gewindeeinsätze", "HeatSetNut", "Einschmelzmutter (Heat-Set-Insert)"),
    ("Wälzlager", "SingleRowDeepGrooveBallBearing", "Rillenkugellager"),
    ("Wälzlager", "SingleRowCappedDeepGrooveBallBearing", "Rillenkugellager abgedichtet"),
    ("Wälzlager", "SingleRowAngularContactBallBearing", "Schrägkugellager"),
    ("Wälzlager", "SingleRowCylindricalRollerBearing", "Zylinderrollenlager"),
    ("Wälzlager", "SingleRowTaperedRollerBearing", "Kegelrollenlager"),
]
# the DIN number most shops still sell these under
DIN_ALIAS = {
    "iso4762": "DIN 912", "iso10642": "DIN 7991", "iso4032": "DIN 934", "iso4035": "DIN 439",
    "iso7089": "DIN 125-A", "iso7090": "DIN 125-B", "iso7091": "DIN 126", "iso7092": "DIN 433",
    "iso7093": "DIN 9021", "iso7094": "DIN 440", "iso4026": "DIN 913", "iso4014": "DIN 931", "iso4017": "DIN 933",
    "iso2009": "DIN 963", "iso2010": "DIN 964", "iso7046": "DIN 965", "iso7047": "DIN 966", "iso1207": "DIN 84",
    "iso1580": "DIN 85", "iso7045": "DIN 7985",
}
TYPE_NAMES = {"CNCKitchen": "CNC Kitchen", "SKT": "SKF-Maßreihen"}

_lock = threading.RLock()
_catalog = None


def _classes():
    import bd_warehouse.bearing as bearing
    import bd_warehouse.fastener as fastener

    return {name: getattr(fastener, name, None) or getattr(bearing, name) for _, name, _ in CLASSES}


def _kind(cls):
    import bd_warehouse.bearing as bearing
    import bd_warehouse.fastener as fastener

    for kind, base in (("screw", fastener.Screw), ("nut", fastener.Nut), ("washer", fastener.Washer),
                       ("bearing", bearing.Bearing)):
        if issubclass(cls, base):
            return "insert" if cls.__name__ == "HeatSetNut" else kind
    raise TypeError(cls)


def norm_label(t):
    m = re.fullmatch(r"(iso|din)(\d+)(?:_(\d+))?", t)
    if m:
        return f"{m[1].upper()} {m[2]}" + (f"-{m[3]}" if m[3] else "")
    return TYPE_NAMES.get(t, t)


def _metric_type(t):
    return not t.lower().startswith(("asme", "openbuilds"))


def catalog():
    """[{group, cls, name, kind, types: [{type, label, alias, sizes}]}], metric ISO/DIN types and sizes only."""
    global _catalog
    if _catalog is not None:
        return _catalog
    with _lock:
        classes = _classes()
        out = []
        for group, name, title in CLASSES:
            cls = classes[name]
            types = []
            for t in sorted(cls.types(), key=lambda t: (not t.startswith("iso"), norm_label(t))):
                if not _metric_type(t):
                    continue
                sizes = [s for s in cls.sizes(t) if s.startswith("M")]
                if sizes:
                    types.append({"type": t, "label": norm_label(t), "alias": DIN_ALIAS.get(t), "sizes": sizes})
            if types:
                out.append({"group": group, "cls": name, "name": title, "kind": _kind(cls), "types": types})
        _catalog = out
        return out


def _entry(cls_name):
    for e in catalog():
        if e["cls"] == cls_name:
            return e
    raise ValueError(f"unbekannte Bauform {cls_name!r}")


def _check(spec):
    e = _entry(spec.get("cls"))
    t = next((t for t in e["types"] if t["type"] == spec.get("type")), None)
    if t is None:
        raise ValueError(f"Norm {spec.get('type')!r} gibt es für {e['name']} nicht")
    if spec.get("size") not in t["sizes"]:
        raise ValueError(f"Größe {spec.get('size')!r} gibt es in {t['label']} nicht")
    return e, t


def _nominal(size):
    """'M4-0.7' -> 4.0, 'M8-22-7' (bearing d-D-B) -> 8.0"""
    return float(re.match(r"M([\d.]+)", size)[1])


def _build(cls, kind, spec, length):
    params = inspect.signature(cls.__init__).parameters
    kw = {}
    if "simple" in params:
        kw["simple"] = not spec.get("thread")
    if kind == "bearing":
        return cls(spec["size"], bearing_type=spec["type"])
    if kind == "screw":
        return cls(spec["size"], length, fastener_type=spec["type"], **kw)
    return cls(spec["size"], fastener_type=spec["type"], **kw)


def _lengths(cls, spec):
    """Nominal lengths of a screw size (bd_warehouse only knows them on an instance)."""
    for probe in sorted(cls.nominal_length_range.get(spec["type"], []) + [10.0, 20.0, 30.0],
                        key=lambda x: abs(x - 3 * _nominal(spec["size"]))):
        try:
            s = cls(spec["size"], probe, fastener_type=spec["type"], simple=True)
        except Exception:
            continue
        return [float(x) for x in (s.nominal_lengths or [probe])]
    raise ValueError(f"keine Länge für {spec['size']} gefunden")


def _r(x, nd=2):
    return None if x is None else round(float(x), nd)


def _dims(part, kind, spec):
    d = []

    def add(label, value, unit="mm"):
        if value is not None and value != "" and not (not isinstance(value, str) and float(value) <= 0):
            d.append({"label": label, "value": value if isinstance(value, str) else _r(value), "unit": unit})

    if kind in ("screw", "nut", "insert", "washer"):
        d_, _, pitch = spec["size"].partition("-")
        add("Gewinde", f"{d_} × {pitch.split('-')[0]}" if pitch else d_, "")
    if kind == "screw":
        add("Länge", part.length)
        add("Kopf-Ø", getattr(part, "head_diameter", None))
        add("Kopfhöhe", getattr(part, "head_height", None))
        if "a" in part.screw_data:
            add("Senkwinkel", f"{part.screw_data['a']:g}°", "")
        add("Gewindelänge", getattr(part, "thread_length", None))
    if kind in ("nut", "insert"):
        add("Höhe", part.nut_thickness)
    if kind == "nut":
        add("Eckmaß", part.nut_diameter)
        if "s" in part.nut_data:
            add("Schlüsselweite", part.nut_data["s"])
    if kind == "insert":
        from bd_warehouse.fastener import read_drill_sizes

        nd = part.nut_data
        add("Außen-Ø (Rändel)", nd.get("s"))
        drill = str(nd.get("drill", "")).strip()
        add("Loch-Ø laut Hersteller", read_drill_sizes().get(drill))
        add("Mindestwand", nd.get("material_thickness"))
        if str(nd.get("part", "")).strip():
            add("Artikel", str(nd["part"]).strip(), "")
    if kind == "washer":
        add("Außen-Ø", getattr(part, "washer_diameter", None))
        add("Dicke", getattr(part, "washer_thickness", None))
    if kind in ("screw", "nut", "washer"):
        holes = getattr(part, "clearance_hole_diameters", None) or {}
        for k, lab in (("Close", "fein"), ("Normal", "mittel"), ("Loose", "grob")):
            add(f"Durchgangsloch {lab}", holes.get(k))
    if kind in ("screw", "nut"):
        taps = getattr(part, "tap_hole_diameters", None) or {}
        add("Kernloch (weich)", taps.get("Soft"))
        add("Kernloch (hart)", taps.get("Hard"))
    if kind == "bearing":
        bd = part.bearing_dict
        add("Bezeichnung", str(bd.get("Designation", "")).strip() or None, "")
        add("Innen-Ø d", bd.get("d"))
        add("Außen-Ø D", bd.get("D"))
        add("Breite B", bd.get("B", bd.get("T")))
        add("dyn. Tragzahl C", bd.get("C"), "kN")
        add("stat. Tragzahl C0", bd.get("C0"), "kN")
    return d


def _snippet(e, spec, length):
    cls, t, size = e["cls"], spec["type"], spec["size"]
    module = "bearing" if e["kind"] == "bearing" else "fastener"
    thread = ", simple=False" if spec.get("thread") else ""
    if e["kind"] == "screw":
        hole = "ClearanceHole"
        lines = [f"from bd_warehouse.fastener import {cls}, {hole}, TapHole",
                 f"screw = {cls}(\"{size}\", {length:g}, \"{t}\"{thread})",
                 "# in BuildPart, an Locations(...):",
                 f"# {hole}(screw, fit=\"Normal\", depth=...)   # Durchgangsloch inkl. Senkung/Kopf",
                 "# TapHole(screw, depth=...)                   # Kernloch für Gewinde"]
    elif e["kind"] == "insert":
        lines = [f"from bd_warehouse.fastener import {cls}, InsertHole",
                 f"insert = {cls}(\"{size}\", \"{t}\"{thread})",
                 "# in BuildPart, an Locations(...):",
                 "# InsertHole(insert, depth=...)"]
    elif e["kind"] == "bearing":
        lines = [f"from bd_warehouse.bearing import {cls}, PressFitHole",
                 f"bearing = {cls}(\"{size}\", \"{t}\")",
                 "# in BuildPart: PressFitHole(bearing, interference=0.025, fit=\"Normal\")"]
    else:
        var = "nut" if e["kind"] == "nut" else "washer"
        lines = [f"from bd_warehouse.{module} import {cls}",
                 f"{var} = {cls}(\"{size}\", \"{t}\"{thread})"]
    return "\n".join(lines)


def _key(e, spec, length):
    bits = [e["cls"], spec["type"], spec["size"]]
    if length is not None:
        bits.append(f"{length:g}")
    if spec.get("thread"):
        bits.append("gewinde")
    return re.sub(r"[^A-Za-z0-9_.-]", "_", "_".join(bits))


def _resolve(spec):
    """-> (catalog entry, type entry, class, length or None, key)"""
    e, t = _check(spec)
    cls = _classes()[e["cls"]]
    length = lengths = None
    if e["kind"] == "screw":
        lengths = _lengths(cls, spec)
        want = spec.get("length")
        if want in (None, ""):
            want = 3 * _nominal(spec["size"])
        length = min(lengths, key=lambda x: abs(x - float(want)))
    return e, t, cls, length, lengths, _key(e, spec, length)


def _title(e, t, spec, length):
    size = spec["size"].split("-")[0]
    if e["kind"] == "bearing":
        return f"{e['name']} {'×'.join(spec['size'][1:].split('-'))}"
    if e["kind"] == "insert":
        return f"{t['label']} {size}×{spec['size'].split('-', 2)[-1]}"
    return f"{t['label']} {size}" + (f"×{length:g}" if length is not None else "")


def make(spec):
    """Build the part, write projects/_iso/exports/<key>.tcv; returns id, dims, snippet, lengths."""
    with _lock:
        e, t, cls, length, lengths, key = _resolve(spec)
        part = _build(cls, e["kind"], spec, length)
        title = _title(e, t, spec, length)
        path = os.path.join(EXPORTS, key + ".tcv")
        if not os.path.exists(path):
            show(part, names=[title], colors=[BRASS if e["kind"] == "insert" else STEEL],
                 name=key, project=PROJECT, quiet=True)
        bb = part.bounding_box()
        return {
            "id": f"{PROJECT}/{key}", "key": key, "title": title, "name": e["name"], "kind": e["kind"],
            "norm": t["label"], "alias": t["alias"], "length": length, "lengths": lengths,
            "size": [_r(bb.size.X), _r(bb.size.Y), _r(bb.size.Z)], "dims": _dims(part, e["kind"], spec),
            "snippet": _snippet(e, spec, length),
        }


def export(spec, fmt):
    """Write the part as STEP or STL next to its preview; -> (path, download file name)."""
    from build123d import export_step, export_stl

    if fmt not in ("step", "stl"):
        raise ValueError("Format step oder stl")
    with _lock:
        e, t, cls, length, _, key = _resolve(spec)
        path = os.path.join(EXPORTS, f"{key}.{fmt}")
        if not os.path.exists(path):
            os.makedirs(EXPORTS, exist_ok=True)
            part = _build(cls, e["kind"], spec, length)
            (export_step if fmt == "step" else export_stl)(part, path)
        nice = re.sub(r"[^A-Za-z0-9_.-]+", "_", _title(e, t, spec, length).replace("×", "x")).strip("_")
        return path, f"{nice}.{fmt}"
