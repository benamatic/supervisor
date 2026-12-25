# Configure desktop VMs

Windows and Linux desktop checks require configured native VM roles. Supply authorized installation media and pinned resources, sufficient disk space, QEMU tooling and host virtualization support. Windows setup requires a licensed interactive desktop. Linux setup requires a graphical system with the documented accessibility and isolation tools.

Use `python -B tools/native_setup.py --help` from the Supervisor checkout to inspect setup options. Follow `documentation/native-qa.md` for exact installation and repair commands. Installation can require host authorization and license acceptance.

A registered VM role establishes platform readiness only. Product builds and acceptance checks still need their own evidence.

For the pinned coordinator runtime, use an authorized Windows Python installer
and its independently verified SHA-256. From the Supervisor checkout, provision
into a new directory.

```powershell
python -B tools/provision_runtime.py --installer INSTALLER --sha256 SHA256 --prefix RUNTIME_DIRECTORY
```

Supply that directory with `submit --runtime RUNTIME_DIRECTORY`. Install any
product-specific dependencies in the approved runtime or pinned toolchain before
launching work.
