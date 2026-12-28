"""Astra receives one guest frame and a constrained action schema, never a workspace."""
import json
from pathlib import Path
import re
import tempfile
import time

from supervisor import department_prompts, governance, qa_activity, project_contract as cc
from supervisor.desktop_tools import DesktopTools, compile_steps, gesture, position

MODEL = "gpt-6.3-astra"


def decide(runtime, image, packet, stop, seconds):
    import engines
    import engine_settings
    from runner import run_owned, Interrupted
    selection = engine_settings.resolve(engines.settings_root(runtime.config), "qa")
    if selection["engine"] != "codex" or selection.get("provider") != "openai" or selection.get("native_environment"):
        raise ValueError("Assisted QA needs the authorized OpenAI Codex image connection")
    selection = dict(selection, model=MODEL, reasoning_effort="medium")
    with tempfile.TemporaryDirectory(prefix="qa-frame-") as tmp:
        work = Path(tmp)
        frame = work/"frame.png"
        frame.write_bytes(image)
        output = work/"move.json"
        prompt = work/"objective.txt"
        prompt.write_text(department_prompts.for_call(runtime, "qa_assisted")+"\n"+json.dumps(packet),encoding="utf8")
        config = dict(mode="project", protected_codex_permissions=True, profile_version=2,
                      _engine_selection=selection, codex=runtime.config["codex"])
        argv = engines.build_command(config, "qa", work, Path(__file__).parent/"schemas/qa_assisted.json",
                                     output, settings_root=work)
        argv.remove("--json")  # The CLI model banner is required for this path.
        argv[1:1] = ["--disable","computer_use","--disable","shell_tool","--disable","unified_exec"]
        argv[-1:-1] = ["--ephemeral","--image",str(frame)]
        env = engine_settings.profile_environment(selection,runtime.agency.child_environment())
        for key in list(env):
            if any(s in key.upper() for s in ("SECRET","TOKEN","PASSWORD","API_KEY","CREDENTIAL")):
                env.pop(key)
        try:
            code = run_owned(argv,cwd=work,stdin_path=prompt,stdout_path=work/"out",stderr_path=work/"err",
                             env=env,should_stop=stop,timeout=min(80,seconds),process_record=work/"process.json")
        except Interrupted as exc:
            raise TimeoutError("Astra interrupted by control or lease change") from exc
        banner = (work/"err").read_text(encoding="utf8",errors="replace")
        if code or cc.read_json(work/"process.json")["state"] != "released":
            raise ValueError("Astra image call did not complete")
        if re.findall(r"^model: (\S+)", banner, re.M) != [MODEL]:
            raise ValueError("Astra model identity unavailable or mismatched")
        return cc.validate_message("qa_assisted",cc.read_json(output))


def _observe_step(tools, steps):
    return tools.observe(steps[-1]["value"] if steps and steps[-1]["verb"] == "type" else None)


def _needs_replay(replayable, steps):
    return replayable and any(step["verb"] in ("click", "type") for step in steps)


def operate(assignment,runtime,row,original,trigger,desktop):
    from native_qa import browser_console, host_visual
    manager, lease, state = desktop
    live = manager.lease(lease)
    folder = manager.providers[row["target"]["platform"]].directory(live)
    deadline = min(time.time()+420,live["expires"])
    binding = dict(run=assignment["assignment_id"],candidate=assignment["candidate_manifest_sha256"],
                   criterion=row["id"],target=row["target_key"],lease=lease,model=MODEL,trigger=trigger)
    path = runtime.cycle/"evidence"/("assisted-"+lease+".json")
    history, steps = [], []
    tools = DesktopTools(desktop,row["target"]["platform"],lambda: (
        runtime.should_stop() or not qa_activity.enabled(runtime.config) or time.time()>=deadline))
    def stopped():
        return tools.interrupted() or (folder/"operator-request").exists() or (folder/"operator-held").exists()
    guard = tools.guard
    def save(status):
        governance.atomic(path,dict(binding=binding,history=history,status=status))
    replayable=True
    try:
        with tools:
            save("active")
            for _ in range(20):
                guard()
                screen = _observe_step(tools, steps)
                raw=Path(screen["screenshot_path"]).read_bytes()
                png=browser_console.png(raw)
                width,height=(int.from_bytes(png[i:i+4],"big") for i in (16,20))
                packet=dict(objective=row["expected"],width=width,height=height,
                            untrusted_ocr=screen["text"][:5000],history=history[-12:],
                            expectations=[s["value"] for s in original if s["verb"]=="expect"])
                guard()
                try:
                    # A single optional recovery allowance spans the entire assignment.
                    calls = getattr(runtime, "_assisted_calls", 0)
                    if calls >= 4:
                        raise ValueError("Assisted QA assignment call budget exhausted")
                    runtime._assisted_calls = calls + 1
                    move=decide(runtime,png,packet,stopped,deadline-time.time())
                finally:
                    guard()
                fresh=tools.observe()
                # Ignore the clock in the taskbar, but reject changed application pixels.
                latest=Path(fresh["screenshot_path"]).read_bytes()
                if len(latest)!=len(raw) or latest[:-width*48*3]!=raw[:-width*48*3]:
                    history.append(dict(stale=True,before=screen["screenshot_sha256"]))
                    save("recapturing")
                    continue
                action=move["action"]
                record=dict(move=move,before=screen["screenshot_sha256"])
                history.append(record)
                save("validating")
                if action=="stop":
                    raise ValueError("Astra stopped: "+move["reason"][:240])
                if action=="finish":
                    if not replayable:
                        raise ValueError("Partial interaction only. A gesture lacks independent replay.")
                    compile_steps(steps)
                    save("submitted for clean replay")
                    return steps
                if action=="wait":
                    time.sleep(1)
                elif action=="expect":
                    if not move["value"].strip():
                        raise ValueError("Missing assisted expectation")
                    if move["value"] not in fresh["text"]:
                        record["observed"] = False
                        save("expectation missing")
                        if _needs_replay(replayable, steps):
                            return steps+[dict(verb="expect",label="",value=move["value"])]
                        raise ValueError("Assisted expectation not observed")
                    steps.append(dict(verb=action,label="",value=move["value"]))
                elif action in ("click","type") and move["label"]:
                    position((move["x"],move["y"]),width,height)
                    hits=host_visual.matches(fresh["words"],move["label"])
                    if len(hits)!=1:
                        raise ValueError("Assisted selector missing or ambiguous")
                    hit=hits[0]
                    for axis,extent,scale in (("x","width",width),("y","height",height)):
                        point=move[axis]*fresh[extent]/scale
                        if not hit[axis]-24<=point<=hit[axis]+hit[extent]+24:
                            raise ValueError("Astra coordinates differ from the visible selector")
                    step=dict(verb=action,label=move["label"],value=move["value"])
                    tools.input(fresh,step)
                    steps.append(step)
                elif action in ("keys","drag","scroll","click"):
                    replayable=False
                    gesture(move,folder,lease,(width,height),guard)
                else:
                    raise ValueError("Unsupported assisted input")
                guard()
                after=tools.observe()
                record.update(after=after["screenshot_sha256"],visible=after["text"][:700])
                save("observing")
                qa_activity.note(runtime,"assisted_step",[row])
            raise TimeoutError("Assisted action budget exhausted")
    except BaseException as exc:
        save(str(exc)[:500])
        raise
