"""Exercise embedded Python, Node, native engines and runtime without developer PATH."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import shutil
import tempfile

def run(cmd,env,cwd,data=None):
    return subprocess.run([str(x) for x in cmd],env=env,cwd=cwd,input=data,text=True,encoding="utf-8",
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,check=True).stdout

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("portable",type=Path);p.add_argument("--require-native527",action="store_true");p.add_argument("--public",action="store_true");a=p.parse_args()
    root=(a.portable/"runtime").resolve(strict=True);app=root/"app";ref=root/"reference-mania-hub"
    python=root/"python/python.exe";node=root/"node/node.exe"
    env=dict(os.environ,ETTERNA_TRACKER_BUNDLE=str(root))
    env["PATH"]=str(Path(os.environ["SystemRoot"])/"System32")
    for key in ("PYTHONHOME","PYTHONPATH","NODE_OPTIONS","NODE_PATH","MANIAHUB_THEORETICAL_RATE_ENGINE"):
        env.pop(key,None)
    run([python,"-B","-c","from tracker.bundled_runtime import verify_bundle; verify_bundle(); import PIL.Image,sqlite3,multiprocessing"],env,app)
    run([node,app/"scripts/replay-judge.mjs",ref,"--self-test"],env,app)
    # Simulate a portable reference directory on the user's temp volume
    # (typically C: on Windows when the Actions checkout is on D:).
    # Keep the actual Node executable and cwd on the original bundle volume.
    with tempfile.TemporaryDirectory(prefix="tracker-reference-") as temp:
        alternate=Path(temp).resolve()/"runtime with spaces"
        alternate.mkdir()
        alternate_ref=alternate/"reference-mania-hub"
        shutil.copytree(ref,alternate_ref)
        alt_env=dict(env,ETTERNA_TRACKER_BUNDLE=str(alternate))
        run([node,app/"scripts/replay-judge.mjs",alternate_ref,"--self-test"],alt_env,app)
        request={"clock":"unshifted_song_ms","key_count":4,"chart_category":"rice",
            "rate":1,"od":5,"global_offset":0,"header_modifiers":"nomods",
            "notes":[[0,1000,None]],"events":[{"column":0,"is_press":True,"song_seconds":1},
                {"column":0,"is_press":False,"song_seconds":1.01}]}
        replies=run([node,app/"scripts/replay-judge.mjs",alternate_ref],alt_env,app,
            json.dumps({"operation":"health"})+"\n"+json.dumps(request)+"\n").splitlines()
        if len(replies)!=2 or json.loads(replies[0]).get("status")!="ready":
            raise ValueError("Cross-volume replay judge handshake failed")
        score=json.loads(replies[1])
        if score.get("error") or score.get("accuracy_percent")!=100:
            raise ValueError("Cross-volume replay simulation failed")
    run([node,app/"scripts/player-dan-reference.mjs",ref,"--self-test"],env,app)
    env["PYTHON"]=str(python)
    run([node,app/"scripts/verified-clears-reference.mjs",ref],env,app)
    notes=[[i%4,i*90,None] for i in range(1200)]
    ssr=json.loads(run([root/"engines/etterna-ssr-engine.exe"],env,app,json.dumps({"notes":notes,"rate":1,"goals":[0.93,0.98]})+"\n"))
    if ssr.get("error") or "rows" not in ssr:raise ValueError("Bundled SSR engine failed")
    text="osu file format v14\n\n[General]\nMode:3\n\n[Metadata]\nTitle:Tracker\nArtist:Tracker\nVersion:4K\n\n[Difficulty]\nCircleSize:4\nOverallDifficulty:8\n\n[TimingPoints]\n0,500,4,2,0,100,1,0\n\n[HitObjects]\n"+ "".join(f"{64+128*c},192,{t},1,0,0:0:0:0:\n" for c,t,_ in notes)
    dan=json.loads(run([root/"engines/etterna-dan-engine.exe"],env,app,json.dumps({"osu_text":text,"expected_notes":notes,"od":8,"rate":1})+"\n"))
    if dan.get("error") or dan.get("upstream_revision")!="ed96e5341fa5d73d13dbccbb2556c1aedee14a68":raise ValueError("Bundled Dan engine failed")
    manifest=json.loads((root/"bundle-manifest.json").read_text(encoding="utf-8"))
    staged=manifest.get("native527_staging")
    if a.public and (staged is not None or (root/"engines/etterna-native-engine.exe").exists()):raise ValueError("Experimental engine in public build")
    if a.require_native527 and staged is None:raise ValueError("Native 527 staging required; ordinary portable smoke is not enough")
    if staged is not None:
        if staged.get("runtime_enabled") is not False:raise ValueError("Unexpected native runtime staging policy")
        native=root/"engines/etterna-native-engine.exe"
        run([python,"-B","-m","scripts.native_mina_portable_smoke","--engine",native,"--sha256",staged["sha256"]],env,app)
        print("Native 527 staged executable smoke passed; runtime activation remains disabled.")
    theory=root/"engines/etterna-dan-theoretical.exe"
    if theory.is_file():
        request={"osu_text":text,"expected_notes":notes,"od":8,"rate":3.0,"theoretical_rate":True}
        verdict=json.loads(run([theory],env,app,json.dumps(request)+"\n"))
        if verdict.get("error") or verdict.get("theoretical_rate") is not True:raise ValueError("Bundled theoretical engine failed")
    with tempfile.TemporaryDirectory(prefix="tracker-portable-smoke-") as temp:
        db=Path(temp)/"desktop.db"
        # No user profile or existing data. Controller bootstraps private test settings.
        env["USERPROFILE"]=temp;env["HOME"]=temp;env["LOCALAPPDATA"]=str(Path(temp)/"local")
        run([a.portable.resolve()/"Etterna-Tracker.exe","--runtime-check"],env,Path(temp))
        env.pop("ETTERNA_ROOT",None)
        response=run([python,"-B","-u","-m","tracker.desktop_runtime","serve","--db",db],env,app,
                     json.dumps({"command":"settings","args":{}})+"\n")
        settings=json.loads(response.splitlines()[0])
        if not settings.get("ok") or Path(settings["data"]["engine"])!=root/"engines/etterna-dan-engine.exe":
            raise ValueError("Production bootstrap failed")
        if a.public:
            commands=[{"command":"health","args":{}},{"command":"recommended","args":{}},{"command":"personal_model","args":{}}]
            raw=run([python,"-B","-u","-m","tracker.desktop_api","serve","--db",db],env,app,
                    "".join(json.dumps(c)+"\n" for c in commands))
            replies=[json.loads(line) for line in raw.splitlines()]
            if len(replies)!=3 or not replies[0].get("ok") or replies[0]["data"].get("ok") or any(x.get("ok") for x in replies[1:]):
                raise ValueError("Public health/experimental boundary check failed")
            if db.exists():raise ValueError("Read-only API created a database before first import")
        spawn=Path(temp)/"spawn_test.py"
        spawn.write_text("import multiprocessing as m\nfrom tracker.bundled_runtime import node_binary\nif __name__=='__main__':\n with m.get_context('spawn').Pool(1) as pool:\n  assert pool.apply(node_binary).endswith('node.exe')\n",encoding="utf-8")
        run([python,"-B",spawn],env,app)
    run([python,"-B","-c","from tracker.bundled_runtime import verify_bundle; verify_bundle()"],env,app)
    print("Portable dependency smoke passed (developer PATH removed).")
if __name__=="__main__":main()
