"""Read large GTS NX result files (*.nfxp, hundreds of MB to several GB) without loading them.

Written for the London energy pile thermal-stress run (4 GB, 30 Nov 2026). `nfxp.py` reads the
whole file into memory and splits increments at "TOTAL TRANSLATION", which does not suit a run
that mixes heat and stress subcases. This module memory-maps the file, indexes every result block
once (about 50 s for 4 GB; pass a cache path to keep the index as JSON), and hands back the
leading values of a block.

    import nfxp_big
    r = nfxp_big.Big(path_nfxp, cache="index.json")
    grid, elems = nfxp_big.read_mec_mesh(path_mec)          # {node: (x, y, z)}, {elem: (pid, [nodes])}
    for kind, blocks in r.runs("TEMPERATURE", "T3 TRANSLATION"):
        ...                                                   # consecutive blocks of one kind = one subcase
    t = r.values(block, n_nodes)                              # first n float32 values of the block

What was observed in that file (one case only - check again on the next one):
- Nodal blocks hold one float32 per ACTIVE node, in node-ID order, and may be followed by other
  bytes before the next label, so always pass the expected count; do not trust the gap size.
  Stress subcases: active nodes = nodes of the elements active in that stress step.
  Heat subcases: every node of every mesh set activated so far (elements "removed" in a later
  stage stay in the heat step), plus one extra node per convection face from the stage that
  activates convection (they come last).
- Heat blocks per step: APPLIED HEAT FLOW, SPC HEAT FLOW, TEMPERATURE, THERMAL GRADIENT-*, ...
  Stress blocks per step start with TOTAL TRANSLATION.
- Transient subcases end with 3 envelope blocks per component (requested by MINMAX in the deck),
  after the time-step blocks. Stress steps store every time step; heat steps stored every 10th
  step and the last one (31 steps -> 4 stored). Steady stress steps store only the final increment.
- Element blocks are split by element shape and material family (soil-type materials, including a
  Drucker-Prager interface, separately from structural elastic ones), each in element-ID order.
- Node numbers printed in the .log result summary ("MAXIMUM TRANSLATION ... (T3:910)") did not
  match the peak locations found here by GRID id; locate peaks from the result blocks instead.
"""
import itertools
import json
import mmap
import os
import re

import numpy as np

LABEL = re.compile(rb"[A-Z][A-Z0-9_\-]*(?: [A-Z0-9_\-]+)* {10,}\x00")
HEADER = 72


class Big:
    def __init__(self, path, cache=None):
        self._f = open(path, "rb")
        self.mm = mmap.mmap(self._f.fileno(), 0, access=mmap.ACCESS_READ)
        if cache and os.path.exists(cache):
            self.blocks = json.load(open(cache))
        else:
            offs = []
            for m in LABEL.finditer(self.mm):
                field = m.end() - 80
                offs.append((field, self.mm[field:field + 79].decode("ascii", "replace").strip()))
            self.blocks = []
            for i, (off, label) in enumerate(offs):
                end = (offs[i + 1][0] - HEADER) if i + 1 < len(offs) else len(self.mm)
                self.blocks.append([label, off + 80, (end - off - 80) // 4])     # label, data offset, gap in float32
            if cache:
                json.dump(self.blocks, open(cache, "w"))

    def runs(self, *labels):
        """Consecutive blocks with the same label, in file order: [(label, [block, ...]), ...]."""
        seq = [b for b in self.blocks if b[0] in labels]
        return [(k, list(g)) for k, g in itertools.groupby(seq, key=lambda b: b[0])]

    def values(self, block, count):
        return np.frombuffer(self.mm, dtype="<f4", count=count, offset=block[1]).astype(float)


def read_mec_mesh(path):
    """GRID, CHEXA (8 nodes over two lines) and CPENTA from a solver deck."""
    grid, elems = {}, {}
    lines = open(path, errors="replace").read().splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("GRID"):
            p = [s.strip() for s in ln.split(",")]
            grid[int(p[1])] = (float(p[3]), float(p[4]), float(p[5]))
        elif ln.startswith(("CHEXA", "CPENTA")):
            p = [s.strip() for s in ln.split(",")]
            ids = [int(s) for s in p[3:] if s]
            if ln.startswith("CHEXA"):
                ids += [int(s) for s in lines[i + 1].split(",")[1:] if s.strip()]
                i += 1
            elems[int(p[1])] = (int(p[2]), ids)
        i += 1
    return grid, elems


def active_nodes(elems, pids):
    return sorted({n for pid, ns in elems.values() if pid in pids for n in ns})
