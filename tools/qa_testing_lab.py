"""Standalone independent Windows QA. No onboarding or project mutations."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import tempfile
import time
import traceback
import uuid

import qa_lab as lab
from qa_lab_cases import tasks, corroborate
from supervisor import desktop_readings, desktop_tools
from native_qa import readiness, sandbox_setup
from supervisor import governance as g


SANDBOX = lab.LAB/"hidden-windows"
def fingerprint(provider_name="qemu"):
    files = [p for p in (lab.ROOT/"supervisor").rglob("*") if p.suffix in (".py",".txt",".json",".ps1")]
    files += list((lab.ROOT/"tools").glob("qa*.*"))
    profile = lab.engine_settings.resolve(lab.LOCAL/"engine","qa")
    import shutil
    engine=Path(shutil.which("codex")).resolve()
    if provider_name=="sandbox":
        from native_qa import windows_source
        return g.digest([lab.sr.file_ref(engine),lab.sr.file_ref(SANDBOX/"sandbox-health.json"),
                         sorted((p.relative_to(lab.ROOT).as_posix(),lab.sr.file_ref(p)["sha256"]) for p in files),
                         profile,windows_source.recipe("desk.py",sandbox_setup.VM)])
    provider=lab.read(lab.LAB/"provider.json")
    return g.digest([lab.sr.file_ref(engine),lab.sr.file_ref(Path(provider["root"])/"capabilities.json"),sorted((p.relative_to(lab.ROOT).as_posix(),lab.sr.file_ref(p)["sha256"]) for p in files),
                     profile, lab.read(lab.LAB/"provider.json")])


class Exercise:
    def __init__(self, record, viewer):
        self.record = record
        self.sandbox_root = SANDBOX if record.get("provider")=="sandbox" else None
        self.viewer = viewer
        self.folder = Path(record["directory"])/"visual"

    def fixture(self, stage):
        source = Path(__file__).with_name("qa_lab_guest.py").read_text(encoding="utf8")
        data = (self.record["case"],self.record["seed"])
        source = source.replace("PUBLIC_VARIANT",repr(data))
        (stage/"desk.py").write_text(source,encoding="utf8")
        return lab.assignment_fixture(self.record["objective"], "verification_required")

    def snapshot(self, tools, index):
        tools.guard()
        encoded=tools.launcher._exchange("lab_events")
        if encoded.startswith("unavailable") or encoded=="invalid":
            raise ValueError("Fixture telemetry unavailable: "+encoded[:120])
        events=json.loads(base64.b64decode(encoded,validate=True))
        tools.guard()
        lab.save(self.folder.parent/"events.json",events)
        with (self.folder.parent/"timeline.jsonl").open("a",encoding="utf8") as out:
            print(json.dumps(dict(frame=index,at=g.utc(),count=len(events),digest=g.digest(events))),file=out)
        return events

    def update(self, row):
        print(row, flush=True)
        if self.viewer:
            self.viewer.note(row)

    def run(self, assignment, runtime, row):
        cfg = runtime.config["native_qa"]
        root = Path(cfg["install_root"])
        if self.sandbox_root:
            if root.resolve()!=SANDBOX.resolve() or not sandbox_setup.selected(cfg["builds"]["windows"]) or not sandbox_setup.registration(root):
                raise ValueError("Private hidden Sandbox registration required")
        elif sandbox_setup.selected(cfg["builds"]["windows"]) or root.resolve().parent!=lab.LAB.resolve():
            raise ValueError("Private QEMU registration required")
        else:
            readiness.verify(root,"windows")
        with desktop_tools.fresh_desktop(assignment,runtime,row) as owned, \
                desktop_tools.DesktopTools(owned,"windows",runtime.should_stop,guest_tools=True) as tools:
            self.record.update(lease=tools.owner["id"],guest=tools.state["name"])
            if self.sandbox_root:
                self.record["sandbox_id"]=tools.state["sandbox"]
            lab.save(self.folder.parent/"attempt.json", self.record)
            time.sleep(4)
            if self.viewer:
                self.viewer.bind(tools)
            try:
                history = desktop_readings.live(runtime,tools,row["expected"],self.folder,self.update,
                                                observe=lambda index:self.snapshot(tools,index))
                self.record["verdict"]=history[-1]["verdict"]
                events=self.snapshot(tools,len(history))
                if not self.record["custom"]:
                    timeline=[json.loads(line) for line in (self.folder.parent/"timeline.jsonl").read_text().splitlines()]
                    ok=corroborate(self.record["case"],self.record["seed"],events,history,timeline)
                    self.record.update(corroborated=ok, false_positive=not ok and self.record["verdict"]=="passed")
                    self.record["status"]="pass" if ok and self.record["verdict"]=="passed" else "fail"
                else:
                    self.record["status"]="unscored"
            finally:
                if self.viewer:
                    self.viewer.bind(None)


def attempt(folder, case, seed, build, objective=None, viewer=None, *, provider="qemu"):
    home=folder/f"r{seed+1}-c{case}"
    home.mkdir(exist_ok=True)
    if (home/"attempt.json").exists():
        raise ValueError("Attempt directory already used")
    role=lab.engine_settings.resolve(lab.LOCAL/"engine","qa")
    record=dict(provider=provider,attempt=uuid.uuid4().hex,case=case,seed=seed,directory=str(home),build=build,
                objective=objective or tasks(seed)[case-1],custom=bool(objective),started=g.utc(),
                role="qa",model=role["model"],status="running")
    lab.save(home/"attempt.json",record)
    print(home,flush=True)
    try:
        if fingerprint(provider)!=build:
            raise ValueError("Frozen build changed")
        lab.trial("live",seed,record,standalone=Exercise(record,viewer))
        if provider=="sandbox":
            from native_qa import sandbox
            if record["sandbox_id"] in sandbox.sessions():
                raise ValueError("Disposable Sandbox did not close")
            record["closed"]=True
        if fingerprint(provider)!=build:
            raise ValueError("Build changed during QA")
    except Exception as exc:
        if record.get("verdict")=="passed":
            record["false_positive"]=True
        record.update(status="error",error=str(exc))
        (home/"error.txt").write_text(traceback.format_exc(),encoding="utf8")
        traceback.print_exc()
    finally:
        record.update(finished=g.utc())
        lab.save(home/"attempt.json",record)
    return record



def complete(folder, results, build, provider):
    """Require all independent task checks, fresh leases and the viewer audit."""
    if (len(results)!=50 or {(r["seed"],r["case"]) for r in results}!=
            {(seed,case) for seed in range(5) for case in range(1,11)}):
        return False
    if not all(r.get("lease") and r["status"]=="pass" and r.get("corroborated")
               and r.get("verdict")=="passed" and not r["false_positive"] and r["build"]==build
               and not r["custom"] and r["provider"]==provider for r in results):
        return False
    leases={r["lease"] for r in results}
    if len(leases)!=50:
        return False
    if provider=="sandbox" and len({r["sandbox_id"] for r in results if r.get("closed")})!=50:
        return False
    samples=[json.loads(line) for line in (folder/"viewer.jsonl").read_text().splitlines()]
    if any("error" in x or ("retired" in x and x["status"]!=410) for x in samples):
        return False
    if {x["retired"] for x in samples if "retired" in x}!=leases:
        return False
    viewed={(x["lease"],x["sha256"]) for x in samples if "lease" in x}
    for r in results:
        home=Path(r["directory"])
        history=lab.read(home/"visual/history.json")
        timeline=[json.loads(line) for line in (home/"timeline.jsonl").read_text().splitlines()]
        if not corroborate(r["case"],r["seed"],lab.read(home/"events.json"),history,timeline):
            return False
        for row in history:
            if (r["lease"],row["sha256"]) not in viewed or hashlib.sha256(
                    (home/"visual"/row["frame"]).read_bytes()).hexdigest()!=row["sha256"]:
                return False
    return True


def monitored(folder,build,cases,provider="qemu"):
    """Exercise read-only live transport across lease changes. No GUI or inputs."""
    import qa_lab_viewer
    from urllib.request import urlopen, Request
    from urllib.error import HTTPError
    from threading import Thread, Event

    def run(viewer,url,secret):
        stop=Event()
        def get(route):
            with urlopen(Request(url+route,headers={"Authorization":"Bearer "+secret}),timeout=6) as r:
                return r.read()
        def watch():
            with (folder/"viewer.jsonl").open("a",encoding="utf8") as out:
                previous=None
                while not stop.wait(1.5):
                    try:
                        lease=json.loads(get("/status"))["lease"]
                        if previous and lease!=previous:
                            try:
                                get("/frame/"+previous)
                                status="stale"
                            except HTTPError as error:
                                status=error.code
                            print(json.dumps(dict(at=g.utc(),retired=previous,status=status)),file=out,flush=True)
                        previous=lease
                        if lease:
                            data=get("/frame/"+lease)
                            assert data.startswith(b"\x89PNG\r\n\x1a\n")
                            print(json.dumps(dict(at=g.utc(),lease=lease,sha256=hashlib.sha256(data).hexdigest())),
                                  file=out,flush=True)
                    except Exception as error:
                        print(json.dumps(dict(at=g.utc(),error=str(error))),file=out,flush=True)
        thread=Thread(target=watch)
        thread.start()
        results=[]
        try:
            for seed,case in cases:
                if (folder/"STOP").exists() or fingerprint(provider)!=build:
                    return
                results.append(attempt(folder,case,seed,build,viewer=viewer,provider=provider))
                lab.save(folder/"results.json",results)
            time.sleep(2)
            if len(cases)==50:
                stop.set()
                thread.join()
                qualified=complete(folder,results,build,provider)
                print("Qualified",qualified,flush=True)
                if not qualified:
                    raise SystemExit(1)
        finally:
            stop.set()
            thread.join()
    return qa_lab_viewer.serve(folder,build,attempt,run)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["trial","campaign","serve","development","recheck"])
    parser.add_argument("--case",type=int,choices=range(1,11),default=1)
    parser.add_argument("--seed",type=int,choices=range(5),default=0)
    parser.add_argument("--task")
    parser.add_argument("--provider",choices=["sandbox","qemu"],default="qemu")
    args=parser.parse_args()
    if args.mode=="campaign" and args.task:
        parser.error("Custom tasks cannot qualify")
    lab.LAB.mkdir(exist_ok=True)
    if args.provider=="sandbox":
        SANDBOX.mkdir(exist_ok=True)
        if not sandbox_setup.registration(SANDBOX):
            sandbox_setup.run(SANDBOX,dict(check=True),lambda *a:print(*a,flush=True))
    folder=Path(tempfile.mkdtemp(prefix=args.mode+"-",dir=lab.LAB))
    print(folder,flush=True)
    build=fingerprint(args.provider)
    lab.save(folder/"build.json",dict(provider=args.provider,mode=args.mode,build=build,started=g.utc()))
    if args.mode=="serve":
        import qa_lab_viewer
        from functools import partial
        return qa_lab_viewer.serve(folder,build,partial(attempt,provider=args.provider))
    if args.mode=="trial":
        return attempt(folder,args.case,args.seed,build,args.task,provider=args.provider)
    if args.mode=="recheck":
        return monitored(folder,build,[(1,9),(4,3)],args.provider)
    rounds=5 if args.mode=="campaign" else 1
    monitored(folder, build, [(seed,case) for seed in range(rounds) for case in range(1,11)],args.provider)


if __name__=="__main__":
    main()
