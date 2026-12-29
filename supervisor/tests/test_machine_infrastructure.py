"""Focused disposable checks. No host changes or provider execution."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from supervisor import local_service as service, workspaces, service_web as web, infrastructure
from native_qa import setup, console, locations, readiness
from native_qa.local_web import LocalWeb


class MachineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.base))
        env.start()
        self.addCleanup(env.stop)
        self.anchors = [self.base/"first",self.base/"second"]
        for anchor in self.anchors:
            anchor.mkdir()
            workspaces.register(anchor)
        self.a,self.b = map(service.control,self.anchors)

    def test_shared_engine(self):
        import engine_settings as es, engines
        from supervisor import qa_activity
        a, b = self.a, self.b
        old = a / "agency"
        preset = dict(engine="codex", provider="openai", model="existing", reasoning_effort="low")
        service.write(old/"engine-settings.json",dict(default=preset,areas={}))
        service.write(old/"qa-recovery.json",True)
        service.write(old/"opencode-catalog.json",{"local-provider":["model"]})
        es.initialize(a, old)
        read = lambda root: web.get(None,root,"/api/settings")
        initial = read(b)
        self.assertEqual(initial["settings"]["default"],preset)
        pref = lambda root: web.get(None,root,"/api/qa-runs")["qa_recovery"]
        self.assertTrue(pref(a)["enabled"])
        self.assertFalse(pref(b)["enabled"])
        with self.assertRaises(es.RevisionConflict):
            web.mutate(None,b,"qa-recovery",dict(pref(a),enabled=True))
        self.assertIn("local-provider",[p["id"] for p in initial["providers"]])
        connection = dict(engine="codex",provider="openai",native_profile="work",
                          environment={"CODEX_HOME":"MY_CODEX_HOME"})
        web.mutate(None,b,"provider-connections",dict(registry=dict(version=1,connections={"shared":connection}),
                                                    revision=initial["connection_revision"]))
        update = dict(default=dict(preset,model="new",connection="shared"),
                      areas={"qa":dict(preset,model="independent")})
        payload = dict(settings=update,revision=initial["revision"])
        web.mutate(None,a,"settings",payload)
        with self.assertRaises(es.RevisionConflict):
            web.mutate(None,b,"settings",payload)
        es.initialize(b,b/"agency")
        self.assertEqual(read(b)["settings"],update)
        self.assertEqual(es.resolve(b/"agency","onboarding")["native_profile"],"work")
        cfg = dict(state_dir=str(b/"agency/intakes/new/profile/state"),engine_settings_root=str(old))
        self.assertEqual(es.resolve(engines.settings_root(cfg),"routed_qa")["model"],"independent")
        self.assertFalse(qa_activity.enabled(cfg))
        web.mutate(None,b,"qa-recovery",dict(pref(b),enabled=True))
        self.assertTrue(qa_activity.enabled(cfg))
        web.mutate(None,a,"qa-recovery",dict(pref(a),enabled=False))
        self.assertTrue(qa_activity.enabled(cfg))
        self.assertFalse(qa_activity.enabled(dict(cfg,state_dir=str(a/"agency"))))
        self.assertEqual(service.read(old/"engine-settings.json")["default"],preset)
        with patch.dict(os.environ, LOCALAPPDATA=str(self.base/"other-user")):
            other = service.control(self.anchors[1])
            self.assertNotEqual(read(other)["settings"],update)
            self.assertFalse(read(other)["connection_registry"]["connections"])

    def test_shared_reuse_and_pin(self):
        data = web.get(None,self.a,"/api/infrastructure")
        self.assertFalse(data["configured"])
        web.mutate(None,self.a,"infrastructure-installation",dict(root="@managed",revision=data["revision"]))
        shared = web.native_root(self.a)
        self.assertEqual(web.native_root(self.b),shared)
        self.assertEqual(web.get(None,self.b,"/api/infrastructure")["installation"],str(shared))
        with self.assertRaises(ValueError):
            infrastructure.connect(self.b,dict(root="@managed",revision=data["revision"]))
        old = self.base/"old"
        old.mkdir()
        service.write(self.b/"agency/native-qa-install.json",{"root":str(old)})
        service.write(self.b/"agency/current-intake.json",{"intake_id":"1"*32})
        self.assertFalse(infrastructure.can_switch(self.b))
        self.assertEqual(web.native_root(self.b),old)
        with self.assertRaises(ValueError):
            infrastructure.connect(self.b,dict(root="@managed",revision=infrastructure.revision(self.b)))
        custom = self.base/"custom"
        infrastructure.connect(self.a,dict(root=str(custom),create=True,revision=infrastructure.revision(self.a)))
        self.assertEqual(web.native_root(self.a),custom)
        self.assertEqual(web.native_root(self.b),old)

    def test_discovery_does_not_verify(self):
        root = self.base/"supervisor-linux-gold"/"managed"
        root.mkdir(parents=True)
        (root/".supervisor-native-qa").write_text("Supervisor native QA v1\n")
        disk = root/"gold.qcow2"
        disk.touch()
        missing = self.base/"base.qcow2"
        vm = dict(disk=str(disk),backing_chain=[dict(path=str(missing))])
        service.write(root/"capabilities.json",dict(manifest_version=setup.MANIFEST["version"],
                      registered=dict(linux=dict(vm=vm,verified=True))))
        view = infrastructure.describe(self.anchors[0],self.a)
        self.assertEqual(view["discovered"][0]["images"][0]["missing"],[str(missing)])
        data = dict(root=str(root),revision=view["selection_revision"])
        with self.assertRaisesRegex(ValueError,"backing"):
            infrastructure.connect(self.a,data)
        missing.touch()
        infrastructure.connect(self.a,data)
        self.assertEqual(readiness.inventory(root)["linux"]["status"],"attention")
        self.assertFalse((root/"console.sqlite").exists())
        self.assertEqual(web.native_root(self.b),root)

    def test_registered_desktop(self):
        from native_qa import contracts, vm
        from native_qa.manager import Manager
        root = self.base/"managed"
        folder = root/"enrollment/linux"
        folder.mkdir(parents=True)
        (root/".supervisor-native-qa").write_text("Supervisor native QA v1\n")
        disk = root/"gold.qcow2"
        disk.write_bytes(b"enrolled")
        service.write(folder/"endpoint.json", {"port":9443})
        guest = dict(disk=str(disk), sha256=vm.file_hash(disk), guest={"port":9443}, qemu={"root":"test"})
        reg = dict(vm=guest,verified=True,managed_node=True,project="setup",template=contracts.digest(guest),
                   verification_inputs="old",smoke="old-proof",build_role={"status":"passed"})
        registry = dict(manifest_version=setup.MANIFEST["version"], registered={"linux":reg})
        service.write(root/"capabilities.json",registry)
        service.write(root/"health-linux.json",dict(ok=True,registration=contracts.digest(reg),checked=readiness.time.time()))
        self.assertTrue(readiness.inventory(root)["linux"]["reverify"])
        self.assertEqual(readiness.inventory(root)["linux"]["status"],"attention")
        with patch.object(console,"execute",return_value={"state":"queued"}) as enqueue:
            data = dict(root=str(root),revision=infrastructure.revision(self.a),verify="linux")
            infrastructure.connect(self.a,data)
            enqueue.assert_called_once()
            self.assertEqual(enqueue.call_args.args[1],"infra.check")
            enqueue.reset_mock()
            service.write(root/"health-linux.json",dict(ok=False,error="failed"))
            infrastructure.auto_check(self.b)
            enqueue.assert_not_called()
            service.write(root/"health-linux.json",dict(ok=True,checked=0))
            infrastructure.auto_check(self.b)
            enqueue.assert_called_once()
        payload = dict(platform="linux",media=str(disk),authorize=True,licenses=True)
        job = "1"*32
        config = dict(vm=guest,app="fixture",artifact=dict(path=str(folder/"fixture")))
        with patch.object(setup,"verification_identity",return_value=setup.verification_identity("linux")), patch.object(readiness.qemu,"tools"), patch.object(readiness,"command") as command, \
                patch.object(Manager,"evidence_config",return_value=config), patch.object(setup,"smoke_platform") as run:
            run.side_effect = ValueError("negative control failed")
            with self.assertRaisesRegex(ValueError,"negative control failed"):
                readiness.run(root,"infra.setup",payload,job)
            command.assert_not_called()
            self.assertNotIn("build_role",run.call_args.args[2])
            self.assertEqual(setup.registered_capabilities(root)["linux"],reg)
            self.assertEqual(readiness.inventory(root)["linux"]["status"],"error")
            run.reset_mock()
            disk.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"checksum"):
                readiness.run(root,"infra.check",payload,job)
            run.assert_not_called()
            disk.write_bytes(b"enrolled")
            run.side_effect = None
            run.return_value = dict(reg,smoke="fresh",negative_control="negative",guest_job={"status":"passed"})
            with patch.object(setup,"compatible_registration",return_value=True):
                self.assertEqual(readiness.run(root,"infra.check",payload,job)["state"],"ready")
            self.assertEqual(setup.registered_capabilities(root)["linux"]["smoke"],"fresh")
            self.assertEqual(readiness.inventory(root)["linux"]["status"],"ready")

    def test_guided_setup_authority_and_cache(self):
        from native_qa import onboard_image as media
        import hashlib
        payload = dict(platform="windows", guided=True, authorize=True, licenses=True)
        with patch.object(media.setup, "download") as download:
            with self.assertRaisesRegex(ValueError,"registration"):
                media.prepare(self.base,payload,Mock())
            with self.assertRaisesRegex(ValueError,"Authorize"):
                media.prepare(self.base,dict(payload,platform="linux",authorize=False),Mock())
            with patch.object(media.setup,"registered_capabilities",return_value={"linux":{"verified":True}}):
                with self.assertRaisesRegex(ValueError,"already registered"):
                    media.prepare(self.base,dict(payload,platform="linux"),Mock())
            cached = self.base/"image.iso"
            cached.write_bytes(b"approved")
            digest = hashlib.sha256(b"approved").hexdigest()
            self.assertEqual(media.pinned(self.base,cached.name,"https://example.org",digest,Mock()),cached)
            cached.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError,"changed"):
                media.pinned(self.base,cached.name,"https://example.org",digest,Mock())
            download.assert_not_called()

    @unittest.skipUnless(os.name=="nt","Windows WIM setup")
    def test_guided_windows_wim_arguments(self):
        from native_qa import onboard_image as media
        iso = self.base/"evaluation.iso"
        iso.write_bytes(b"synthetic")
        payload = dict(platform="windows", guided=True, authorize=True, licenses=True, evaluation=True)
        with patch.object(media.qemu,"toolchain",return_value=dict(root=str(self.base),accel="whpx")), \
                patch.object(media,"pinned",return_value=iso) as fetch, patch.object(media,"private_directory"):
            chosen = media.prepare(self.base,payload,Mock())
            self.assertEqual(fetch.call_args.args[2:4], (media.WINDOWS_URL,media.WINDOWS_HASH))
            args = readiness.command(self.base,chosen)
            self.assertEqual(args[args.index("--windows-install-iso")+1],str(iso))
            self.assertEqual(args[args.index("--windows-image-index")+1],"2")
            self.assertNotIn("--vm-disk",args)

    def test_cached_windows_base(self):
        from native_qa import onboard_image, windows_base
        spec = dict(root=str(self.base),accel="whpx")
        folder = self.base/"windows-base"/windows_base.recipe_identity(onboard_image.WINDOWS_HASH,spec,2)
        folder.mkdir(parents=True)
        disk = folder/"base.qcow2"
        disk.write_bytes(b"fixture")
        service.write(folder/"base.json",dict(identity=folder.name, disk=str(disk),qemu=spec,sha256=windows_base.sha(disk)))
        cached, checksum = onboard_image.cached_windows_base(self.base,spec)
        self.assertEqual(cached,disk)
        self.assertIsNone(onboard_image.cached_windows_base(self.base,dict(spec,root="different")))
        disk.write_bytes(b"changed")
        with patch.object(readiness.qemu,"toolchain",return_value=spec), self.assertRaisesRegex(ValueError,"changed"):
            readiness.command(self.base,dict(platform="windows",media=str(disk),authorize=True,licenses=True,
                                             expected_base=checksum))

    def test_prepared_windows_disk(self):
        from native_qa import windows_disk
        payload=dict(platform="windows",authorize=True,licenses=True)
        with patch.object(readiness.qemu,"toolchain",return_value=dict(root="fixture",accel="whpx")), patch.object(
                windows_disk,"import_disk",return_value=(self.base/"base.qcow2","a"*64)) as convert:
            for ext in ("vhdx","vhd"):
                disk=self.base/("base."+ext)
                disk.touch()
                args=readiness.command(self.base,dict(payload,media=str(disk)))
                self.assertEqual(args[args.index("--vm-disk")+1],str(self.base/"base.qcow2"))
                self.assertNotIn("--windows-install-iso",args)
                with self.assertRaises(ValueError):
                    readiness.command(self.base,dict(payload,media=str(disk),platform="linux"))
            self.assertEqual(convert.call_count,2)

    def test_guided_debian_arguments(self):
        from native_qa import onboard_image as media
        import hashlib
        payload = dict(platform="linux",guided=True,authorize=True,licenses=True)
        tool = self.base/"appimagetool"
        tool.write_bytes(b"fixture")
        disk = self.base/"desktop.qcow2"
        disk.touch()
        (self.base/"setup-media/linux").mkdir(parents=True)
        with patch.object(media.qemu,"toolchain",return_value=dict(root=str(self.base),accel="whpx")), \
                patch.object(media,"pinned",return_value=tool), patch.object(media,"graphical_base",return_value=disk), \
                patch.object(media,"TOOL_HASH",hashlib.sha256(b"fixture").hexdigest()):
            args = readiness.command(self.base,media.prepare(self.base,payload,Mock()))
            self.assertEqual(args[args.index("--vm-disk")+1],str(disk))
            self.assertIn("--guest-linux-tools-sha256",args)

    def test_parallel_quick_setup(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from native_qa import quick_setup
        root = self.base/"shared"
        rendezvous = threading.Barrier(2, timeout=5)
        jobs = {"windows": "a"*32, "linux": "b"*32}
        def queue(key, job):
            payload = dict(platform=key, authorize=True, licenses=True, evaluation=True)
            console.execute(root, "infra.quick", payload, job, console.snapshot(root)["revision"])
        def prepare(path, payload, notify):
            rendezvous.wait()
            return payload
        def publish(path, action, payload, job):
            self.assertIsNone(quick_setup.try_lock(path/"console.lock"))
            return {"state": "ready"}
        with patch("subprocess.Popen"):
            for key, job in jobs.items():
                queue(key, job)
            with self.assertRaisesRegex(ValueError, "already active"):
                queue("linux", "c"*32)
            with self.assertRaisesRegex(ValueError, "Desktop setup"):
                queue("qemu", "d"*32)
        with patch.object(quick_setup, "prepare", prepare), patch.object(readiness, "run", publish):
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda j: console._worker(root, j), jobs.values()))
        rows = console.snapshot(root, owner="other")["jobs"]
        self.assertEqual({r["target"]: r["state"] for r in rows}, dict.fromkeys(jobs, "completed"))
        with console._db(root) as db:
            db.execute("UPDATE operations SET state='preparing'")
        with quick_setup.try_lock(root/"prepare-linux.lock"):
            console.reconcile(root)
        states = {r["target"]: r["state"] for r in console.snapshot(root)["jobs"]}
        self.assertEqual(states, {"linux": "preparing", "windows": "interrupted"})

    def test_quick_setup_tools_and_download(self):
        import io, hashlib
        from native_qa import quick_setup
        folder = self.base/"qemu"
        def install(payload):
            folder.mkdir()
            for name in locations.TOOLS["qemu"]:
                (folder/(name+(".exe" if os.name == "nt" else ""))).touch()
        with patch.object(locations, "defaults", return_value={"qemu":folder}), patch.object(
                locations, "find", side_effect=lambda k: locations.resolve(k,folder)), patch.object(
                readiness, "install_qemu", side_effect=install) as installer:
            for _ in range(2):
                self.assertEqual(quick_setup.ensure_qemu(self.base, Mock()), str(folder))
            installer.assert_called_once()
            with patch.object(locations.os, "replace", side_effect=PermissionError):
                locations.remember("qemu", folder)
            replace = os.replace
            attempts = []
            def transient(src, dst):
                attempts.append(src)
                if len(attempts) == 1:
                    raise PermissionError
                replace(src, dst)
            with patch.object(locations.os, "replace", transient):
                locations.remember("qemu", self.base)
            self.assertEqual(locations.saved_folder("qemu"), self.base)
            self.assertEqual(len(attempts), 2)
        response = io.BytesIO(b"abc")
        response.headers = {"Content-Length":"3"}
        report = Mock()
        with patch("urllib.request.urlopen", return_value=response):
            setup.download("https://example.invalid", self.base/"media", "sha256",
                           hashlib.sha256(b"abc").hexdigest(), report)
        report.assert_called_once_with("media", 3, 3, 0)

    def test_tools_and_progress(self):
        folder = self.base/"tools"
        folder.mkdir()
        for key,tools in locations.TOOLS.items():
            for tool in tools:
                (folder/(tool+(".exe" if os.name=="nt" else ""))).touch()
            locations.remember(key,folder)
            with patch.dict(os.environ,{"SUPERVISOR_"+key.upper()+"_ROOT":""}):
                self.assertEqual(locations.find(key),str(folder))
        job = "f"*32
        with self.assertRaisesRegex(ValueError,"No registered"):
            readiness.run(self.base,"infra.check",{"platform":"windows"},job)
        self.assertIn("Verifying",readiness.steps(self.base,job)[0]["label"])
        self.assertFalse(readiness.inventory(self.base)["windows"]["registered"])

    def test_manual_vm_scope(self):
        identity = "a"*32
        with console._db(self.base) as db:
            db.execute("INSERT INTO workspace_owners VALUES (?,?)",(identity,infrastructure.scope(self.a)))
            db.execute("INSERT INTO instances VALUES (?, 'windows', 'v', 512, 'ready', 0, 0)",(identity,))
        self.assertEqual(console.snapshot(self.base,owner=infrastructure.scope(self.b))["instances"],[])
        self.assertEqual(len(console.snapshot(self.base,owner=infrastructure.scope(self.a))["instances"]),1)
        with self.assertRaisesRegex(ValueError,"another workspace"):
            console.execute(self.base,"infra.stop",dict(instance=identity),"b"*32,owner=infrastructure.scope(self.b))

    def test_names_and_switch(self):
        for value in (" ","x"*81,None,"a\nb"):
            with self.assertRaises(ValueError):
                service.validate(dict(objective="test",project_name=value))
        for root,label in ((self.a,"Notes"),(self.b,"Planner")):
            service.write(root/"agency/current-intake.json",dict(project_name=label,intake_id="a"*32))
        self.assertEqual([p["name"] for p in workspaces.catalog(self.a)["projects"]],["Notes","Planner"])
        with self.assertRaises(ValueError):
            workspaces.switch(self.a,"../other")
        with patch.object(service,"alive",return_value=True), patch.object(service,"request",
                return_value={"url":"http://127.0.0.1:1234/#operator=sample"}) as request:
            self.assertIn("url",workspaces.switch(self.a,self.b.name))
            request.assert_called_once_with(self.anchors[1],"operator-link",{})

    def test_shutdown_disconnect_waits_for_owned_child(self):
        provider = LocalWeb(self.base/"test")
        lease = {"id":"a"*32}
        path = provider.directory(lease)
        path.mkdir()
        (path/"ready.json").touch()
        child = Mock()
        provider.processes[lease["id"]] = child
        with patch.object(provider,"request",side_effect=ConnectionAbortedError):
            provider.destroy(lease)
        child.wait.assert_called_once()
        self.assertFalse(path.exists())
