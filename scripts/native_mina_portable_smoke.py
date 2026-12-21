"""Run actual native service and cache with bundled Python and stripped PATH."""
import argparse
from pathlib import Path
import tempfile
from tracker.bundled_runtime import sha,bundle_root
from .native_mina_audit import smoke
from .native_mina_service import NativeMinaService

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--engine",type=Path,required=True);p.add_argument("--sha256",required=True)
    a=p.parse_args();root=bundle_root();engine=a.engine.resolve(strict=True)
    if root is None or engine!=(root/"engines/etterna-native-engine.exe").resolve(strict=True) or not engine.is_relative_to(root):
        raise ValueError("Expected native binary within verified runtime")
    if sha(engine)!=a.sha256 or not smoke(engine)["passed"]:raise ValueError("Native executable smoke failed")
    rows=[[1<<(i%4),i*.09] for i in range(1200)]
    specs=[{"command":"ssr","rate":1.,"goals":[.9,.93,.965,.98]},{"command":"msd","rates":[.7,1.,2.]}]
    with tempfile.TemporaryDirectory(prefix="tracker-native527-smoke-") as tmp:
        config={"mina_engine":"native527","mina527_sha256":a.sha256,"mina527_cache":True,"root":str(root)}
        db=Path(tmp)/"desktop.db"
        with NativeMinaService(db,config,engine=engine) as service:
            cold=service.calculate_rows(rows,specs)
            warm=service.calculate_rows(rows,specs)
            if (cold["results"]!=warm["results"] or cold["rows_sha256"]!=warm["rows_sha256"]
                or warm["cache"]["hits"]<2 or warm["cache"]["misses"]!=0
                or cold["production_enabled"] is not False or warm["production_enabled"] is not False):
                raise ValueError("Native bundled service/cache mismatch")
    print("Native service, multi-goal SSR, MSD and exact cache replay passed (test-only).")
if __name__=="__main__":main()
