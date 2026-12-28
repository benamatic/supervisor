# Windows and Linux application checks

Supervisor can implement and independently check an ordinary local CLI without a VM. Complex Windows or Linux application behavior may require an explicitly selected, registered native desktop provider. A working VM environment is separate from the application's actual acceptance.

### Set up QEMU in Infrastructure

1. Create a managed installation or select a verified installation. Choose Windows or Linux and open **Configure**.
2. Check host resources and supply QEMU, trusted media and any required guest tools. Review the proposed setup and authorize only the intended operations.
3. Run **Set up and verify**. Resolve the reported prerequisite and recheck if the provider needs attention. Green indicates tested capabilities for the resource.
4. Open the console to observe a guest. Taking control of a QA session interrupts its test and requires a clean replay.

Desktop setup and guest control still need live qualification. The local dashboard works without a VM.

Inspect an existing native installation without launching a product:

```powershell
python -B tools/native_setup.py status --root NATIVE_ROOT
```

A reviewed runtime profile can supply a pinned desktop recipe and exact native check bindings. Provide it during intake or exact approval using `--runtime-profile RUNTIME_PROFILE.json`. Specify the intended application target during intake, and review the exact generated criteria. An explicit native criterion without a compatible selected resource is an actionable prerequisite; a simple local criterion can still use approved local observation.

If operator-owned VM resources need preparation, follow the native QA guide in `documentation/native-qa.md` in the Supervisor checkout. Creating or repairing a VM image is separately authorized and requires appropriate resources and licenses.

Template registration and earlier neutral fixture evidence do not establish current complex product delivery.
