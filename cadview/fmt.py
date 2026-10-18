"""The .tcv preview file: one binary file per model, read by the browser without copying.

Layout (all little-endian):
    0   4s   magic b"TCVB"
    4   u32  format version (FORMAT_VERSION)
    8   u32  length of the JSON header in bytes (padded with spaces to a multiple of 8)
    12  u32  reserved (0)
    16  ...  UTF-8 JSON header
    ..  ...  binary section: raw typed arrays, each starting on an 8-byte boundary

The header is {"format": "tcv", "version": 1, "meta": {...}, "config": {...}, "data": {...}}. "data" is the
ocp_tessellate {instances, shapes} tree (three-cad-viewer protocol, shapes["version"] = data_version) in which every
numpy array is replaced by {"$buf": {"offset", "length", "dtype", "shape"}}: offset in bytes from the start of the
binary section, length in elements, dtype float32 / int32 / uint32. The browser turns those into typed-array views
on the fetched ArrayBuffer.
"""
import json
import os
import struct
import time

import numpy as np

MAGIC = b"TCVB"
FORMAT_VERSION = 1
_PREFIX = struct.Struct("<4sIII")
_ALIGN = 8


def _pad(n):
    return (-n) % _ALIGN


def _as_supported(a):
    """float -> float32, signed int -> int32, unsigned/bool -> uint32 (the three dtypes the viewer reads)."""
    a = np.asarray(a)
    if a.dtype.kind == "f":
        dt = np.float32
    elif a.dtype.kind == "i":
        dt = np.int32
    elif a.dtype.kind in "ub":
        dt = np.uint32
    else:
        raise TypeError(f"unsupported array dtype {a.dtype}")
    return np.ascontiguousarray(a, dtype=np.dtype(dt).newbyteorder("<"))


def _json_default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if hasattr(o, "value") and hasattr(type(o), "__members__"):      # Enum
        return o.value
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def encode(header, data):
    """Header dict + data tree with numpy arrays -> bytes of a .tcv file."""
    blobs, offset = [], 0

    def walk(obj):
        nonlocal offset
        if isinstance(obj, np.ndarray):
            arr = _as_supported(obj)
            ref = {"offset": offset, "length": int(arr.size), "dtype": arr.dtype.name, "shape": list(arr.shape)}
            raw = arr.tobytes()
            blobs.append(raw)
            blobs.append(b"\0" * _pad(len(raw)))
            offset += len(raw) + _pad(len(raw))
            return {"$buf": ref}
        if isinstance(obj, dict):
            return {str(k): walk(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [walk(v) for v in obj]
        return obj

    doc = dict(header)
    doc["format"] = "tcv"
    doc["version"] = FORMAT_VERSION
    doc["data"] = walk(data)
    text = json.dumps(doc, default=_json_default, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * _pad(len(text))
    return b"".join([_PREFIX.pack(MAGIC, FORMAT_VERSION, len(text), 0), text, *blobs])


def decode(buf, copy=False):
    """Bytes of a .tcv file -> header dict with numpy arrays in "data" (views on buf unless copy=True)."""
    magic, version, n, _ = _PREFIX.unpack_from(buf, 0)
    if magic != MAGIC:
        raise ValueError("not a .tcv file")
    if version != FORMAT_VERSION:
        raise ValueError(f".tcv format version {version}, expected {FORMAT_VERSION}")
    start = _PREFIX.size + n
    doc = json.loads(bytes(buf[_PREFIX.size:start]).decode("utf-8"))

    def walk(obj):
        if isinstance(obj, dict):
            ref = obj.get("$buf")
            if isinstance(ref, dict) and len(obj) == 1:
                a = np.frombuffer(buf, dtype=np.dtype(ref["dtype"]).newbyteorder("<"), count=ref["length"],
                                  offset=start + ref["offset"]).reshape(ref["shape"])
                return a.copy() if copy else a
            return {k: walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [walk(v) for v in obj]
        return obj

    doc["data"] = walk(doc["data"])
    return doc


def read(path, copy=True):
    with open(path, "rb") as fh:
        return decode(fh.read(), copy=copy)


def write(path, header, data, retries=40):
    """Write atomically: temp file next to the target, then os.replace.

    On Windows the replace fails while a reader (the server) has the old file open, so it is retried for a while."""
    payload = encode(header, data)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, f".{os.path.basename(path)}.{os.getpid()}.tmp")
    with open(tmp, "wb") as fh:
        fh.write(payload)
    for i in range(retries):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if i == retries - 1:
                os.remove(tmp)
                raise
            time.sleep(0.05)
    return len(payload)
