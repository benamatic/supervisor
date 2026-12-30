# QA Testing Lab

The development checkout can run an independent QA task against one of ten small Windows exercises. Each task gets a private candidate, a fresh Windows guest, a synthetic verification-required assignment and the machine's configured QA role. There is no project onboarding, Engineering dispatch, product approval or promotion. This is a controlled fixture lab. Its event channel is unsuitable as an acceptance oracle for untrusted products.

## Hidden Windows Sandbox

From the checkout, use the installed Microsoft Sandbox client and the configured QA role. Close no existing sessions. The Lab checks for a free Sandbox and stores its own verification under the temporary lab directory.

~~~powershell
python -B tools/qa_testing_lab.py serve --provider sandbox
python -B tools/qa_testing_lab.py trial --provider sandbox --case 6
python -B tools/qa_testing_lab.py campaign --provider sandbox
~~~

Use one mode at a time. The local viewer and QA receive the guest work area, excluding the bottom taskbar clock. Project previews use the full frame. A separate observer signs frames before the host reads them. It shares the guest with the app and cannot prove isolation from hostile code. Synthetic events and QA observations are checked against the same ten lab exercises as QEMU. The agent does not see the scoring rules. Retain all attempts, verify viewer hashes and closure, and restart the five rounds after relevant changes.

## Start a QEMU session

From the active checkout in PowerShell, use an already enrolled Windows QEMU image and the signed-in Codex CLI. Run private verification once and repeat after provider changes. Verification exercises disposable guests and saves its own registration under the current user's temporary directory.

~~~powershell
python -B tools/qa_lab.py verify
python -B tools/qa_testing_lab.py serve
~~~

Open the private loopback link printed in that terminal. Keep it private and use the original link if you refresh. Pick an exercise, enter the objective and the outcomes to check, then select **Run QA**. Use only synthetic data. The guest is hidden on the host. The page displays the actual Windows framebuffer, the lease identifier and QA's observations and actions. It has no guest input controls. **Stop** requests cancellation and normal cleanup. The page disconnects when the lease ends. Close the server with Ctrl+C after cleanup.

Windows UI Automation supplies read-only roles, names, bounds, enabled state and keyboard focus from the owned foreground process when the platform exposes them. The adapter excludes offscreen and password controls. Tk may return unnamed panes. The model also receives the actual guest image and must check visible effects. No UIAccess elevation or additional installation is required.

Custom requests are unscored. QA can operate only the supplied app, its own windows and its dialogs. Use the matching exercise for arithmetic, registration, editing, preferences, documents, drawing, record search, ticket review, delayed publishing or validation recovery. The app starts fresh each time. Native text replacement accepts 1 to 80 ASCII letters, digits and spaces. Keyboard shortcuts use only the guest clipboard. A lost launcher challenge or uncertain delivery ends the attempt. A stale frame rejected before dispatch permits a new observation.

## Reproduce a run

~~~powershell
python -B tools/qa_testing_lab.py trial --case 1 --seed 0
python -B tools/qa_testing_lab.py development
python -B tools/qa_testing_lab.py campaign
~~~

A trial runs one exercise. Development runs all ten once. A campaign runs all ten in each of five rounds. These commands invoke the configured model, consume account usage and need time and disk space. Only an unchanged campaign with 50 distinct leases and 50 independently supported passes can qualify. Use the printed directory to locate evidence. Create a file named STOP there to request cancellation. Each attempt retains its own record, frame history, role invocations, candidate identity and guest events. Results accumulate in results.json. Viewer samples and retired-lease responses go to viewer.jsonl. Retain failed directories. Changing tools, fixtures, scoring or agent configuration requires a fresh campaign.

## Evidence boundary

On QEMU, Supervisor checks the lease and QMP guest identity and challenges the fixed serial adapter. On Sandbox it checks the private session identity and rejects expired, malformed, out-of-order or unauthenticated frames. After input it waits for a new capture. Both adapters restrict lab input to the candidate process. Each visual turn receives a current frame, the user objective, discovered input grammar and public history. The model cannot call the scorer. The host checks the fixture's event stream separately from the model's observed results. The fixture's process-specific shared memory stays in the disposable guest. Only public task data and the application enter the staged source. Neither an input acknowledgement nor a changed screenshot establishes success. These lab records cannot satisfy a project's approval gates.

## Cross-provider trials

The checkout also has a [three-task lab](../tools/qa_cross_lab.py) for four additional environments. The configured independent QA role receives one screenshot, the objective, the limited input grammar and prior turns. Only QA chooses clicks, text entry, arithmetic keys, waits and its final verdict. The controller verifies the current view before sending input and asks QA to reassess if the final view changed. Visible browser controls are advisory. The separate [host scorer](../tools/qa_cross_score.py) reads the controlled apps' event histories after QA finishes. No project is opened or promoted.

| Provider argument | Actual environment | Evidence specific to the lab |
| --- | --- | --- |
| chromium | Registered local Chromium runtime, fresh profile and offline page | Browser screenshot, on-screen controls, storage readback and UI events |
| docker | Pinned local Supervisor browser image with an isolated HTTP service, no external network | Browser evidence plus server calculations or file write and read requests with values |
| linux | Fresh QEMU overlay of the enrolled Linux template, authenticated node and GTK app | QMP display and inputs plus fixture events read through the node log |
| sandbox | Windows Sandbox with the CLI and .NET compiler, native WinForms app | Guest foreground capture, bounded guest inputs and fixture events in a dedicated results folder |

Run from the development checkout on the configured Windows host. Use a ready runtime and signed-in QA engine. Docker Desktop must be running for the Docker case. The Sandbox client runs on a private desktop and requires a free Sandbox. The trials consume engine usage. Start with just the relevant provider and task.

~~~powershell
python -B tools/qa_cross_lab.py chromium editor
python -B tools/qa_cross_lab.py linux preferences
python -B tools/qa_cross_lab.py docker calculator
python -B tools/qa_cross_lab.py sandbox editor
~~~

The same click coordinates require an explicit `repeat X Y` after successful dispatch. A stale or rejected request does not count as a sent click. Use `python -B tools/qa_cross_lab.py chromium --repeat-trial` for a standalone calculator trial requiring an intentional repeated digit. Each provider supports this trial. The Sandbox adapter retries only the observation if the guest loses foreground ownership during capture or the screenshot worker reports an error. It records the exit code and blocks if a fresh view cannot be established within the retry budget.

Omit the task to exercise all three once. For an explicitly requested five-round campaign, add `--rounds 5`. A new directory under the temporary supervisor-qa-lab folder holds the records. Put a STOP file in the printed directory to interrupt the campaign. A failure or changed build ends the run. Keep failed or interrupted runs separate from the frozen result.

Run the following to check a completed campaign offline. The optional --partial flag only checks finished records. The second command runs host-only positive and negative controls.

~~~powershell
python -B tools/qa_cross_replay.py CAMPAIGN_DIRECTORY
python -B tools/test_qa_cross.py
~~~

A complete campaign requires all 15 case and seed pairs, distinct released sessions, one fingerprint per provider, corroborated QA passes and the original files. The [replay check](../tools/qa_cross_replay.py) verifies frame hashes, actual QA invocations and responses, candidate and assignment identities, and the scored timeline. These checks assume a trusted lab host. The apps deliberately supply telemetry and use simple synthetic data. Preferences and documents are reopened within the same session. This does not test process restart, power loss or filesystem durability. The editor uses a named document and a single saved slot. The original Windows QEMU exercise additionally used file dialogs. The two browser trials share a frontend. Docker adds a service boundary inside the same container.
