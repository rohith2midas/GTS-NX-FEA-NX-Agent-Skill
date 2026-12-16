# Minimal free-field reader for a GTS NX solver deck: cards as lists of fields (continuations joined).
import re
def cards(path):
    out=[]; cur=None; bulk=False
    for line in open(path,encoding="utf-8",errors="replace"):
        line=line.rstrip("\n")
        if not bulk:
            if line.startswith("BEGIN BULK"): bulk=True
            continue
        if not line.strip() or line.startswith("$"): continue
        if line[0] in " ,":
            if cur is not None: cur.extend(f.strip() for f in line.split(",")[1:])
            continue
        cur=[f.strip() for f in line.split(",")]; out.append(cur)
    return out
def header(path):
    h=[]
    for line in open(path,encoding="utf-8",errors="replace"):
        if line.startswith("BEGIN BULK"): break
        h.append(line.rstrip("\n"))
    return h
