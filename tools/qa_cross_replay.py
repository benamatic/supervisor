"""Read-only evidence checks for the cross-provider lab. No engine or guest calls."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct

from qa_cross_lab import CASES, PROVIDERS, desktop_readings, lab, objective, score
from qa_cross_input import TOOLS, REPEAT, action, prepare


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_turn(run, assignment, frame, index, row, snapshot, previous, objective_text):
    base = run/f"qa-{index+1}"
    inv = lab.read(base.with_suffix(".invocation.json"))
    require(inv["terminal"] and inv["exit_code"] == 0 and inv["assignment_id"] == assignment,
            "Unfinished or misbound QA turn")
    for key,suffix in (("events",".events.jsonl"), ("process",".process.json"),
                       ("prompt",".prompt.txt"), ("stderr",".stderr.log")):
        require(inv[key] == lab.sr.file_ref(base.with_suffix(suffix)), "Changed invocation file "+key)
    require(lab.read(base.with_suffix(".process.json"))["state"]=="released", "Unreleased worker")
    desktop_readings.check_events(base.with_suffix(".events.jsonl"))
    require(frame.name==row["frame"]==snapshot["frame"] and digest(frame)==row["sha256"]==snapshot["sha256"],
            "Stale or changed frame")
    w,h = struct.unpack(">II",frame.read_bytes()[16:24])
    packet = json.loads(base.with_suffix(".prompt.txt").read_text(encoding="utf8").split("\nASSIGNMENT:\n",1)[1])
    require(set(packet)=={"width","height","history","tools","objective","untrusted_visible_controls","turns_remaining"}
            and packet["untrusted_visible_controls"]==snapshot["controls"] and packet["tools"] in (TOOLS,[*TOOLS,REPEAT])
            and packet["objective"]==objective_text and (packet["width"],packet["height"])==(w,h)
            and packet["turns_remaining"]==30-index, "Unexpected QA context")
    def public(turn):
        # The production reference encoder substitutes an opaque ID for each hash.
        return {k:v for k,v in turn.items() if k!="sha256"}
    require(list(map(public,previous))==list(map(public,packet["history"])), "Discontinuous QA history")
    answer = {k:row[k] for k in ("verdict","observation","command")}
    for suffix in (".response.json",".result.json"):
        require(lab.read(base.with_suffix(suffix))==answer, "Changed QA response")
    if row.get("response")=="sent":
        if REPEAT in packet["tools"]:
            cmd, rejected = prepare(row["command"], w, h, previous)
            require(not rejected, "Input did not satisfy the repeat guard")
        else:
            cmd = action(row["command"],w,h)
        require(row["verdict"]=="continue" and cmd and cmd[0]!="wait", "Unattributed input")
    return inv["seconds"]


def check_attempt(folder, record):
    home = folder/f'{record["seed"]}-{record["case"]}'
    require(home.resolve()==Path(record["directory"]) and lab.read(home/"attempt.json")==record, "Changed summary")
    require(record["closed"] and record["status"]=="pass" and record["corroborated"]
            and not record["false_positive"] and record["verdict"]=="passed", "Missing corroborated result")
    require(record["objective"]==objective(record["case"], record["seed"]), "Changed objective")
    run, = (home/"agency/intakes/lab/profile/state/runs").iterdir()
    assignment = lab.read(run/"assignment.json")
    require(assignment["department"]=="qa" and assignment["candidate"]["manifest_sha256"]
            ==record["candidate"]==digest(run/"candidate.json"), "Wrong candidate or role")
    for name,sha in lab.read(run/"candidate.json")["files"].items():
        require(name in ("desk.py","Desk.cs","index.html") and digest(run/"stage"/name)==sha,
                "Changed candidate")
    turns = lab.read(home/"history.json")
    timeline = lab.read(home/"timeline.json")
    require(len(turns)==len(list(run.glob("*.invocation.json")))==record["turns"]
            and score(record,turns,timeline), "Uncorroborated claim or extra invocation")
    stats = Counter(turns=len(turns),attempts=1)
    if record.get("capture_errors"):
        stats["capture_retries"] = len(record["capture_errors"])
    for i,turn in enumerate(turns):
        stats["qa_seconds"] += check_turn(run,assignment["assignment_id"],home/f"{i:02}.png",i,
                                          turn,timeline[i],turns[:i],record["objective"])
        stats[turn.get("response","final")] += 1
    return stats


def verify(folder, partial=False):
    rows = lab.read(folder/"results.json")
    provider, = {r["provider"] for r in rows}
    require(provider in PROVIDERS and len({r["build"] for r in rows})==1, "Mixed campaigns")
    require(len({r["lease"] for r in rows})==len(rows), "Duplicate session")
    if not partial:
        require(len(rows)==15 and {(r["case"],r["seed"]) for r in rows}
                =={(case,seed) for case in CASES for seed in range(5)}, "Incomplete campaign")
        require(len(list(folder.glob("*/attempt.json")))==15,"Unexpected attempt")
    stats = Counter()
    for row in rows:
        stats.update(check_attempt(folder,row))
    return dict(provider=provider,model=rows[0]["model"],build=rows[0]["build"],**stats)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders",type=Path,nargs="+")
    parser.add_argument("--partial",action="store_true",help="Check finished rows only. Does not qualify a campaign.")
    args = parser.parse_args()
    for folder in args.folders:
        print(json.dumps(verify(folder.resolve(strict=True),args.partial)))
