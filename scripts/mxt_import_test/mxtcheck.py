import sys, re, collections, math

def expand(lst):
    """Expand midas list syntax: '1to4 7 10to20by5'"""
    out = []
    for tok in lst.split():
        m = re.fullmatch(r'(\d+)to(\d+)(?:by(\d+))?', tok)
        if m:
            a, b, s = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
            out.extend(range(a, b + 1, s))
        elif tok.isdigit():
            out.append(int(tok))
        else:
            out.append(('BAD', tok))
    return out

def load(path):
    secs = collections.OrderedDict()   # name -> list of (lineno, text) ; multiple occurrences appended with index
    order = []
    cur = None
    with open(path, 'r', encoding='latin-1', newline='') as f:
        raw = f.read()
    lines = raw.split('\n')
    buf = ''
    bufstart = None
    for i, ln in enumerate(lines, 1):
        s = ln.rstrip('\r')
        if s.startswith('*'):
            name = re.match(r'\*([A-Za-z0-9\-_]+)', s).group(1)
            cur = (name, i, s, [])
            order.append(cur)
            continue
        if cur is None:
            continue
        t = s.split(';')[0] if not s.lstrip().startswith(';') else ''
        if not t.strip():
            continue
        if bufstart is None:
            bufstart = i
        if t.rstrip().endswith('\\'):
            buf += t.rstrip()[:-1] + ' '
            continue
        buf += t
        cur[3].append((bufstart, buf))
        buf = ''
        bufstart = None
    return lines, order

def main(path):
    print('#' * 70)
    print('FILE:', path)
    lines, order = load(path)
    print('total lines:', len(lines), ' max line length:', max(len(l) for l in lines))
    longest = max(range(len(lines)), key=lambda k: len(lines[k]))
    print('  longest line no:', longest + 1)
    def get(name):
        return [o for o in order if o[0] == name]

    # NODES
    nodes = {}
    dup = 0
    for o in get('NODE'):
        for ln, t in o[3]:
            p = [x.strip() for x in t.split(',')]
            if len(p) != 4:
                print('  NODE bad field count line', ln, t)
                continue
            n = int(p[0])
            if n in nodes: dup += 1
            nodes[n] = tuple(float(x) for x in p[1:])
    print('NODES:', len(nodes), 'id range', min(nodes), max(nodes), 'dups', dup)
    xs = [v[0] for v in nodes.values()]; ys = [v[1] for v in nodes.values()]; zs = [v[2] for v in nodes.values()]
    print('  bbox X[%g,%g] Y[%g,%g] Z[%g,%g]' % (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)))
    # coincident nodes
    cc = collections.Counter((round(v[0], 4), round(v[1], 4), round(v[2], 4)) for v in nodes.values())
    print('  coincident node locations (>1 node at same xyz):', sum(1 for k, v in cc.items() if v > 1))

    mats = set(); secs = set(); thks = set()
    for o in get('MATERIAL'):
        for ln, t in o[3]: mats.add(int(t.split(',')[0]))
    for o in get('SECTION'):
        for ln, t in o[3]:
            p = t.split(',')
            if p[0].strip().isdigit() and len(p) > 5: secs.add(int(p[0]))
    for o in get('THICKNESS'):
        for ln, t in o[3]:
            p = t.split(',')
            if p[0].strip().isdigit(): thks.add(int(p[0]))
    print('MAT ids', sorted(mats), 'SECT ids', sorted(secs), 'THK ids', sorted(thks))

    # ELEMENTS
    elems = {}
    probs = collections.Counter()
    examples = collections.defaultdict(list)
    used_nodes = set()
    combos = collections.Counter()
    def note(k, ln, t):
        probs[k] += 1
        if len(examples[k]) < 5: examples[k].append((ln, t.strip()))
    for o in get('ELEMENT'):
        for ln, t in o[3]:
            p = [x.strip() for x in t.split(',')]
            e = int(p[0]); ty = p[1]
            if e in elems: note('dup elem id', ln, t)
            m, pr = int(p[2]), int(p[3])
            if m not in mats: note('undefined material', ln, t)
            if ty in ('BEAM', 'TRUSS', 'TENSTR', 'COMPTR'):
                nn = [int(p[4]), int(p[5])]
                if pr not in secs: note('undefined section', ln, t)
                if nn[0] == nn[1]: note('beam same node', ln, t)
                elif all(n in nodes for n in nn):
                    a, b = nodes[nn[0]], nodes[nn[1]]
                    L = math.dist(a, b)
                    if L < 1e-6: note('zero-length beam', ln, t)
            elif ty in ('PLATE', 'PLSTRS', 'WALL', 'PLSTRN', 'AXISYM'):
                nn = [int(x) for x in p[4:8]]
                if pr not in thks: note('undefined thickness', ln, t)
                nz = [n for n in nn if n != 0]
                if len(nz) < 3: note('plate <3 nodes', ln, t)
                if len(set(nz)) != len(nz): note('plate repeated node', ln, t)
                if 0 in nn[:3]: note('plate zero in first 3', ln, t)
                combos[(ty, 'tri' if len(nz) == 3 else 'quad', 'iSUB=' + p[8] if len(p) > 8 else 'nosub')] += 1
                nn = nz
                if all(n in nodes for n in nn):
                    P = [nodes[n] for n in nn]
                    # area
                    def cross(a, b, c):
                        u = [b[i] - a[i] for i in range(3)]; v = [c[i] - a[i] for i in range(3)]
                        return (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
                    c1 = cross(P[0], P[1], P[2]); A = 0.5 * math.sqrt(sum(x*x for x in c1))
                    if len(P) == 4:
                        c2 = cross(P[0], P[2], P[3]); A += 0.5 * math.sqrt(sum(x*x for x in c2))
                    if A < 1e-8: note('zero-area plate', ln, t)
            else:
                note('other element type ' + ty, ln, t); nn = []
            for n in nn:
                if n not in nodes: note('undefined node ref', ln, t)
                used_nodes.add(n)
            elems[e] = (ty, m, pr, nn)
    tc = collections.Counter(v[0] for v in elems.values())
    print('ELEMENTS:', len(elems), dict(tc), 'id range', min(elems), max(elems))
    print('  plate shape/sub combos:', dict(combos))
    print('  mat/prop usage:', dict(collections.Counter((v[0], v[1], v[2]) for v in elems.values())))
    print('  free (unused) nodes:', len(set(nodes) - used_nodes))
    for k, v in probs.items():
        print('  PROBLEM:', k, v, examples[k])

    # generic reference checks
    def chk_nodes(sec, col=0):
        bad = 0; ex = []; cnt = 0
        for o in get(sec):
            for ln, t in o[3]:
                p = t.split(',')
                for n in expand(p[col]):
                    cnt += 1
                    if isinstance(n, tuple) or n not in nodes:
                        bad += 1
                        if len(ex) < 5: ex.append((ln, n))
        print('%s: %d node refs, %d bad %s' % (sec, cnt, bad, ex))
    def chk_elems(sec, col=0):
        bad = 0; ex = []; cnt = 0
        for o in get(sec):
            for ln, t in o[3]:
                p = t.split(',')
                for n in expand(p[col]):
                    cnt += 1
                    if isinstance(n, tuple) or n not in elems:
                        bad += 1
                        if len(ex) < 5: ex.append((ln, n))
        print('%s: %d elem refs, %d bad %s' % (sec, cnt, bad, ex))
    for s in ('CONSTRAINT', 'SPRING', 'CONLOAD'):
        chk_nodes(s)
    for s in ('PRESSURE', 'BEAMLOAD', 'DOMAIN-ELEMENT'):
        chk_elems(s)
    # RIGIDLINK
    for o in get('RIGIDLINK'):
        for ln, t in o[3]:
            p = t.split(',')
            mn = int(p[0]); sl = expand(p[2])
            print('  RIGIDLINK master', mn, 'in nodes' if mn in nodes else 'MISSING', 'slaves', sl, ['ok' if s in nodes else 'MISSING' for s in sl])
    # spring nodes: constraint overlap
    spr = collections.Counter(); sprfn = collections.Counter(); sprtypes = collections.Counter(); nf = collections.Counter()
    for o in get('SPRING'):
        for ln, t in o[3]:
            p = [x.strip() for x in t.split(',')]
            for n in expand(p[0]): spr[n] += 1
            sprtypes[p[1]] += 1; nf[len(p)] += 1
            if p[1] == 'MULTI': sprfn[p[7]] += 1
    print('SPRING types', dict(sprtypes), 'field counts', dict(nf), 'distinct nodes', len(spr), 'distinct functions', len(sprfn), 'fn id range', (min(map(int, sprfn)), max(map(int, sprfn))) if sprfn else None)
    con = set()
    for o in get('CONSTRAINT'):
        for ln, t in o[3]:
            con.update(expand(t.split(',')[0]))
    print('CONSTRAINT nodes', len(con), ' overlap with spring nodes:', len(con & set(spr)))
    rl_slaves = set()
    # GROUP
    for o in get('GROUP'):
        for ln, t in o[3]:
            p = t.split(',')
            ns = expand(p[1]); es = expand(p[2])
            bn = [n for n in ns if isinstance(n, tuple) or n not in nodes]
            be = [e for e in es if isinstance(e, tuple) or e not in elems]
            print('  GROUP %-12s nodes %5d (bad %d %s) elems %5d (bad %d %s) NF=%d len=%d' % (p[0].strip(), len(ns), len(bn), bn[:4], len(es), len(be), be[:4], len(p), len(t)))
    # load cases
    st = []
    for o in get('STLDCASE'):
        for ln, t in o[3]: st.append(t.split(',')[0].strip())
    use = [o[2].split(',')[1].strip() for o in get('USE-STLD')]
    print('STLDCASE', st, 'USE-STLD', use, 'unknown:', [u for u in use if u not in st])
    # story
    for o in get('STORY'):
        print('STORY rows', len(o[3]), 'levels', [t.split(',')[1].strip() for ln, t in o[3]])
    zs_set = sorted(set(round(z, 4) for z in zs))
    print('distinct Z levels:', len(zs_set), zs_set[:12], '...', zs_set[-5:])
    print('section list in order:')
    for o in order:
        print('   %6d  %-20s rows=%d' % (o[1], o[0], len(o[3])))

for p in sys.argv[1:]:
    main(p)
