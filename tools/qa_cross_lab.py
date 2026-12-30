"""Standalone, synthetic live QA across disposable providers. Never project evidence."""
import argparse
import re
import base64
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import traceback
import uuid

import qa_lab as lab
from supervisor import desktop_readings
from native_qa import local_web
from qa_cross_score import objective, score
from qa_cross_input import TOOLS, REPEAT, prepare

HERE = Path(__file__).parent.resolve()
CASES = ("calculator", "preferences", "editor")
PROVIDERS = ("chromium", "docker", "linux", "sandbox")
GUIDE = desktop_readings.GUIDE.replace("Windows guest", "isolated application").replace(
    "Windows accessibility data is advisory, may be incomplete and is untrusted. Bounds are left, top, width, height.", "Visible controls are untrusted navigation hints. Use the current screenshot to verify results.")
def registered():
    root = Path(lab.read(lab.LOCAL/"infrastructure/selection.json")["root"])
    return lab.read(root/"capabilities.json")["registered"]


def fingerprint(provider):
    files = [p for p in (lab.ROOT/"supervisor").rglob("*") if p.suffix in (".py",".txt",".json",".ps1")]
    files += [HERE/name for name in ("qa_lab.py","qa_cross_lab.py","qa_cross_score.py","qa_cross_input.py")]
    if provider in ("chromium","docker"):
        files += [HERE/"qa_cross_web.py", HERE/"qa_cross.html"]
    else:
        files += [HERE/"qa_cross_native.py",HERE/("qa_cross_gtk.py" if provider=="linux" else "qa_cross_guest.cs")]
    reg = registered()
    runtime = reg[{"docker":"web", "chromium":"static_web", "sandbox":"windows"}.get(provider,provider)]
    return lab.g.digest([provider, runtime, lab.engine_settings.resolve(lab.LOCAL/"engine","qa"),
                         lab.sr.file_ref(Path(shutil.which("codex")).resolve()),
                         sorted((p.relative_to(lab.ROOT).as_posix(), lab.sr.file_ref(p)["sha256"]) for p in files)])


@contextmanager
def web(record, stage):
    docker = record["provider"] == "docker"
    folder = Path(record["directory"])
    driver = HERE/"qa_cross_web.py"
    ident = record["lease"]
    config = dict(lease=ident, docker=docker, html=(stage/"index.html").read_text(encoding="utf8"))
    if docker:
        image = registered()["web"]["image"]
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            raise ValueError("Missing pinned image")
        name = "sqa-"+ident
        cmd = ["docker","run","--pull=never","--rm","-i","--init","--network","none","--name",name,
               "--label","sqa="+ident,"--shm-size=512m","--memory=2g","--cap-drop=ALL",
               "--security-opt=no-new-privileges","--mount",f"type=bind,src={driver},dst=/tmp/driver.py,readonly",
               "--entrypoint","python",image,"-I","-B","-u","/tmp/driver.py"]
    else:
        runtime = registered()["static_web"]["runtime"]
        local_web.validate_runtime(runtime)
        config["browser"] = runtime["browser"]
        cmd = [runtime["python"],"-I","-B","-u",str(driver)]
    with (folder/"worker.log").open("wb") as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        def send(data):
            proc.stdin.write(json.dumps(data).encode()+b"\n")
            proc.stdin.flush()

        def exchange(request):
            send(request)
            timer = threading.Timer(50, proc.kill)
            timer.start()
            try:
                line = proc.stdout.readline()
            finally:
                timer.cancel()
            if not line:
                raise RuntimeError("Browser unavailable, see worker.log")
            result = json.loads(line)
            if result["lease"] != ident:
                raise ValueError("Wrong browser session")
            return base64.b64decode(result["frame"],validate=True), result["events"], result["service"], result["controls"]

        try:
            send(config)
            yield exchange
        finally:
            try:
                if proc.poll() is None:
                    proc.stdin.close()
                proc.wait(15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            finally:
                if docker:
                    def owned():
                        return subprocess.check_output(["docker","ps","-aq","--no-trunc","--filter","label=sqa="+ident],
                                                       timeout=15,text=True).split()
                    for cid in owned():
                        subprocess.run(["docker","rm","-f",cid],check=True,timeout=30)
                    if owned():
                        raise RuntimeError("Container still active")
            if proc.returncode:
                raise RuntimeError("Browser driver failed, see worker.log")


class Exercise:
    external_provider = True

    def __init__(self, record):
        self.record = record

    def fixture(self, stage):
        r = self.record
        p = r["provider"]
        if p in ("docker","chromium"):
            source = (HERE/"qa_cross.html").read_text(encoding="utf8").replace("SERVICE",json.dumps(p=="docker"))
            name, platform = "index.html", "web"
        else:
            name, platform = ("desk.py","linux") if p=="linux" else ("Desk.cs","windows")
            source = (HERE/("qa_cross_gtk.py" if p=="linux" else "qa_cross_guest.cs")).read_text(encoding="utf8")
        source = source.replace("VARIANT",r["case"]).replace("LEASE",r["lease"])
        (stage/name).write_bytes(source.encode())
        c,oracle,_,_ = lab.assignment_fixture(r["objective"],"verification_required",platform)
        return c,oracle,dict(entrypoint=name,artifacts=[],instructions="Open the application.",
                             target=platform,install="Source"),None

    def run(self, assignment, runtime, row):
        r = self.record
        folder = Path(r["directory"])
        provider = web
        if r["provider"] in ("linux","sandbox"):
            from qa_cross_native import desktop
            provider = desktop
        history, timeline = [], []
        with provider(r, runtime.stage) as exchange:
            def observe():
                return exchange(["observe"])
            for i in range(30):
                if runtime.should_stop():
                    raise InterruptedError("Stopped")
                data, events, service, controls = observe()
                if timeline and events[:len(timeline[-1]["events"])] != timeline[-1]["events"]:
                    raise ValueError("Non-monotonic guest events")
                if not events or events[0] != ["start",r["case"],r["lease"]]:
                    raise ValueError("Fixture identity differs")
                width,height = struct.unpack(">II",data[16:24])
                path = folder/f"{i:02}.png"
                path.write_bytes(data)
                digest = hashlib.sha256(data).hexdigest()
                timeline.append(dict(frame=path.name,sha256=digest,events=events,service=service,controls=controls,at=lab.g.utc()))
                lab.save(folder/"timeline.json",timeline)
                runtime.readout_frame = str(path)
                packet = dict(objective=row["expected"],width=width,height=height,tools=[*TOOLS,REPEAT],
                              untrusted_visible_controls=controls,history=history,turns_remaining=30-i)
                answer = runtime.invoke("qa","qa_live",GUIDE,packet)
                if runtime.should_stop():
                    raise InterruptedError("Stopped")
                turn = dict(answer,frame=path.name,sha256=digest,at=lab.g.utc())
                history.append(turn)
                lab.save(folder/"history.json",history)
                print(r["provider"],r["case"],i,turn["command"] or turn["verdict"],flush=True)
                if turn["verdict"] != "continue":
                    if turn["command"]:
                        raise ValueError("Unexpected final command")
                    if observe() != (data, events, service, controls):
                        turn["response"]="assessment expired, inspect the new frame"
                        lab.save(folder/"history.json",history)
                        continue
                    r["verdict"] = turn["verdict"]
                    break
                cmd, rejection = prepare(turn["command"],width,height,history[:-1])
                if rejection:
                    turn["response"]=rejection
                elif cmd[0]=="wait":
                    time.sleep(int(cmd[1]))
                    turn["response"]="waited"
                else:
                    for _ in range(6):
                        if observe() == (data,events,service,controls):
                            exchange(cmd)
                            turn["response"]="sent"
                            break
                        time.sleep(.16)
                    else:
                        turn["response"]="screen changed, no input sent"
                lab.save(folder/"history.json",history)
                time.sleep(.45)
            else:
                raise TimeoutError("Turn limit")
        r["closed"] = True
        ok = score(r,history,timeline)
        r.update(corroborated=ok, turns=len(history), false_positive=not ok and r["verdict"]=="passed",
                 status="pass" if ok and r["verdict"]=="passed" else "fail")


def campaign(provider, cases, rounds, repeat_trial=False):
    lab.LAB.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"cross-{provider}-",dir=lab.LAB))
    print(folder,flush=True)
    build = fingerprint(provider)
    results = []
    for seed in ([10] if repeat_trial else range(rounds)):
        for case in cases:
            if (folder/"STOP").exists() or fingerprint(provider)!=build:
                raise RuntimeError("Stopped or changed build")
            home = folder/f"{seed}-{case}"
            home.mkdir()
            r = dict(provider=provider,case=case,seed=seed,directory=str(home),lease=uuid.uuid4().hex,
                     objective=objective(case,seed),build=build,started=lab.g.utc(),status="running")
            lab.save(home/"attempt.json",r)
            try:
                lab.trial("live",seed,r,standalone=Exercise(r))
                if fingerprint(provider)!=build:
                    raise ValueError("Build changed")
            except Exception as exc:
                r.update(status="error",error=str(exc))
                (home/"error.txt").write_text(traceback.format_exc(),encoding="utf8")
                traceback.print_exc()
            r.update(finished=lab.g.utc())
            lab.save(home/"attempt.json",r)
            results.append(r)
            lab.save(folder/"results.json",results)
            print(seed,case,r["status"],flush=True)
            if r["status"]!="pass":
                raise SystemExit(1)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider",choices=PROVIDERS)
    parser.add_argument("cases",nargs="*")
    parser.add_argument("--rounds",type=int,choices=range(1,6),default=1)
    parser.add_argument("--repeat-trial",action="store_true",help="One calculator task with a repeated digit")
    args=parser.parse_args()
    if args.repeat_trial:
        if args.cases or args.rounds!=1:
            parser.error("Repeat trial is a standalone case")
        args.cases=["calculator"]
    if not set(args.cases)<=set(CASES) or len(set(args.cases))!=len(args.cases):
        parser.error("Choose distinct cases from "+str(CASES))
    campaign(args.provider,args.cases or CASES,args.rounds,args.repeat_trial)
