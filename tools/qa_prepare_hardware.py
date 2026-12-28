"""Create a disposable hardware test overlay. Never modify the registered image."""
import time, uuid, tempfile
from pathlib import Path
import qa_lab as lab
from native_qa import setup, qemu, desktop_prepare, vm
from native_qa.build import sha

PS=r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

def prepare():
    base=setup.registered_capabilities(Path(lab.read(lab.LAB/"provider.json")["root"]))["windows"]["vm"]
    template=vm.verify_template(base,always_hash=True)
    work=Path(tempfile.mkdtemp(dir=lab.LAB,prefix="hardware-"))
    print(work,flush=True)
    state=dict(name="sqa-prepare-"+uuid.uuid4().hex,endpoint={})
    port=qemu.port()
    deadline=time.monotonic()+240
    proc=qemu.launch(work,state,base,4096,work/"vm.json","windows",bootstrap_port=port)
    agent=None
    try:
        agent=desktop_prepare.wait_for_agent(proc,state,port,deadline,work/"qemu.log")
        def ps(script):
            print(agent.execute(PS,["-NoProfile","-NonInteractive","-Command",script]),flush=True)
        ps(r"""$ErrorActionPreference='Stop'
Set-Service AudioEndpointBuilder -StartupType Automatic
Set-Service AudioSrv -StartupType Automatic
Get-Service AudioSrv,AudioEndpointBuilder | Format-Table Name,StartType
Get-ChildItem C:\Windows\System32\*calc*.exe | Select-Object Name
""")
        agent.stream.write(b'{"execute":"guest-shutdown","arguments":{"mode":"powerdown"}}\n')
        proc.wait(timeout=80)
        disk=work/"guest.qcow2"
        stat=template.stat()
        entry=dict(path=str(template),size=stat.st_size,mtime_ns=stat.st_mtime_ns,file_id=stat.st_ino,
                   sha256=base["sha256"],format="qcow2")
        lab.save(work/"hardware.json",dict(disk=str(disk),sha256=sha(disk),parent=entry))
        lab.save(lab.LAB/"audio.json",lab.sr.file_ref(work/"hardware.json"))
    finally:
        if agent:
            agent.close()
        if proc.poll() is None:
            qemu.stop(state)

if __name__=="__main__":
    prepare()
