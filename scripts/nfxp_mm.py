"""Memory-mapped version of the skill's nfxp reader (the 3D result files are 12 GB).
Same block layout: 72-byte header, 80-byte label, float32 values. Index is cached next to this script."""
import mmap
import os
import pickle
import re

import numpy as np

LABEL = re.compile(rb"[A-Z][A-Z0-9_\-]*(?: [A-Z0-9_\-]+)* {10,}\x00")
HEADER = 72
FIRST = "TOTAL TRANSLATION"


class Results:
    def __init__(self, path, cache_dir=None):
        self.f = open(path, "rb")
        self.mm = mmap.mmap(self.f.fileno(), 0, access=mmap.ACCESS_READ)
        st = os.stat(path)
        cache = None
        if cache_dir:
            cache = os.path.join(cache_dir, os.path.basename(path) + f".{st.st_size}.{int(st.st_mtime)}.idx")
            if os.path.exists(cache):
                self.increments = pickle.load(open(cache, "rb"))
                return
        offs = []
        for m in LABEL.finditer(self.mm):
            field = m.end() - 80
            offs.append((field, self.mm[field:field + 79].decode("ascii", "replace").strip()))
        blocks = []
        for i, (off, label) in enumerate(offs):
            start = off + 80
            end = (offs[i + 1][0] - HEADER) if i + 1 < len(offs) else len(self.mm)
            n, rem = divmod(end - start, 4)
            blocks.append({"label": label, "start": start, "count": n if rem == 0 else None})
        self.increments = []
        for b in blocks:
            if b["label"] == FIRST:
                self.increments.append([])
            if self.increments:
                self.increments[-1].append(b)
        if cache:
            pickle.dump(self.increments, open(cache, "wb"))

    def labels(self, inc):
        return [(b["label"], b["count"]) for b in self.increments[inc]]

    def get(self, inc, label, count=None, nth=0):
        hits = [b for b in self.increments[inc] if b["label"] == label and (count is None or b["count"] == count)]
        if len(hits) <= nth:
            raise KeyError(f"{label!r} (count {count}) not in increment {inc}")
        b = hits[nth]
        n = b["count"] if count is None else count
        return np.frombuffer(self.mm, dtype="<f4", count=n, offset=b["start"]).astype(float)
