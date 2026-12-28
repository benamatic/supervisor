# Windows and Linux application checks

Supervisor can implement and independently check an ordinary local CLI without a VM. Complex Windows or Linux application behavior may require an explicitly selected, registered native desktop provider. A working VM environment is separate from the application's actual acceptance.

For the v0.4.0 core candidate, evaluate Windows and Linux application workloads using existing authorized VM resources. Other platform and Docker/web qualification remains future work. Supervisor's local operator dashboard only needs its Python service and browser.

Inspect an existing native installation without launching a product:

```powershell
python -B tools/native_setup.py status --root NATIVE_ROOT
```

A reviewed runtime profile can supply a pinned desktop recipe and exact native check bindings. Provide it during intake or exact approval using `--runtime-profile RUNTIME_PROFILE.json`. Specify the intended application target during intake, and review the exact generated criteria. An explicit native criterion without a compatible selected resource is an actionable prerequisite; a simple local criterion can still use approved local observation.

If operator-owned VM resources need preparation, follow the native QA guide in `documentation/native-qa.md` in the Supervisor checkout. Creating or repairing a VM image is separately authorized and requires appropriate resources and licenses.

Template registration and earlier neutral fixture evidence do not establish current complex product delivery.
