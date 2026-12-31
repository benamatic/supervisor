# Windows QA execution and evidence plan

See the [standalone QA Testing Lab](qa-testing-lab.md) for the separate live visual workflow and its [measured results](implementation-status.md).

## Decision

Supervisor owns environment readiness, staging, isolation, evidence admission, call limits and repair routing. Independent QA chooses observable checks and explains measured discrepancies. The guest performs bounded actions and reports its own diagnostics. Supervisor compares the observations with the protected expectations. The candidate and the agent cannot issue a passing receipt.

Focus on reliable observations and fewer model invocations. A fast response with missing evidence remains blocked.

## Research and design rationale

* [QEMU Guest Agent reference](https://www.qemu.org/docs/master/interop/qemu-ga-ref.html) describes guest-ping and process status. A responsive agent establishes transport health. Check desktop session, candidate identity, foreground ownership and observation capability separately.
* [Microsoft foreground activation](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow) explains why a runnable desktop can deny foreground activation. The standalone mixed run reproduced a denied activation. Isolate focus-sensitive workers and stop before input when the owner changes.
* [pytest fixtures](https://docs.pytest.org/en/stable/how-to/fixtures.html) and [Playwright fixtures](https://playwright.dev/docs/test-fixtures) support sharing costly setup while keeping test state isolated. Share plans, verified binaries and initial discovery. Keep separate overlays for independently mutable product state unless a single explicitly ordered journey needs the prior state.
* [Playwright reporter events](https://playwright.dev/docs/api/class-reporter#reporter-on-test-end) keep test status and errors separate from suite completion. Record one result per original criterion and target. A late failure cannot erase already measured independent outcomes.

## Implementation sequence

1. Before planning, check the selected provider's registration and readiness. Use the existing native manager and Windows source staging script to verify the pinned candidate, runtime and compiled adapter, prepare the disposable VM, launch as the limited user, challenge the serial helper and collect initial capabilities. Never install dependencies from a model-authored command. Missing infrastructure goes to readiness recovery.
2. Use the operator's exact registered checks when they cover the assignment. Otherwise group dynamic desktop targets within one candidate and platform in original order, eight at most per request. Reject missing, invented or duplicate IDs before dispatch. Require a separate bounded script per case. The initial screenshot is discovery evidence only.
3. Run inputs locally with no model calls in ordinary replay. A changed frame before dispatch can be reacquired. Never retry an uncertain write or gesture. For a single ordered journey, give each checkpoint an ID, expected and actual text, capture hash, status and reason. Stop dependent actions after an unresolved prerequisite. Independent cases continue. Keep the host QMP capture, native receipt verification and screenshot digest checks independent of guest self-report.
4. Group the final semantic review of measured desktop evidence. A missing measurement, lost focus or OCR miss is a testing gap. Require independent corroboration on separate leases before a dynamic product failure can trigger Engineering. Supervisor retains the original assignment, candidate and obligations when asking Engineering for repairs. Regenerate evidence on the changed candidate. Infrastructure repair stays outside Engineering.
5. Qualify additional tools individually on disposable guests. Preserve platform-specific capability checks. Never claim physical microphone, speaker, multi-display, browser or file-dialog evidence based solely on a host test. Only enable an action in product verification once its independent observation and failure controls work on the same provider.

## Model cost controls

For N compatible dynamic cases on one platform, the default desktop planning budget is ceil(N/8) invocations. One consolidated review is requested only when the protected plan requires a review of measurable evidence. There is no ordinary per-click walk in final desktop QA. Explicit assisted recovery has a shared allowance of four script repair requests across the assignment. The separate approved-check path can omit selection altogether. Local, web and other department calls remain separate. Engine invocations are not a measurement of network requests inside a model session.

The host records desktop-batch.json in the cycle evidence directory with target IDs, reasons, receipt references and invocation counts. The coordinator uses the original protected result and admission policy. Preserve raw captures locally. Do not send full VM logs or credentials to a planner.

## Source checkout and release ZIP

The v0.4.4 installer includes the QA coordinator, native observers and runtime. The optional toolkit builder, qualification scripts, regression suite and test fixtures require the [v0.4.4 source tree](https://github.com/benamatic/supervisor/tree/v0.4.4). Run the commands below from that checkout. No operator data, VM image, private archive or trial ledger ships in the ZIP.

## Live demonstration and boundaries

Run the synthetic disposable journey in a development checkout with an already qualified managed Windows template.

    python -B tools/qa_lab.py batch

This invokes the fixed profile fixture, then exercises launch, opening Settings, editing, saving and reopening on one disposable VM. It writes checkpoints.json and transport.json below the printed private trial location. It requires no model or product approval and never advances a project. The diagnostic fixture is separate from protected product acceptance.

Run focused orchestration checks from the checkout in PowerShell.

    $env:PYTHONPATH=".;supervisor"
    python -B -m unittest supervisor.tests.test_qa_batch supervisor.tests.test_final_infrastructure.InfrastructureTests.test_desktop_plan_and_replay

The controlled multi-criterion final QA trial below exercised independent receipts, a defect and a measured repair rerun. A production project trial with an unavailable prerequisite remains open. Keep automatic cross-criterion VM state sharing disabled until each checkpoint can be bound to its own approved observation and replayed independently.

## Staging the private Windows package

The source deployment includes the constrained launcher, host screen collector and verifier by default. To add the 39-tool Python package, use an operator-controlled 64-bit CPython 3.13 virtual environment outside the project, with the dependencies from tools/windows_qa/requirements-individual.txt already installed. The development host uses a separate Python to run Supervisor. Build the archive once outside the candidate and control trees. The builder refuses an existing destination. Keep the output private.

    $bundle = Join-Path $env:TEMP "supervisor-windows-kit.zip"
    & $kitPython -B tools/pack_windows_qa.py $bundle
    $env:SUPERVISOR_QA_WINDOWS_KIT = $bundle
    $env:SUPERVISOR_QA_WINDOWS_KIT_SHA256 = (Get-FileHash -Algorithm SHA256 $bundle).Hash.ToLowerInvariant()
    python -B tools/qa_lab.py batch

Set $kitPython to the trusted virtual environment's python.exe. Preserve the printed digest when moving or reusing the package. Check it against the trusted build before setting the host environment. These two variables apply to the process that starts the QA runner. Existing services and approved projects are unchanged.

The builder reads pinned wheel records, the local runtime and an explicit script list. It skips browser installers and developer files. The selected archive digest participates in the candidate recipe. The loader checks the archive digest, bounded member inventory, safe relative paths and expanded size before launching the disposable guest. A fixed diagnostic imports the inventory and runs seven non-input checks. A loaded tool is not automatically permitted to send input. The QA model can only request approved verbs. Desktop and speech diagnostics do not prove a product requirement. A deployment that needs a physical device, Edge or an additional display needs that resource in its own environment.

## Failure control

    python -B tools/qa_lab.py batch-broken

This changes only the fixture's persistence behavior. The expected result is a failed reopen checkpoint with an explicit old value visible. Missing text alone blocks the observation. Both the positive and negative lab commands exit successfully when the diagnostic matches its intended outcome. Neither supplies a production release receipt.

## Single-screen qualification and repair exercise

The Windows toolkit and both guest campaigns cover the same 38 tools on one display. Run these commands from the development checkout on a Windows host with a registered managed template. Use the pinned toolkit virtual environment described above. Archive creation requires a new filename. The QA lab and the derived audio image stay under the private temporary lab directory.

```powershell
python -B tools/qa_lab.py verify
python -B tools/qa_prepare_hardware.py
python -B tools/qa_lab.py verify-audio
$bundle = Join-Path $env:TEMP ("qa-" + [guid]::NewGuid() + ".zip")
& $kitPython -B tools/pack_windows_qa.py $bundle
$env:SUPERVISOR_QA_WINDOWS_KIT = $bundle
$env:SUPERVISOR_QA_WINDOWS_KIT_SHA256 = (Get-FileHash $bundle).Hash.ToLowerInvariant()
python -B tools/qa_lab.py qualify --seed 5
if ($LASTEXITCODE -ne 0) { throw "Review the qualification ledger" }
python -B tools/qa_repair_lab.py
python -B tools/qa_trial_index.py
```

Use a dedicated PowerShell session. The verify command creates the private provider selection used by the preparation tool. It starts an owned child disk using the preparation channel, sets the two Windows audio services to automatic on that disk, shuts down and records the disk digest and parent. The separate readiness command runs the positive, negative, restricted interactive and build checks on the child image. Only the qualification harness requests QEMU HD audio with a silent backend. The guest sees a playback endpoint. Speech uses files and a constrained vocabulary. The guest capture check uses WASAPI loopback through PyAudioWPatch and compares a synthetic tone's measured frequency against the requested frequency. Only the virtual guest speaker is used. Physical audio devices and arbitrary dictation remain outside this scope.

The launcher compiles the additional diagnostic verbs only for the explicit lab configuration. A one-sample scout uses seed 1. The scored campaign uses seed 5 and executes five different indices for each tool on one fresh guest with no per-failure retry. It records the package digest, per-attempt timings, observations and errors. The host checks the exact tool inventory, sample count, ordering, zero retries and every expected/actual pair. These diagnostics measure the toolkit. Product QA still requires independently verified receipts.

The repair exercise uses a synthetic profile editor. It calls final QA and the sprint repair decision on two isolated candidate snapshots within the same project. A controlled one-line save fix is applied only after a verified failure routes to repair. No Engineering model writes the patch. A real QA planner and reviewer are requested on each candidate. Each original criterion must have independent receipts, failed observations must repeat on two leases and both cases must pass after the change. No real project is promoted. The invocation ledger counts Supervisor engine launches. Transport-level requests within each model session are outside this counter.

### Scored package

The development trial used a private kit with SHA-256 `eedb71401427a6223ea7e45b988026f4ae69764c2f4ce2651ee8c099405a5049`. Earlier diagnostic runs found guest compatibility and audio endpoint issues. The lab index generator includes exploratory failures. The last scout returned 38 passes and the original host scorer marked it blocked because it treated integer and floating-point representations of equal drag coordinates differently. The adjusted comparator rejects changed coordinates and distinguishes booleans from numbers. The subsequent scored run used the identical archive in a fresh guest. All 38 single-screen tools passed five times in 224.26 seconds. There were no retries. Audio capture used the guest virtual speaker loopback to measure 399, 440, 481, 521 and 560 Hz for targets of 400, 440, 480, 520 and 560 Hz. The toolkit still has a separate private AudioGraph method for the standalone host. This guest score does not qualify that backend.

The qualification target was Windows Server with classic Calculator, classic Notepad, Edge 86 and a single 1024 by 768 display. The browser tests used isolated profiles and a local-only HTTP fixture. The older browser path checks control labels, hit testing, visibility and focus before using Playwright mouse and keyboard operations. The virtual machine remained isolated from external networking. Each guest tool check compares its own observable result. Final QA has a separate layer of host-side screenshot and receipt verification.

### Controlled repair result

The two-criterion trial ran through the development final QA entry point, validation and sprint repair decision. QA produced one grouped plan and one grouped review on each candidate. The launcher collected independent evidence across five leases. The four criterion receipts have distinct digests. A fresh private trial index includes assertion outcomes, screenshot digests and the relevant visible fixture text. It retains failed diagnostics and omits raw guest images.

| Candidate | Save and reopen | Cancel | Routing | Seconds | Engine invocations |
| --- | --- | --- | --- | ---: | ---: |
| Broken | Maple before Save, Cedar on reopen in both trials | Passed | Repair saving only | 329.30 | 2 |
| Repaired | Maple before and after reopening | Passed | No further repair | 231.72 | 2 |

Both runs recorded cleanup. Exactly one repair round was recorded. The original contract and project identity remained stable. The candidate hashes changed. The lab verified the single-line fixture correction. Each plan included one command to inspect the fixture. Each review used no commands. The engine reported four turns, 91,216 input tokens including 28,536 cached tokens, and 1,020 output tokens. Per-interaction execution and corroboration used no additional planner turns. Internal API request counts are unavailable. The high input total warrants measuring prompt size before expanding the number of cases. This was an isolated exercise with a deterministic patch. It did not run the Engineering department, promote a project, modify a user project or install a service.

## Independent failures

Run all eligible checks before routing results. Keep a unique, independently validated scenario when another proposal fails validation. An unusable dynamic batch can be retried per target within the assignment budget. Desktop scripts bind by case ID. Ambiguous or missing scripts need assistance or remain blocked. Operator interruption, lost ownership and invalid evidence still prevent admission. A blocked or unattempted obligation cannot count toward verified delivery.

## Longer runs and retests

Unpinned web selection groups at most four criteria. Other ordinary groups allow up to 12. Supervisor collects the results for a single decision. The static browser budget allows 120 seconds per target for planning, live observation and bounded correction. The general default allows 60 seconds per target and the Windows guest allowance is 300 seconds per target. The minimum is 600 seconds and the maximum is 3,600 seconds. Explicit department and project limits still apply.

For final static retests, group previously passed checks separately from cases needing a plan. This preserves new planning capacity while still running all assigned checks. For an unchanged approved candidate with matching evidence, independent QA can repeat a previously successful static browser script. It validates the script, runs the browser again and requests a fresh judgment. Earlier verdicts do not establish the new result. Missing or incompatible scripts go through planning.

For dynamic browser verdicts with protected behavioral plans, compare the repeated failed assertions and ask an independent reviewer whether they contradict an approved behavior. An incorrect expectation does not establish a product defect. Preserve it as a gap for replanning. After the first pass through all groups, allow one more pass for unpinned static browser gaps involving inconclusive execution, selection errors or incomplete independent evidence. Include the previous diagnostic as untrusted context. Confirmed failures, successful checks and ownership or cleanup errors are excluded from this second pass. All ordinary approval, measurement, evidence and deadline checks remain in force.

Static planning for a later retest can see the previous independent reviewer's unresolved diagnostic for the same project, contract, target and candidate digest. This is untrusted context for selecting observations. It is excluded from the verdict and cannot replace any evidence. Newer in-assignment diagnostics take precedence.
