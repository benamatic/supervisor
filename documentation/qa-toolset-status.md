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

The optional toolkit also exposes monitor placement. Multi-monitor operation, physical microphone and speaker behavior, general dictation and arbitrary third-party applications remain outside this measurement. Guest qualification covers the tested environment and backend. A QA planner can request only the actions allowed by the approved provider. Each product criterion requires its own admitted evidence.
