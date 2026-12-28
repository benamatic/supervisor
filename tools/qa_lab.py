"""Disposable final QA trials. No live project is approved or promoted."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'supervisor')]
import agency
import engine_settings
from supervisor import final_qa, functional_qa as qa, governance as g, project_contract as cc, qa_activity
from supervisor import sprint_runtime as sr
from supervisor.tests.test_continuation_core import contract
from native_qa import integration

read = cc.read_json
LAB = Path(tempfile.gettempdir())/'supervisor-qa-lab'
LOCAL = Path(os.environ['LOCALAPPDATA'])/'Supervisor'
def save(path, data):
    g.atomic(path, data)
    return sr.file_ref(path)


def fixture(stage,case,seed):
    value = ['Maple','Copper','Panda','Berry','River'][seed%5]
    expected = f'Change the Settings display name to {value}, save and reopen Settings. Verify the saved display name is {value} after reopening.'
    if case in ('archive','noop','ambiguous'):
        expected = (f'Create a note named {value}, archive it from the inbox, and verify it is in the archive. '
                    f'Restore it and verify the inbox contains {value} again.')
        (stage/'desk.py').write_text(f"""
import tkinter as tk
root=tk.Tk()
root.title('Notebook')
root.geometry('680x520+{40+seed%4*58}+{40+seed%3*30}')
root.option_add('*Font','Arial 19')
note=None
archived=False
def page(title):
    for w in root.winfo_children(): w.destroy()
    tk.Label(root,text=title).pack(pady=24)
def button(label,action):
    tk.Button(root,text=label,command=lambda:root.after({150+seed%5*230},action)).pack(pady=12,side='{'top' if seed%2 else 'bottom'}')
def create():
    page('New note')
    box=tk.Entry(root,justify='center')
    box.insert(0,'Untitled')
    box.pack(pady=20)
    def commit():
        global note
        note=box.get()
        inbox()
    button('Create',commit)
    button('Discard',inbox)
    {'box.focus_set()' if seed%2 else 'root.focus_set()'}
def move(flag):
    global archived
    archived={'False' if case=='noop' else 'flag'}
    inbox()
def inbox():
    page('Inbox')
    if note and not archived:
        tk.Label(root,text=note).pack(pady=14)
        button('Archive',lambda:move(True))
    else:
        tk.Label(root,text='Empty').pack(pady=14)
    button('Add',create)
    {'button("Add",create)' if case=='ambiguous' else ''}
    button('Vault',vault)
def vault():
    page('Archived notes')
    if archived:
        tk.Label(root,text=note).pack(pady=14)
        button('Restore',lambda:move(False))
    else:
        tk.Label(root,text='Empty').pack(pady=14)
    button('Back',inbox)
inbox()
root.mainloop()
""",encoding='utf8')
    else:
        (stage/'desk.py').write_text(f"""
import tkinter as tk
from pathlib import Path
root=tk.Tk()
root.title('Profile')
root.geometry('640x480+{80+seed%4*65}+{40+seed%3*48}')
root.option_add('*Font','Arial 20')
file=Path.home()/'profile.txt'
def page():
    for w in root.winfo_children(): w.destroy()
def home():
    page()
    tk.Label(root,text='Welcome').pack(pady=30)
    tk.Button(root,text='Settings',command=lambda:root.after({seed%5*210},edit)).pack(pady=30)
def edit():
    page()
    tk.Label(root,text='Display name').pack(pady=25)
    field=tk.Entry(root,justify='center')
    field.insert(0,file.read_text() if file.exists() else 'Cedar')
    field.pack(pady=15)
    {'field.focus_set()' if seed%2 else 'root.focus_set()'}
    def save():
        {'file.write_text(field.get())' if case=='settings' else 'pass'}
        home()
    tk.Button(root,text='Save',command=save).pack(pady=20,side='{'bottom' if seed%2 else 'top'}')
    tk.Button(root,text='Cancel',command=home).pack()
home()
root.mainloop()
""",encoding='utf8')
    c=contract()
    c['roadmap']=c['roadmap'][:1]
    c['project'].update(qa_policy='final_with_disclosed_gaps')
    c['roadmap'][0]['outcomes'][0]['acceptance'][0].update(expected=expected,target=dict(platform='windows',capability='native'))
    c=cc.validate_contract(c)
    row,=cc.required_criteria(c)
    plan=dict(owner='qa',sprint_id=row['sprint_id'],checkpoint=row['checkpoint'],criterion_id=row['id'],target_key=row['target_key'],expected_sha256=g.digest(row),requires_change=True,
              independent_trace=False,literals=[],required_observations=[dict(id='criterion:CA',description=expected)])
    return c,dict(schema_version=3,criteria=[plan]),dict(entrypoint='python desk.py',artifacts=[],instructions='Open the desktop application.',target='Windows',install='Source'),None


def verify_provider(audio=False):
    """Recheck the existing image against edited provider code in a private evidence store."""
    from native_qa import setup, readiness
    from native_qa.manager import Manager
    live=Path(read(LOCAL/'infrastructure/selection.json')['root'])
    reg=setup.registered_capabilities(live)['windows']
    vm=reg['vm']
    cfg=Manager(live/'smoke',{},readonly=True).evidence_config(reg['smoke'])
    if cfg['vm']!=vm or not reg.get('managed_node') or reg['project']!='setup':
        raise ValueError('Wrong template')
    if audio:
        from native_qa import contracts
        ref=read(LAB/"audio.json")
        if sr.file_ref(Path(ref["path"]))!=ref:
            raise ValueError("Changed audio receipt")
        spec=read(ref["path"])
        if (spec["parent"]["sha256"]!=vm["sha256"] or spec["parent"]["path"]!=vm["disk"]
                or not Path(spec["disk"]).resolve().is_relative_to(LAB)):
            raise ValueError("Wrong audio parent")
        vm=dict(vm,disk=spec["disk"],sha256=spec["sha256"],backing_chain=[spec["parent"],*vm["backing_chain"]])
        cfg=dict(cfg,vm=vm)
    root=Path(tempfile.mkdtemp(dir=LAB,prefix='checks'))
    print(root,flush=True)
    args=setup.setup_parser().parse_args(['repair','--root',str(root)])
    setup.restore_request(args,reg)
    inputs=setup.setup_inputs('windows',args)
    fresh=setup.smoke_platform(root,'windows',dict(config=cfg,project='setup',managed_node=True,
        endpoint=vm['guest'],actions=setup.desktop_actions('windows')))
    fresh.update(setup_inputs=inputs,setup_request=reg['setup_request'],
                 verification_inputs=setup.verification_identity('windows'))
    if fresh['vm']!=vm or fresh['template']!=(contracts.digest(vm) if audio else reg['template']):
        raise ValueError('Different image')
    save(root/'capabilities.json',dict(manifest_version=setup.MANIFEST['version'],registered=dict(windows=fresh)))
    readiness.verify(root,'windows')
    save(LAB/('audio-provider.json' if audio else 'provider.json'),dict(root=str(root)))


TOOL_NAMES = frozenset("""
activate cancel capture_audio cleanup click clipboard double drag error_detection fill hover
identify image_match key_combo launch move multiline navigate ocr open_dialog
playback position private_clipboard read_text reopen resize right save save_dialog screenshot
scroll select_option shortcut stt submit timeout tts waits
""".split())


def qualified(report, count):
    results=report["results"]
    if count not in (1,5) or set(results)!=TOOL_NAMES:
        raise ValueError("Unexpected qualification inventory")
    def matches(a,b):
        if type(a) in (int,float) and type(b) in (int,float):
            return a==b
        if isinstance(a,list) and isinstance(b,list):
            return len(a)==len(b) and all(matches(x,y) for x,y in zip(a,b))
        return g.canonical(a)==g.canonical(b)
    def clean(row, attempt):
        if (row["attempt"]!=attempt or row["result"]!="pass" or "error" in row
                or row["retries"]!=0 or not 0<=row["seconds"]<850 or not row["checks"]):
            return False
        return all(matches(a,b) for a,b in row["checks"])
    return all(len(rows)==count and all(clean(row,i) for i,row in enumerate(rows,1))
               for rows in results.values())


def trial(case,seed,record, *, loop=None):
    home=Path(record['directory'])
    intake=home/'agency/intakes/lab'
    state=intake/'profile/state'
    cycle=state/'runs'/uuid.uuid4().hex[:10]
    stage=cycle/'stage'
    stage.mkdir(parents=True)
    c,oracle,delivery,_=fixture(stage,"settings" if case in ("batch","qualify") else case,seed)
    if loop is not None:
        acceptance = c["roadmap"][0]["outcomes"][0]["acceptance"]
        acceptance.append(dict(acceptance[0],id="CB",expected="Click Settings. Verify the initial display name is Cedar. Click Cancel and verify Welcome returns."))
        c=cc.validate_contract(c)
        second=next(row for row in cc.required_criteria(c) if row["id"]=="CB")
        oracle["criteria"].append(dict(oracle["criteria"][0],criterion_id="CB",expected_sha256=g.digest(second),
            target_key=second["target_key"],required_observations=[dict(id="criterion:CB",description=second["expected"])]))
    from supervisor.intake_assurance import scope_digest
    oracle['scope_digest']=scope_digest(c)
    qa.validate_intake_oracle(c,scope_digest(c),oracle)
    ref=save(intake/'oracle.json',oracle)
    c['project']['assurance']=dict(oracle_ref=ref,risk_factors=['desktop'],coverage_ref=save(intake/'coverage.json',cc.required_criteria(c)))
    cr=save(intake/'contract.json',c)
    save(home/'agency/native-qa-install.json',read(LAB/'provider.json' if (LAB/'provider.json').exists() else LOCAL/'infrastructure/selection.json'))
    if case=='qualify' or loop is not None:
        save(home/'agency/native-qa-install.json',read(LAB/'audio-provider.json'))
    profile=dict(profile_version=2,project_id=loop["project"] if loop is not None else uuid.uuid4().hex,source_root=str(stage),state_dir=str(state),contract=cr,
                 approval=dict(path=str(intake/'unused.json')),engine_settings_root=str(home),protected_codex_permissions=True,
                 department_budgets=dict(qa=1200))
    cfg=sr.config(profile)
    snap=agency.snapshot(cfg)
    identity=sr.seal_snapshot(snap,cycle/'candidate.json')
    record.update(candidate=identity['manifest_sha256'],model=engine_settings.resolve(home,'qa')['model'])
    save(state/'state.json',dict(checkpoint=identity,sprints=dict(lab=dict(retained_candidate=dict(identity=identity,delivery=delivery)))))
    save(intake/'profile/project.json',profile)
    cfg=sr.config(profile)
    if 'windows' not in cfg.get('native_qa',{}).get('builds',{}):
        raise ValueError('No Windows source deployment '+str(cfg.get('_windows_source_gap')))
    rows=cc.required_criteria(c)
    b=dict(schema_version=1,assignment_id=str(uuid.uuid4()),project_id=cfg['project_id'],contract_sha256=cc.contract_sha256(c),
           operation_id=str(uuid.uuid4()),attempt_no=1,parent_assignment_id=None,department='qa',purpose='final',sprint_id=None,
           baseline=identity,candidate=identity,workspace_root=str(stage),created_at=g.utc(),authority_sha256=g.digest(c['authority']),
           criterion_keys=[dict(criterion_id=r['id'],target_key=r['target_key']) for r in rows])
    br=save(cycle/'assignment.json',b)
    ctx=dict(project=dict(id=b['project_id'],objective=c['objective'],contract_ref=cr,context_refs=[]),candidate=identity,
             delivery=delivery,test_scope=dict(authority_ref=cr,candidate_read_only=True,oracle_ref=ref,runtime={},scratch_root=str(cycle/'scratch')))
    a=qa.make_assignment(c,b,br,ctx)
    save(cycle/'department-assignment.json',a)
    save(cycle/'evidence/progress.json',{})
    rt=sr.Runtime(agency,cfg,cycle,stage,snap,c,b,lambda:(home/'STOP').exists())
    route=record['route']
    if route in ('direct','forced','enabled','obstacle'):
        save(qa_activity.preference(cfg)[0],True)
        invoke=rt.invoke
        def control(role,schema,prompt,payload):
            if schema=='qa_interaction' and route=='forced':
                return dict(requires_interaction=False,steps=[],coverage='explore',reason='Injected planner decline')
            return invoke(role,schema,prompt,payload)
        rt.invoke=control
    elif qa_activity.enabled(cfg):
        raise ValueError('Assistance enabled')
    try:
        if case in ("batch","batch-broken","qualify"):
            from native_qa import readiness
            from supervisor import qa_batch
            from supervisor.desktop_tools import DesktopTools
            readiness.verify(Path(cfg["native_qa"]["install_root"]), "windows")
            def expect(value):
                return dict(verb="expect",label="",value=value)
            def click(label):
                return dict(verb="click",label=label,value="")
            name = ["Maple","Copper","Panda","Berry","River"][seed%5]
            checks = [
                dict(id="launch",steps=[expect("Welcome")]),
                dict(id="open",steps=[click("Settings"),expect("Cedar")]),
                dict(id="edit",steps=[dict(verb="type",label="Cedar",value=name),expect(name)]),
                dict(id="save",steps=[click("Save"),expect("Welcome")]),
                dict(id="reopen",steps=[click("Settings"),expect("Display name "+name+" Save Cancel")],
                     contradiction="Display name Cedar Save Cancel")]
            with final_qa.fresh_desktop(a,rt,rows[0]) as owned:
                with DesktopTools(owned,"windows",rt.should_stop,guest_tools=True) as tools:
                    time.sleep(3)
                    record["transport"]=tools.discover()
                    save(cycle/"evidence/transport.json",record["transport"])
                    if cfg["native_qa"]["builds"]["windows"].get("kit"):
                        if case=="qualify":
                            import base64,zlib
                            if record["transport"].get("input_transport")!="serial_challenge_verified" or "kit" not in record["transport"].get("diagnostics",[]):
                                raise ValueError("Guest kit challenge missing")
                            tools.guard()
                            raw=tools.launcher._exchange("qualify" if seed==5 else "scout")
                            if not raw.startswith("Q1 "):
                                raise ValueError(raw[:350])
                            decoder=zlib.decompressobj()
                            data=decoder.decompress(base64.b64decode(raw[3:],validate=True),250000)
                            if not decoder.eof or decoder.unused_data:
                                raise ValueError("Invalid or oversized qualification evidence")
                            tools.guard()
                            report=json.loads(data)
                            save(cycle/"evidence/qualification.json",report)
                            record["pin"]=cfg["native_qa"]["builds"]["windows"]["kit"]
                            results=report["results"]
                            record["results"]={k:sum(r["result"]=="pass" for r in v) for k,v in results.items()}
                            record["observed"]="passed" if qualified(report,seed) else "blocked"
                            return
                        kit=tools.kit_inventory()
                        save(cycle/"evidence/kit.json",kit)
                        record["kit"]=kit
                        tools.guard()
                    results=qa_batch.observe_sequence(tools,checks)
                    save(cycle/"evidence/checkpoints.json",results)
                    record["results"]=[(r["id"],r["status"],r["reason"]) for r in results]
                    record["observed"]=("failed" if any(r["status"]=="failed" for r in results)
                                        else "passed" if all(r["status"]=="passed" for r in results) else "blocked")
            return
        if case=='transport':
            from supervisor.desktop_tools import DesktopTools
            with final_qa.fresh_desktop(a,rt,rows[0]) as owned:
                time.sleep(3)
                with DesktopTools(owned,'windows',rt.should_stop,guest_tools=True) as tools:
                    record['transport']=tools.discover()
                    save(cycle/'evidence/transport.json',record['transport'])
                    record['observed']=record['transport']['status']
                    print(json.dumps(record['transport'],ensure_ascii=False),flush=True)
                    if record['observed']=="available":
                        for diagnostic in ("health","audio_inventory","audio_sample"):
                            try:
                                record[diagnostic]=tools.launcher.diagnostic(diagnostic)
                            except (OSError,TimeoutError,RuntimeError,ValueError) as exc:
                                record[diagnostic]={"error":str(exc)[:400]}
                        save(cycle/'evidence/guest-diagnostics.json',
                             {name:record[name] for name in ("health","audio_inventory","audio_sample")})
                    if record.get("provider_probe") and record['observed']=="available":
                        from native_qa.provider_fixture import ProviderFixture
                        specification={"port":11435,"duration":30,"responses":[
                            {"method":"GET","path":"/check","sequence":-1,"status":200,
                             "body":{"marker":"fixture ready"},"delay_ms":0}]}
                        fixture_probe=ProviderFixture(tools.node,tools.owner,specification)
                        nonce=fixture_probe.start()
                        try:
                            deadline=time.monotonic()+20
                            while time.monotonic()<deadline and not fixture_probe.future.done():
                                tools.guard()
                                if tools.launcher.fixture("ready",specification["port"],nonce)=="fixture ready":
                                    tools.launcher.fixture("stop",specification["port"],nonce)
                                    break
                                time.sleep(1)
                            record["provider_fixture"]=fixture_probe.result()
                        except (OSError,RuntimeError,ValueError,TimeoutError) as exc:
                            record["provider_fixture"]={"error":str(exc)[:400]}
                        save(cycle/'evidence/provider-fixture.json',record["provider_fixture"])
                    if record.get("storage_scope"):
                        from native_qa import storage_observer
                        try:
                            record["storage"]=storage_observer.observe(tools.state,tools.owner,record["storage_scope"],
                                record["storage_file"],table=record.get("storage_table"),
                                columns=record.get("storage_columns"),guard=tools.guard)
                        except (OSError,TimeoutError,RuntimeError,ValueError) as exc:
                            record["storage"]={"error":str(exc)[:400]}
                        save(cycle/'evidence/storage-observation.json',record["storage"])
                        print(json.dumps(record["storage"],ensure_ascii=False),flush=True)
            return
        if route=='direct':
            from supervisor import assisted_qa
            from native_qa import readiness
            readiness.verify(Path(cfg['native_qa']['install_root']),'windows')
            qa_activity.note(rt,"assisted",rows)
            with final_qa.fresh_desktop(a,rt,rows[0]) as owned:
                time.sleep(3)
                steps=assisted_qa.operate(a,rt,rows[0],[],'direct trial',owned)
            record['observed']='operated'
            record['actions']=steps
            return
        if route=='obstacle':
            real=qa._run_native
            def obstacle(*args,**kwargs):
                qa._run_native=real
                raise ValueError('Injected automation obstacle')
            qa._run_native=obstacle
        result=final_qa.execute(a,rt)
        result_ref=save(cycle/'department-result.json',result)
        if loop is not None:
            from supervisor import sprint_loop, sprint_state
            if "state" not in loop:
                loop["state"]=sprint_state.initialize(c,b["project_id"],{},identity)
                loop["state"]["status"]="running"
            state_machine=loop["state"]
            if state_machine["contract_sha256"]!=cc.contract_sha256(c):
                raise ValueError("Scope changed across repair")
            state_machine["last_result"]=result_ref
            pending=sprint_loop.operation("qa",None,candidate=identity,purpose="final")
            sprint_loop._qa_result(c,state_machine,pending,dict(result=result),cfg,cycle)
            save(cycle/"routing.json",state_machine)
            record["routing"]=(state_machine["pending_operation"] or {}).get("instruction",{}).get("action")
            record["rounds"]=state_machine["sprints"]["A"]["progress"].get("break_fix_rounds",0)
            record["observed"]=result["status"]
            record["results"]={r["id"]:r["status"] for r in result["results"]}
            record["verified"]=True
            return
        if result["status"] in ("passed","failed"):
            observation=result['results'][0]['observations'][0]
            receipt=read(observation['evidence_refs'][0]['path'])
            native=read(receipt['native_refs'][0]['path'])
            shot=Path(native['results'][0]['receipt']['visual_results'][0]['screenshot_path'])
            if not shot.resolve().is_relative_to(state):
                raise ValueError('Outside trial')
            original=shot.read_bytes()
            record['faults']=[]
            try:
                for fault in ['missing','altered']:
                    if fault=='missing':
                        shot.unlink()
                    else:
                        shot.write_bytes(original+b'!')
                    try:
                        qa.validate_result(a,result,rt)
                    except (ValueError,OSError):
                        record['faults'].append(fault)
                    else:
                        raise ValueError('Accepted '+fault+' screenshot')
            finally:
                shot.write_bytes(original)
            qa.validate_result(a,result,rt)
        record.update(observed=result['status'],results=[(r['id'],r['status'],r['observed']) for r in result['results']])
    finally:
        record['assisted']=[str(f) for f in (cycle/'evidence').glob('assisted-*.json')]
        if route in ('recorded','ordinary'):
            assert not record['assisted']
        record['cycle']=str(cycle)
        record['calls']=rt.calls
        record['attempts']=[read(f) for f in (cycle/'evidence').glob('interaction-*/*.json') if f.name!='partial.json']
        activity=cycle/'evidence/qa-activity.jsonl'
        record['events']=[json.loads(line)['event'] for line in activity.read_text().splitlines()] if activity.exists() else []
        record['responses']=[]
        for f in sorted(cycle.glob('qa-*.response.json'),key=lambda f:f.stat().st_mtime):
            try:
                record['responses'].append(read(f))
            except (ValueError,OSError):
                record['responses'].append(dict(error='incomplete response'))
        record['first_attempt']=(record.get('observed') in ('passed','failed') and 'script' in record['events']
                                  and 'error' not in record['events'] and 'manual' not in record['events'] and 'correction' not in record['events']
                                  and not record['assisted'] and route=='ordinary' and record.get('observed')==record['expected'])
        if case=="qualify":
            record["first_attempt"]=record.get("observed")=="passed" and not record["calls"]
        record['cleanup']=not (state/'native-qa/native.sqlite').exists() or not integration.manager(state,cfg['native_qa'],readonly=True).status()['leases']
        assert record['cleanup'] and not list(cycle.glob('recovery-*'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('case',choices=['verify-audio','qualify','batch','batch-broken','verify','archive','noop','ambiguous','settings','broken','transport'])
    parser.add_argument('--route',choices=['ordinary','direct','enabled','forced','obstacle'],default='ordinary')
    parser.add_argument('--provider-probe',action='store_true')
    parser.add_argument('--storage-scope')
    parser.add_argument('--storage-file')
    parser.add_argument('--storage-table')
    parser.add_argument('--storage-columns',nargs='+')
    parser.add_argument('--seed',type=int,default=0)
    parser.add_argument('--count',type=int,choices=range(1,11),default=1)
    args=parser.parse_args()
    if args.case in ('batch','batch-broken','transport') and args.route!='ordinary':
        parser.error('Assisted trials are restricted to synthetic fixtures in this lab')
    if any((args.storage_scope,args.storage_file,args.storage_table,args.storage_columns)):
        if args.case!='transport' or not args.storage_scope or not args.storage_file or bool(args.storage_table)!=bool(args.storage_columns):
            parser.error("Storage diagnostics need transport and explicit scope/file; table and columns must be paired")
    LAB.mkdir(exist_ok=True)
    if args.case=='qualify' and (args.seed not in (1,5) or args.count!=1 or args.route!='ordinary' or not os.environ.get('SUPERVISOR_QA_WINDOWS_KIT')):
        parser.error("Qualification needs a pinned kit and --seed 1 or 5")
    if args.case in ('verify','verify-audio'):
        verify_provider(args.case=='verify-audio')
        sys.exit(0)
    for seed in range(args.seed,args.seed+args.count):
        home=tempfile.mkdtemp(dir=LAB,prefix='q')
        if args.case=='qualify':
            os.environ["SUPERVISOR_QA_LAB_DEVICES"]=str(Path(home).resolve())
        record=dict(case=args.case,seed=seed,route=args.route,directory=home,
                    started=g.utc(),expected='failed' if args.case=='batch-broken' else 'operated' if args.route=='direct' else dict(qualify='passed',batch='passed',settings='passed',archive='passed',broken='failed',noop='failed',transport='available').get(args.case,'blocked'),
                    build=g.digest({str(p.relative_to(ROOT)):sr.file_ref(p)['sha256'] for p in (ROOT/'supervisor').rglob('*')
                                    if p.suffix in ('.py','.txt','.json')}))
        if args.provider_probe:
            if args.case!="transport":
                parser.error("Provider probe is a transport diagnostic")
            record["provider_probe"]=True
        if args.storage_scope:
            record.update(storage_scope=args.storage_scope,storage_file=args.storage_file,
                          storage_table=args.storage_table,storage_columns=args.storage_columns)
        print(home,flush=True)
        start=time.monotonic()
        try:
            trial(args.case,seed,record)
        except Exception as exc:
            record['error']=str(exc)
            raise
        finally:
            record['seconds']=round(time.monotonic()-start,2)
            with (LAB/'ledger.jsonl').open('a',encoding='utf8') as f:
                print(json.dumps(record),file=f)
            print(str(record.get('results'))[:320],flush=True)
        if record['observed']!=record['expected']:
            sys.exit(1)
