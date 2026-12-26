"""Create isolated offline prediction files without consulting gold labels."""
import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CHANNELS = ("voice","sms","telegram","playground")

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_part(archive, rows, part, release=False, bridge=False):
    with tempfile.TemporaryDirectory(prefix="adapter-") as tmp:
        folder = Path(tmp).resolve()
        job, out = folder/"job.json", folder/"result.jsonl"
        job.write_text(json.dumps(dict(rows=rows, out=str(out), release=release, bridge=bridge)))
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-c", str(archive/"pyproject.toml"), "-xq",
             "-p", "no:cacheprovider", "--disable-warnings", "--tb=short", str(HERE/"adapter_replay.py")],
            cwd=archive, env={"HOME":"/tmp", "PATH":"/usr/bin:/bin", "PYTHONPATH":".:tests",
                              "REPLAY_JOB":str(job), "PYTHON_DOTENV_DISABLED":"1"}, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError((proc.stdout+proc.stderr)[-2100:])
        results = [json.loads(t) for t in out.read_text().splitlines()]
        if [(r["id"],r["channel"]) for r in rows] != [(r["id"],r["channel"]) for r in results]:
            raise ValueError("shard order or coverage changed")
        print(f"shard {part} completed {len(results)} cases", flush=True)
        return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("inputs",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--workers",type=int,default=3)
    p.add_argument("--parity",action="store_true")
    p.add_argument("--release",action="store_true",
                   help="Compare release fields and explicitly finish each open parity case after the last turn")
    p.add_argument("--bridge", action="store_true",
                   help="Include CallBridge transcript grouping and deduplication in the release parity run")
    p.add_argument("--needs-more-info-events",type=Path,
                   help="Replay review_requested operations as the archive's needs_more_info reviewer decision")
    args = p.parse_args()
    if args.bridge and not args.release:
        p.error("--bridge requires --release")
    if args.release and (not args.parity or sha(args.inputs) != sha(HERE/"parity.jsonl")):
        p.error("--release requires --parity and the frozen parity.jsonl")
    source = [json.loads(t) for t in args.inputs.read_text().splitlines()]
    if len({s["id"] for s in source}) != len(source):
        p.error("Duplicate input ID")
    rows = []
    for s in source:
        if not set(s) <= ({"id","turns","language","profile"} if args.parity else {"id","turns","channel","language"}):
            p.error("Unexpected fields in inputs")
        if not args.parity and s["channel"] not in CHANNELS:
            p.error("Unknown primary channel")
        for k in CHANNELS if args.parity else [s["channel"]]:
            rows.append({**s,"channel":k})
    if args.needs_more_info_events:
        if args.parity:
            p.error("Review events are only accepted on primary input streams")
        indexed={r["id"]:r for r in rows}
        for line in args.needs_more_info_events.read_text().splitlines():
            e=json.loads(line)
            r=indexed[e["id"]]
            n=e["after_turn"]
            if e["event"]!="review_requested" or not 1<=n<=len(r["turns"]) or n in r.get("review_turns",[]):
                p.error("Invalid review event")
            r.setdefault("review_turns",[]).append(n)
    workers = max(1,min(args.workers,len(rows)))
    archive = args.archive.resolve()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(run_part, archive, rows[i::workers], i, args.release, args.bridge) for i in range(workers)]
        chunks = [j.result() for j in jobs]
    results = [chunks[i%workers][i//workers] for i in range(len(rows))]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text("".join(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n" for r in results))
    meta = dict(archive=archive.name, inputs=sha(args.inputs), predictions=sha(args.output),
                workers=workers, parity=args.parity, conversations=len(source), replays=len(results),
                hashes={str(f):sha(archive/f) for f in ["app/detection/prefilter.py","tests/test_phase6_parity.py",
                                                       "tests/test_v3_orch_support.py"]})
    if args.bridge:
        meta["voice_adapter"] = "CallBridge"
        meta["hashes"]["app/voice/bridge.py"] = sha(archive/"app/voice/bridge.py")
    if args.release:
        meta.update(release=True, runner={f:sha(HERE/f) for f in ("adapter_replay.py","replay.py")})
        if (archive/"READY").is_file():
            meta["snapshot"] = (archive/"READY").read_text().strip()
    if args.needs_more_info_events:
        meta.update(review_proxy="needs_more_info", review_events=sha(args.needs_more_info_events),
                    requested_reviews=sum(len(r.get("review_turns",[])) for r in rows),
                    applied_reviews=sum(len(r.get("reviews",[])) for r in results))
    args.output.with_suffix(".meta.json").write_text(json.dumps(meta,indent=2)+"\n")
    print("completed",archive.name,args.output.name,len(results))

if __name__=="__main__":
    main()
