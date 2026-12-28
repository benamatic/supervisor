"""Exercise grouped final QA and its repair decision on an isolated two-case fixture."""
import json
from pathlib import Path
import tempfile
import time
import uuid
import qa_lab as lab


def main():
    lab.LAB.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="loop-",dir=lab.LAB))
    print(root,flush=True)
    loop = {"project":uuid.uuid4().hex}
    seen = set()
    for case in ("broken","settings"):
        record = dict(case="loop-"+case,started=lab.g.utc(),directory=str(root/"project"),
                      route="ordinary",project=loop["project"],expected="failed" if case=="broken" else "passed")
        start = time.monotonic()
        try:
            lab.trial(case,0,record,loop=loop)
            cycle = Path(record["cycle"])
            group = lab.read(cycle/"evidence/desktop-batch.json")
            invocations = [lab.read(p) for p in sorted(cycle.glob("qa-*.invocation.json"))]
            record["usage"] = [r.get("usage") for r in invocations]
            record["phases"]=[]
            for i,invocation in enumerate(invocations,1):
                spec=lab.read(cycle/f"qa-{i}.schema.json")
                label="plan" if "cases" in spec["properties"] else "review" if "judgments" in spec["properties"] else "other"
                events=[json.loads(line) for line in (cycle/f"qa-{i}.events.jsonl").read_text(encoding="utf8").splitlines() if line.strip().startswith("{")]
                record["phases"].append(dict(phase=label,seconds=round(invocation["seconds"],2),
                    turns=sum(e.get("type")=="turn.completed" for e in events),
                    commands=sum(e.get("type")=="item.completed" and e.get("item",{}).get("type")=="command_execution" for e in events)))
            if [p["phase"] for p in record["phases"]]!=["plan","review"]:
                raise ValueError("Missing grouped plan or review")
            if not record["cleanup"] or record["calls"]!=len(invocations) or record["calls"]!=2:
                raise ValueError("Resource or invocation budget mismatch")
            target = {"CA":record["expected"],"CB":"passed"}
            if record["results"]!=target or record["observed"]!=record["expected"]:
                raise ValueError("Unexpected case results")
            if len(group["cases"])!=2 or group["candidate"]!=record["candidate"]:
                raise ValueError("Missing grouped case or candidate mismatch")
            for row in group["cases"]:
                if row["status"]!=target.pop(row["id"]) or not row["checkpoints"]:
                    raise ValueError("Missing individual checkpoint")
                checks=row["checkpoints"]
                failed=row["status"]=="failed"
                if {r["trial"] for r in checks}!=({1,2} if failed else {1}):
                    raise ValueError("Missing independent replay")
                if sum(r["status"]=="mismatch" for r in checks)!=(2 if failed else 0):
                    raise ValueError("Wrong number of contradictions")
                if not failed and any(r["status"]!="matched" or not r["screenshot"] for r in checks):
                    raise ValueError("Incomplete observation")
                for ref in row["evidence"]:
                    if ref["sha256"] in seen:
                        raise ValueError("Observation reused")
                    seen.add(ref["sha256"])
                if not row["evidence"]:
                    raise ValueError("Missing receipt")
            if record["rounds"]!=1 or record["routing"]!=("repair" if case=="broken" else None):
                raise ValueError("Wrong repair decision")
            if case=="broken":
                broken = (cycle/"stage/desk.py").read_text()
                original = record["candidate"]
                if [r["id"] for r in loop["state"]["sprints"]["A"]["defects"]]!=["CA"]:
                    raise ValueError("Repair wrongly scoped")
            elif (record["candidate"]==original or
                  (cycle/"stage/desk.py").read_text()!=broken.replace("        pass\n","        file.write_text(field.get())\n")):
                raise ValueError("Unexpected fixture change")
        except Exception as exc:
            record["error"]=str(exc)
            raise
        finally:
            record["seconds"]=round(time.monotonic()-start,2)
            with (root/"ledger.jsonl").open("a",encoding="utf8") as stream:
                print(json.dumps(record),file=stream)
            print({k:record.get(k) for k in ("case","results","calls","routing","seconds","error")},flush=True)


if __name__=="__main__":
    main()
