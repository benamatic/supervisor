# Windows QA capabilities in v0.4.4

The controlled single-screen run exercised these tools on a Windows VM. Each tool passed five first-attempt cases on the same toolkit build. The 190 attempts used no retries or QA model calls. The separate repair exercise required four QA invocations. See [execution and verification](qa-execution-plan.md).

| Capability | Tools | Passed |
| --- | --- | ---: |
| Pointer and keyboard | Move, hover, click, double-click, right-click, drag, scroll, shortcut, key combination | 45/45 |
| Window management | Position, resize | 10/10 |
| Visual observations | Screenshot, OCR, image match | 15/15 |
| Clipboard | Windows clipboard with restoration, private data transfer | 10/10 |
| Audio | Speech synthesis, constrained speech recognition, virtual playback, loopback capture | 20/20 |
| File dialogs | Open, Save As | 10/10 |
| Desktop apps | Launch, identify, activate, read text, multiline entry, save, reopen | 35/35 |
| Edge | Navigate, fill, select option, submit with local server verification | 20/20 |
| Execution controls | Wait, timeout, error detection, cancel, cleanup | 25/25 |

Physical microphone and speaker behavior, general dictation and arbitrary third-party applications remain outside this measurement. Guest qualification covers the tested environment and backend. A QA planner can request only the actions allowed by the approved provider. Each product criterion requires its own admitted evidence.

## Windows Sandbox lab

On December 30, 2026 the integrated hidden client completed all 190 single-monitor checks without retries in run `tools-b7975da`. Guest playback was muted and loopback still passed. The [independent task campaign](implementation-status.md#hidden-windows-sandbox) uses a separate scorer and does not count these diagnostics as QA tasks.

The opt-in lab runs synthetic tool checks. [Project Sandbox testing](infrastructure-042.md#windows-testing) uses a separate observer inside the guest. It cannot approve a release or replace the independent QEMU observer. Use Windows 11 with Windows Sandbox enabled, any required restart completed and the [Microsoft Sandbox CLI](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-cli) available.

From the source checkout use the pinned CPython 3.13 toolkit environment and build a new archive with `python tools/pack_windows_qa.py ABSOLUTE_OUTPUT_PATH`. Set `SUPERVISOR_QA_WINDOWS_KIT` to that absolute path and `SUPERVISOR_QA_WINDOWS_KIT_SHA256` to the printed digest. The archive stays outside the distribution.

Create a separate local asset directory containing the Windows x64 CPython 3.13 wheels for `pocketsphinx==5.1.1` and `tesserocr==2.13.0` from PyPI and `eng.traineddata` from the Tesseract tessdata_fast repository. Run `python tools/pack_sandbox_languages.py ASSET_DIRECTORY KIT_DIRECTORY/languages.zip`. The builder checks each file against its SHA-256 pin. Keep the resulting archive beside the toolkit and set `SUPERVISOR_QA_WINDOWS_LANGUAGES_SHA256` to the printed digest. Both archives are verified again inside the guest. Neither archive ships with Supervisor.

- `python tools/supervisor.py sandbox-qa prepare` validates and stages the pinned kit without launching a desktop.
- `python tools/supervisor.py sandbox-qa scout` runs one attempt per available tool.
- `python tools/supervisor.py sandbox-qa qualify` requests five attempts per tool. The QA lab uses the same transport via `python tools/qa_lab.py sandbox --seed 5`.
- Installed releases use `python supervisor.py sandbox-qa qualify` from the installation folder.

Supervisor starts and connects to a uniquely identified interactive sandbox with networking, host clipboard and microphone sharing disabled. The guest receives a read-only kit and a dedicated writable results directory. The guest must echo the session identity before QA sends a fixed request. Supervisor checks the response identity, full inventory, attempt sequence, retries and expected versus observed pairs.

The client opens on a private desktop. Run only when Sandbox is free. Before running diagnostics the guest bootstrap mutes and verifies the guest playback endpoints. Loopback still measures the signal. No host volume changes are requested. Follow `output/attempts.jsonl` for individual attempts. Inspect `output/report.json` and `summary.json` in the printed run directory. Qualification requires five successful checks for each of the 38 tools. Rebuild older toolkit archives from this checkout before testing. The controller requests shutdown only for its own Sandbox ID.

The guest uses real Microsoft Edge against a guest-local page. Calculator and Notepad are unavailable in the tested image. A separate Win32 test program supplies buttons, a display, an editor and a Save command. These checks exercise native input and file handling. They do not demonstrate Calculator arithmetic, Notepad compatibility or UI Automation provider support. Use a provisioned Windows VM for those checks.

The Sandbox path uses Tesseract for English single-line screenshots, Windows speech synthesis, PocketSphinx for a fixed vocabulary of synthesized phrases, and Remote Audio loopback for speaker checks. This does not qualify microphone input or arbitrary dictation. Browser, OCR and private data transfer run in separate processes so their failures can be reported independently.
