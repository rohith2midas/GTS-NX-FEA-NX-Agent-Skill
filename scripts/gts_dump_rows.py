# python dump.py <file.gts> <record> [key ...] [--all]   -> every column of the chosen rows, decoded heuristically
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gtstable as gt
def show(b,w=None):
    if len(b)==0: return "<empty>"
    if len(b)>=32 and len(b)%2==0:
        s=b.decode("utf-16le","ignore").split(chr(0))[0]
        if len(s)>=2 and all(31<ord(c)<0x3000 for c in s): return repr(s)
    if len(b)%8==0 and len(b)<=8*64:
        d=struct.unpack("<%dd"%(len(b)//8),b)
        if all((x==0 or 1e-12<abs(x)<1e15) for x in d) and any(x!=0 for x in d) and not all(float(x).is_integer() and abs(x)<1e-300 for x in d):
            i=struct.unpack("<%di"%(len(b)//4),b)
            if not all(abs(v)<1e7 for v in i): return "d"+str([round(x,6) for x in d][:16])
    if len(b)%4==0:
        i=struct.unpack("<%di"%(len(b)//4),b)
        nz=[v for v in i if v]
        if len(i)>24: return "i[%d] %s ... nonzero %d"%(len(i),list(i[:24]),len(nz))
        return "i"+str(list(i))
    return "bytes[%d] %s"%(len(b),b[:24].hex())
if __name__=="__main__":
    f=gt.GtsFile(sys.argv[1]); t=f.table(sys.argv[2]); args=[a for a in sys.argv[3:] if not a.startswith("--")]
    keys=[int(a) for a in args] or t.keys()[:3]
    print(sys.argv[2],"rows",t.n,"keys",t.keys()[:40],"problems",t.problems)
    for k in keys:
        r=t.row(k); print("--- key",k)
        for cn,kind,w in t.cols:
            v=r[cn]
            if "--all" not in sys.argv and v.strip(b"\x00")==b"" : continue
            print("   %-58s %s%-4d %s"%(cn,kind[0],w,show(v)))
