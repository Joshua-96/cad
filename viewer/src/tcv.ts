// Reader for the .tcv preview format written by cadview/fmt.py (see there for the layout).
// Arrays become typed-array views on the fetched ArrayBuffer - nothing is copied.

export interface TcvMeta {
  id: string;
  project: string;
  name: string;
  kind: "brep" | "mesh";
  script: string | null;
  created: number;
  created_iso: string;
  bbox: BBox | null;
  parts: string[];
  triangles: number;
  data_version: number;
  generator: Record<string, string | number>;
}

export interface BBox {
  xmin: number;
  xmax: number;
  ymin: number;
  ymax: number;
  zmin: number;
  zmax: number;
}

export interface TcvDoc {
  format: "tcv";
  version: number;
  meta: TcvMeta;
  config: Record<string, unknown>;
  data: { instances?: unknown[]; shapes: Record<string, unknown> };
}

const MAGIC = "TCVB";
export const FORMAT_VERSION = 1;

interface BufRef {
  offset: number;
  length: number;
  dtype: string;
  shape: number[];
}

export function parseTcv(buf: ArrayBuffer): TcvDoc {
  if (buf.byteLength < 16) throw new Error("Datei zu kurz");
  const dv = new DataView(buf);
  const magic = String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3));
  if (magic !== MAGIC) throw new Error("keine .tcv-Datei");
  const version = dv.getUint32(4, true);
  if (version !== FORMAT_VERSION) throw new Error(`.tcv-Version ${version}, erwartet ${FORMAT_VERSION}`);
  const jsonLen = dv.getUint32(8, true);
  const base = 16 + jsonLen;
  if (base > buf.byteLength) throw new Error("Header abgeschnitten");
  const doc = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 16, jsonLen)));

  const view = (ref: BufRef): Float32Array | Uint32Array => {
    const start = base + ref.offset;
    const bytes = ref.length * 4;
    if (start + bytes > buf.byteLength) throw new Error("Datenblock abgeschnitten");
    switch (ref.dtype) {
      case "float32":
        return new Float32Array(buf, start, ref.length);
      case "int32":
      case "uint32":
        // three-cad-viewer's own decoder reads int32 as Uint32Array as well (indices, counts, types).
        return new Uint32Array(buf, start, ref.length);
      default:
        throw new Error(`dtype ${ref.dtype} nicht unterstützt`);
    }
  };

  const walk = (o: unknown): unknown => {
    if (Array.isArray(o)) return o.map(walk);
    if (o !== null && typeof o === "object") {
      const rec = o as Record<string, unknown>;
      const keys = Object.keys(rec);
      if (keys.length === 1 && keys[0] === "$buf") return view(rec.$buf as BufRef);
      for (const k of keys) rec[k] = walk(rec[k]);
      return rec;
    }
    return o;
  };
  doc.data = walk(doc.data);
  return doc as TcvDoc;
}
