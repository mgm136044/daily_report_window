"""Read every file under the given folders in parallel so later reads are warm."""
import os,sys,time
from concurrent.futures import ThreadPoolExecutor
t=time.time()
files=[os.path.join(d,n) for r in sys.argv[1:] for d,_,ns in os.walk(r) for n in ns]
def rd(p):
    try:
        with open(p,'rb') as h: return len(h.read())
    except OSError: return 0
with ThreadPoolExecutor(32) as e: total=sum(e.map(rd,files))
print(len(files),'files',total>>20,'MB',round(time.time()-t,1),'s')
