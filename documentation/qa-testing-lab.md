# QA Testing Lab

The development checkout can run an independent QA task against one of ten small Windows exercises. Each task gets a private candidate, a fresh QEMU overlay, a synthetic verification-required assignment and the machine's configured QA role. There is no project onboarding, Engineering dispatch, product approval or promotion. This is a controlled fixture lab. Its event channel is unsuitable as an acceptance oracle for untrusted products.

## Start a session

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

Supervisor checks the lease and QMP guest identity, challenges the fixed serial adapter and restricts inputs to the candidate process. Each visual turn receives a current frame, the user objective, discovered input grammar and public history. The model cannot call the scorer. The host checks the fixture's event stream separately from the model's observed results. The fixture's process-specific shared memory stays in the disposable guest. Only public task data and the application enter the staged source. Neither an input acknowledgement nor a changed screenshot establishes success. These lab records cannot satisfy a project's approval gates.
