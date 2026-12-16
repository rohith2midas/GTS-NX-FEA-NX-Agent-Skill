"""Reader for GTS NX solver result files (*.nfxp), worked out from the file itself.

Layout as observed: results are stored as blocks, one per result component per load
increment. Each block is a 72-byte header, an 80-byte label field (text padded with
spaces, one trailing zero byte), then one little-endian float32 per node or element.
Values are in the solver's units (N, m).
"""
import re

import numpy as np

LABEL = re.compile(rb"[A-Z][A-Z0-9_\-]*(?: [A-Z0-9_\-]+)* {10,}\x00")
HEADER = 72
FIRST_IN_INCREMENT = "TOTAL TRANSLATION"


class Results:
    def __init__(self, path):
        with open(path, "rb") as f:
            self.data = f.read()
        offs = []
        for m in LABEL.finditer(self.data):
            field = m.end() - 80
            offs.append((field, self.data[field:field + 79].decode("ascii", "replace").strip()))
        blocks = []
        for i, (off, label) in enumerate(offs):
            start = off + 80
            end = (offs[i + 1][0] - HEADER) if i + 1 < len(offs) else len(self.data)
            n, rem = divmod(end - start, 4)
            blocks.append({"label": label, "start": start, "count": n if rem == 0 else None})
        # split into increments at each "TOTAL TRANSLATION" block
        self.increments = []
        for b in blocks:
            if b["label"] == FIRST_IN_INCREMENT:
                self.increments.append([])
            if self.increments:
                self.increments[-1].append(b)

    def labels(self, increment):
        return [(b["label"], b["count"]) for b in self.increments[increment]]

    def get(self, increment, label, count=None, nth=0):
        """Values of one result component. `count` picks the block with that many values."""
        hits = [b for b in self.increments[increment]
                if b["label"] == label and (count is None or b["count"] == count)]
        if len(hits) <= nth:
            raise KeyError(f"{label!r} (count {count}) not found in increment {increment}")
        b = hits[nth]
        n = b["count"] if count is None else count
        return np.frombuffer(self.data, dtype="<f4", count=n, offset=b["start"]).astype(float)
