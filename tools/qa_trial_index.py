"""Produce a shareable index of disposable local trials without machine paths."""
import hashlib
import json
from pathlib import Path
import re
import tempfile

LAB=Path(tempfile.gettempdir())/"supervisor-qa-lab"


def clean(value):
    if isinstance(value,str):
        return re.sub(r"(?i)[a-z]:[\\/][^\n]+", "<local path>", value)
    if isinstance(value,list):
        return [clean(x) for x in value]
    if isinstance(value,dict):
        return {k:clean(v) for k,v in value.items()}
    return value


def receipt(ref,base):
    source=Path(ref["path"]).resolve()
    if not source.is_relative_to(base.resolve()):
        raise ValueError("Receipt outside fixture")
    payload=source.read_bytes()
    if hashlib.sha256(payload).hexdigest()!=ref["sha256"]:
        raise ValueError("Receipt changed")
    return json.loads(payload)


def index(record):
    result={k:record[k] for k in ("case","seed","pin","build","candidate","started","expected",
        "observed","results","seconds","calls","cleanup","routing","rounds","phases","usage",
        "verified","error") if k in record}
    cycle=Path(record["cycle"]) if "cycle" in record else None
    if not cycle:
        return result
    report=cycle/"evidence/qualification.json"
    if report.exists():
        data=json.loads(report.read_text(encoding="utf8"))
        result["audio_endpoints"]=data["audio"]
        result["attempts"]={}
        for name,rows in data["results"].items():
            for row in rows:
                if "error" in row:
                    row["error"]=row["error"].strip().splitlines()[-1][:180]
                for pair in row.get("checks",[]):
                    for i,v in enumerate(pair):
                        if isinstance(v,str) and ":\\" in v:
                            pair[i]=Path(v).name
            result["attempts"][name]=rows
    batch=cycle/"evidence/desktop-batch.json"
    if batch.exists():
        data=json.loads(batch.read_text(encoding="utf8"))
        for case in data["cases"]:
            if case["status"]=="passed":
                case["reason"]="All measured assertions matched and QA accepted the observation."
            for ref in case["evidence"]:
                observed=receipt(ref,cycle.parent.parent)
                for trial,native in enumerate(observed.get("native_refs",[]),1):
                    run,=receipt(native,cycle.parent.parent)["results"]
                    readings=run["receipt"]["visual_results"]
                    for cp in case["checkpoints"]:
                        if cp["trial"]!=trial or cp["status"]=="not_run":
                            continue
                        actual=readings[cp["step"]-1]
                        if cp["screenshot"]!=actual["screenshot_sha256"]:
                            raise ValueError("Checkpoint mismatch")
                        cp["visible_fixture_text"]=re.findall(r"Welcome|Settings|Display name|Cedar|Maple|Save|Cancel",actual["actual"])
                ref.pop("path",None)
        result["group"]=data
    return clean(result)


def main():
    runs=[]
    for ledger in [LAB/"ledger.jsonl",*sorted(LAB.glob("loop-*/ledger.jsonl"))]:
        for line in ledger.read_text(encoding="utf8").splitlines():
            row=json.loads(line)
            if row["case"]=="qualify" or row["case"].startswith("loop-"):
                runs.append(index(row))
    runs.sort(key=lambda r:r["started"])
    doc=dict(scope="Isolated Windows qualification and synthetic repair trials. Single-screen target. Seed 1 is diagnostic only. Calls count QA engine invocations.",runs=runs)
    out=LAB/"qa-guest-trials.json"
    out.write_text(json.dumps(doc,indent=2)+"\n",encoding="utf8")
    print(len(runs),"runs",sum(r.get("calls",0) for r in runs),"engine calls")


if __name__=="__main__":
    main()
