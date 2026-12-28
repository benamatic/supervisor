# Infrastructure and final testing in 0.4.2

## Connect the first resource

Open **Infrastructure** and choose **Create managed installation**. The service creates a dedicated directory under the control anchor. To reuse a verified installation, choose **Select installation** and enter its absolute directory. The Monitor tab shows the selected directory. A pinned selection cannot be silently switched.

1. Choose Windows or Linux in the inventory and open **Configure**. Check host memory, free space and acceleration. Use the detected QEMU folder or specify a portable installation containing both system and image executables. Windows hosts with WinGet offer an explicit install action. The [QEMU download page](https://www.qemu.org/download/) lists alternatives.
2. Supply a trusted clean QCOW2 disk with the QEMU guest agent, or licensed Windows installation media and the correct edition index. Linux preparation needs a graphical guest and the Linux tools ZIP containing appimagetool unless already enrolled. The wizard does not manufacture Windows licenses, download a complete Debian desktop or enable host virtualization.
3. Review permissions and licenses. **Set up and verify** hashes inputs and submits the existing native installer to a background worker. Keep the media and toolchain available. Setup logs live under the selected installation's `console-logs`. Correct the reported prerequisite on failure.
4. Desktop verification rechecks the registered toolchain and evidence, exercises the known fixture in disposable guests, verifies a negative control and checks the restricted guest role. **Check readiness** repeats the checks. This can boot VMs. Merely opening the page does not. Green expires after an hour or a changed registration. A resource can be ready while its slots are occupied.
5. Use **Start VM** to create a disposable manual guest. Shut down and retain the overlay to restart it later, or explicitly discard it. Force stop requires the instance ID.

Local Chromium setup can use an installed browser. Docker web and device providers retain their existing prerequisites, including appropriate engine, toolchain and node enrollment. Their inventory entries do not promise automatic project deployment. Use reviewed recipes for those targets.

## Browser console

Select a running machine or use the Console tab. The dashboard polls the owned QEMU framebuffer and guest counters through the authenticated local service. It supports full screen, screenshots, a separate tab, keyboard shortcuts, mouse movement, clicks, drag and scroll. Image polling favors simplicity over video frame rate. The browser never receives a raw QMP connection.

Manual consoles start in observe mode. Toggle control to send input. An active QA desktop can be watched. **Take over** requires confirmation and acknowledgement at a visual action boundary. Only the requesting console can send input while the worker is paused. Release it or close the console when done. Control expires after at most 90 seconds or the remaining test deadline. Interruption discards that test and requests a clean replay. Other guest jobs remain observation-only.

## Watching Independent QA

Open **Independent QA** to see whether a run is active. Select a run to see its progress, checks and timestamped activity. **View live run** returns to the active assignment. The page checks for updates every four seconds while visible. Run numbers refer to Supervisor cycles, so gaps between QA runs are normal.

The progress bar counts processed criterion and target pairs. A completed bar can include failures and untested checks. A check awaiting a verdict has activity but no admitted result yet. Interrupted runs and missing or changed reports cannot show a pass. Older runs may have only an assignment time and a report summary. **Current candidate evidence** always refers to the current build, even when viewing an earlier run.

In **Settings** turn **QA recovery agent** on to allow separate help when QA gets stuck. The switch saves immediately and applies to new calls. It defaults to off unless the project explicitly enables Recovery. Under **Native role settings**, override **QA recovery** to choose a separate model and save the role settings. Leaving the override unchecked uses the default model. Choosing a model alone does not turn on the agent.

## Final QA and recovery

New reviews disclose `final_with_disclosed_gaps`. Exact approval binds the policy. Contracts without the policy retain the earlier sprint acceptance requirements. Engineering checkpoints still validate the staged tree, authorized scope and delivery artifacts. They do not issue QA receipts. The final evaluator assigns the outstanding approved criteria against the integrated candidate.

QA prefers direct checks when possible. An explicit runtime policy takes precedence. For a service-managed intake without one, the selected installation can supply static Chromium and a single delivered Linux AppImage or Windows MSI per target. Automatic MSI handling assumes the installed executable is the package stem plus .exe at the installation root. Other deployments require a compatible recipe. Visibility of a resource does not authorize arbitrary setup by QA.

For an unbound desktop interaction test, QA proposes a bounded program of visible clicks, typing and expected text. A Windows host with OCR runs the program on QEMU. A failed automation attempt can trigger an adaptive walk using the visible screen text, followed by a clean replay. When enabled, Recovery can edit the interaction program for one live retry. All expectation strings must survive in order. Recovery has no general permission to edit the running service, the product, the independent verdict or evidence. Attempts, diagnostics and proposed repairs are retained under the cycle evidence directory. A missing independent trace still cannot be proven by a screenshot.

Supervisor owns the product repair loop. Recovery only assists QA. Engineering, promotion, final evaluation and exhausted redesign blockers cannot dispatch the Recovery agent.

Measured product failures return to their original sprint. The existing repair limits, bounded split into smaller tasks, mini-rearchitecture and ineffective-redesign stop remain in force. An unavailable observer is not an Engineering failure. Product defects take precedence in mixed batches.

## Delivery and retry

A fully verified candidate can reach `completed`. A locally runnable candidate with only admitted QA availability gaps can reach `delivered`. The delivery report lists each gap and its reason. The missing criteria remain blocked, independent acceptance is withheld and `release-check` returns false. A changed candidate, missing report, failed protected evidence, unresolved ownership, owner stop or outstanding external delivery obligation cannot be excused by an availability gap.

After fixing the testing environment, choose **Retry missing tests** or use `qa-request`. The controller rechecks the same candidate and retains earlier evidence history. A confirmed product defect returns to the owning sprint. Resume normal execution to let Engineering repair it.
