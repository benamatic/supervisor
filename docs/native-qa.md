# Native behavioral QA

Use the current [v0.4.0 native QA guide](../documentation/native-qa.md) for registered resource preparation, reviewed Windows/Linux binding and actual independent observations. See [native configuration and actions](../documentation/reference/native-contracts.md) for the exact bounded check and guest-job format.

The core workflow uses the simplest supported observation. An ordinary local CLI does not require a VM. Use a native desktop provider only for reviewed Windows/Linux criteria that genuinely need a candidate to be installed or observed in a guest.

## Inspect an existing installation

```powershell
python -B tools/native_setup.py status --root NATIVE_ROOT
```

Supply a reviewed runtime profile to ordinary intake or exact approval using `--runtime-profile RUNTIME_PROFILE.json`. It must contain compatible, operator-owned native resources and exact typed check mappings for the reviewed criterion IDs. Registration and runtime ownership are verified before admission. A missing native observation capability remains a precise prerequisite.

Independent QA selects a reviewed observation and trusted code verifies the actual candidate-bound evidence. Recovery and completion preserve all approved requirements. Use the [command reference](../documentation/reference/cli.md) to respond to blockers and inspect the current project status.

The owner will evaluate Windows/Linux application workloads manually against the core candidate. Local dashboard operation requires no new VM or Docker provisioning. Broader platform/provider testing is deferred. Earlier [native preparation procedures](https://github.com/benamatic/supervisor/blob/v0.3.13/docs/native-qa.md) remain historical references for separately commissioned infrastructure work.
