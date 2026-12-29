# Infrastructure and final testing

## Windows testing

**Windows Sandbox** is the default for newly discovered Windows desktop tests. Select **Setup** to enable it and verify input and screen reading on a disposable desktop. Leave the window open and restored. The host needs Windows 11 24H2 or newer on a supported edition, virtualization, the Microsoft Sandbox client with `wsb`, .NET Framework, and English OCR. Approve Windows elevation if prompted. If the CLI is missing after activation, open Windows Sandbox once to finish Microsoft’s client installation and select **Setup** again.

Supervisor requests [feature activation](https://learn.microsoft.com/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-install) with [automatic restart suppressed](https://learn.microsoft.com/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-install#installation). If Windows returns restart-required status, setup shows **Requires restart**. Save your work, restart when convenient and run **Setup** again. An already usable client goes directly to verification. No restart is scheduled.

Set up **Windows** under **QEMU desktops** independently. **Make default** changes the shared installation preference. When the default Sandbox has no verified registration, discovery can use registered QEMU. Explicit project policies stay pinned. Failed tests never silently change backends. **Advanced → Installation & paths** contains storage and image discovery. **Events** shows task history.

Sandbox uses read-only deployment of a pinned Python desktop application or a single MSI supporting silent installation into the requested directory with a matching executable name. It uses guest input and host-side capture and OCR for visible assertions. It disables networking, microphone, printer and clipboard sharing. Keep QEMU for configured guest tools, background tests, custom images, network-dependent workflows and recovery. The [tool lab](qa-toolset-status.md#windows-sandbox-lab) is separate from project verification.

## Windows QEMU verification

For an enrolled Supervisor fixture, **Check** validates the registered template, backing files, tools and fixture. It then starts two disposable VMs. The first authenticates the guest, verifies a restricted build, checks interactive access as the restricted user, and launches the fixture for the positive desktop test. The second repeats the desktop interaction against a deliberately wrong expectation. Only an observed assertion failure satisfies the negative control. A timeout or a missing observation fails verification.

The build receipt, interactive job, positive result and negative result are checked separately before registration. Evidence from a shared lease is verified only after cleanup. The optimization is limited to the fixed Windows QEMU setup fixture. Custom applications, project QA and other providers retain their own isolation rules. First setup also boots for enrollment and authenticated fixture retrieval.

Newly enrolled companions handle TLS handshakes on worker threads with a 12-second deadline. The client allows Windows networking to start and bounds each health request by the remaining boot budget. Certificate trust, client pinning and the overall 180-second guest readiness limit remain in place. Existing templates receive guest-side changes when their companion is refreshed.

## Building a Windows base

**Setup** first searches for a matching local QCOW2. The selected ISO digest, edition index, pinned tools and recipe must match. Compatible bases built by earlier Packer versions remain usable. Supervisor checks the selected disk digest before enrollment. A changed or missing disk is an error. The cache does not extend the evaluation period.

For a new base, Supervisor uses the official Windows installation ISO, pinned VirtIO drivers, PyCdlib and QEMU with WHPX. Missing resources may require a download. Windows PE runs inside QEMU, applies the selected Windows image with DISM and creates boot files on a new 64 GiB virtual disk. The two build boots use no network adapter. The installer ISO is read-only and the temporary answer disc is removed before first boot. No physical drive or host profile is captured.

On first boot the guest installs QEMU Guest Agent, disables automatic sign-in and the temporary setup account, then sets and verifies UTC. Supervisor checks the standalone QCOW2 and records its SHA-256 before publishing the cache receipt. Enrollment and desktop verification still have to pass before the dashboard shows **Ready**. Setup time includes those stages. Packer and its WinRM communicator are no longer required.

## Prepared Windows disks

In **QEMU desktops → Windows**, choose **Manage → Configure** for an existing installation or **Setup** for a new one. Expand the advanced media options and choose **Use my Windows ISO or prepared disk**. Select a trusted, powered-off, standalone VHD or VHDX with a BIOS bootable Windows installation, compatible storage drivers and QEMU Guest Agent. Keep space for a QCOW2 copy and disposable overlays. The original file must stay unchanged during import.

Supervisor hashes the source, converts it with qemu-img, checks the result and compares its contents with the original before enrollment. Identical imports reuse the verified copy. Guest and desktop checks still run.

This BIOS profile rejects GPT media. Windows 11 needs [UEFI and virtual TPM support](https://learn.microsoft.com/en-us/windows/whats-new/windows-11-requirements). Changing the disk format cannot supply those features.

## Quick setup

Open **Infrastructure**. Each group turns green only when all its providers are ready. QEMU requires a verified image and tools. In progress, overdue, missing and failed providers keep the group red. Group setup is disabled while a member is being set up. A green **Installed ✓** replaces the QEMU button when the saved folder contains both tools, even while the desktop images are being prepared. Web testing and Devices show **Installed ✓** when both providers are ready. Devices setup otherwise stays disabled. Individual desktop buttons remain independent.

Select **Setup** beside **QEMU desktops** to verify both executables and remember the folder. Supervisor checks the standard directory and existing installations before offering WinGet. You can also go straight to **Windows** or **Linux**. Windows needs WHPX and confirmed Microsoft evaluation registration for the automatic download. Linux uses Debian with XFCE. Choose **Manage** for licensed media or an existing disk, and **Advanced** for storage and imports.

Windows and Linux can prepare their media and base images together. Installation of shared tools and final registration are serialized. The progress bar shows setup milestones or measured transfer progress. Transfer estimates use observed throughput. Other estimates use a previous completed run when available. First-time downloads, Windows image restoration, guest checks and host resources can extend setup beyond five minutes.

**Web testing** queues the outstanding providers. Individual buttons set up Local Chromium or Docker web separately. Confirm Docker installation if prompted. Setup creates shared storage on first use. Returning to the overview reads the saved selection and status. Select **Check** to refresh expired evidence.

## Windows source QA in 0.4.4

Final QA can use an approved local Python module or script without an MSI on a verified managed Windows QEMU desktop. A fixed staging helper carries manifest-checked source and a private copy of Supervisor's x64 CPython with Tk and SQLite. It requires .NET Framework on the host. The limited guest account runs the application in a disposable overlay. The golden disk stays unchanged. Explicit provider policies and delivered packages take precedence.

Use a self-contained package with a Python module entry point or a script with adjacent modules. External dependencies, arbitrary launch flags and installers are outside this route. Host screen observations can establish visible behavior only. Missing fixtures, independent traces and unobserved effects remain gaps.

Successful setup stays ready while the registration matches and its required local files are present. The dashboard does not launch hourly tests. Changed registrations, missing dependencies and failed checks need attention. Use **Manage** for an optional recheck. QA still validates the environment and collects fresh evidence during execution.

## Shared infrastructure in 0.4.4

Open Infrastructure and check the detected QEMU folder and Docker CLI. Discovery checks configured locations, PATH and common install folders without starting a guest or the Docker engine. The CLI and the dashboard use the same selected tools. Browse opens a folder or file chooser on the service computer. Paste an absolute path when running without an interactive desktop.

Choose **Use existing installation** for a managed image registry, or **Share this installation** for an older workspace setup. The active installation is shared by unpinned projects under the current OS account. Use **Create and connect** for a new installation. Its default is the managed folder under the local Supervisor infrastructure directory. An empty custom directory also works. Older explicit selections and pinned approvals retain their bindings. Switching the shared folder does not move disks or merge different registrations.

Discovery lists registered golden images in known locations, including the CLI default, previously connected folders, managed workspace stores and conventional Supervisor installations beside a control folder. Missing parent disks are listed. Restore the chain before checking readiness. An overlay alone is insufficient. For a new image, browse to trusted media under Configure and review setup permissions. For a registered desktop, select Linux or Windows and choose **Connect and verify**. Supervisor checks that desktop once. Restarting the service does not boot guests. Discovering a folder alone never starts a VM. A failed check needs an explicit retry under **Summary → Reverify existing image**. You can also use that action for a previously connected installation.

Reverification checks the registered tools, enrollment, disk chain and fixture. It runs disposable positive, negative, restricted guest and build controls before replacing the registration. The original image stays in place. If you select the same QCOW2 base or overlay in Setup without replacement tools, Supervisor recognizes the enrolled image and verifies it instead of reinstalling it. A different pending image must be resolved separately. Provider verification does not satisfy project acceptance criteria. Monitor and Events show stages, elapsed time and errors. A detected tool or file is never enough for green status.

Project-specific state, QA leases, manual guest access and evidence remain separate. A shared installation gives another workspace access to provider capabilities, without permission to approve or operate a different project.

## Connect the first resource

Open **Infrastructure** and expand the installation details. Choose an existing installation or **Create and connect** to start with an empty dedicated folder. The Monitor tab shows the selected directory. A pinned selection cannot be silently switched.

1. Choose Windows or Linux in the inventory and open **Configure**. Check host memory, free space and acceleration. Use the detected QEMU folder or specify a portable installation containing both system and image executables. Windows hosts with WinGet offer an explicit install action. The [QEMU download page](https://www.qemu.org/download/) lists alternatives.
2. For an unregistered desktop, choose a guided source or browse for local media.
    - On Windows with WHPX, [register with Microsoft](https://www.microsoft.com/en-us/evalcenter/evaluate-windows-server-2022) before using the English x64 Server 2022 evaluation. The evaluation expires in 180 days. Confirm eligibility in Supervisor. WIM setup uses Desktop Experience at index 2 and 6 GiB of guest memory. For another licensed ISO, specify the correct edition index. A prepared QCOW2 needs QEMU Guest Agent.
    - Linux downloads a pinned Debian 12 cloud disk, PyCdlib and appimagetool. A temporary VM with outbound package access installs XFCE and QEMU Guest Agent before enrollment. The local alternative requires a graphical QCOW2 with the guest agent and a tools ZIP containing appimagetool.
    - Keep the managed folder's `setup-media` cache with its overlays. A mismatched download stops setup. If a vendor changes its release, use trusted local media or updated pins. An already registered desktop offers reverification first.
3. Review permissions and licenses. The setup button hashes inputs and submits the existing native installer to a background worker. Keep the media and toolchain available. Setup logs live under the selected installation's `console-logs`. Correct the reported prerequisite on failure.
4. Desktop verification rechecks the registered toolchain and evidence, exercises the known fixture in disposable guests, verifies a negative control and checks the restricted guest role. **Reverify existing image** repeats the desktop checks. This can boot VMs. Merely opening the page does not. Green expires after an hour or a changed registration. A resource can be ready while its slots are occupied.
5. Use **Start VM** to create a disposable manual guest. Shut down and retain the overlay to restart it later, or explicitly discard it. Force stop requires the instance ID.

Local Chromium setup can use an installed browser. Docker web and device providers retain their existing prerequisites, including appropriate engine, toolchain and node enrollment. Their inventory entries do not promise automatic project deployment. Use reviewed recipes for those targets.

## Browser console

Select a running machine or use the Console tab. The dashboard polls the owned QEMU framebuffer and guest counters through the authenticated local service. It supports full screen, screenshots, a separate tab, keyboard shortcuts, mouse movement, clicks, drag and scroll. Image polling favors simplicity over video frame rate. The browser never receives a raw QMP connection.

Manual consoles start in observe mode. Toggle control to send input. An active QA desktop can be watched. **Take over** requires confirmation and acknowledgement at a visual action boundary. Only the requesting console can send input while the worker is paused. Release it or close the console when done. Control expires after at most 90 seconds or the remaining test deadline. Interruption discards that test and requests a clean replay. Other guest jobs remain observation-only.

## Watching Independent QA

Open **Independent QA** to see whether a run is active. Select a run to see its progress, checks and timestamped activity. **View live run** returns to the active assignment. The page checks for updates every four seconds while visible. Run numbers refer to Supervisor cycles, so gaps between QA runs are normal.

The progress bar counts processed criterion and target pairs. A completed bar can include failures and untested checks. A check awaiting a verdict has activity but no admitted result yet. Interrupted runs and missing or changed reports cannot show a pass. Older runs may have only an assignment time and a report summary. **Current candidate evidence** always refers to the current build, even when viewing an earlier run.

**Assisted QA** in **Independent QA** is a project preference. The original on or off choice is retained. The default is off. Enabling it allows gpt-6.3-astra to receive assigned guest screenshots and choose bounded guest actions when the planner cannot produce a usable interaction or automation encounters an obstacle. Use only approved screen content and synthetic inputs. The run shows triggers, decisions, driver status and any admitted verdict. Control and cancellation invalidate interrupted attempts. Model or image access failure leaves the case unverified.

## Final QA and recovery

New reviews disclose `final_with_disclosed_gaps`. Exact approval binds the policy. Contracts without the policy retain the earlier sprint acceptance requirements. Engineering checkpoints still validate the staged tree, authorized scope and delivery artifacts. They do not issue QA receipts. The final evaluator assigns the outstanding approved criteria against the integrated candidate.

QA prefers direct checks when possible. An explicit runtime policy takes precedence. For a service-managed intake without one, the selected installation can supply static Chromium and a single delivered Linux AppImage or Windows MSI per target. Automatic MSI handling assumes the installed executable is the package stem plus .exe at the installation root. Other deployments require a compatible recipe. Visibility of a resource does not authorize arbitrary setup by QA.

For a Windows Python source delivery, QA can inspect the first guest screen and interface definitions before choosing a script, a live walkthrough, a useful subset or a concrete missing capability. The preview alone proves nothing. The first script can use the untouched preview lease. Walkthroughs must replay on a fresh overlay. Exact visible field contents can be selected and replaced. A unique adjacent label can locate a light edit box on its right. After a clean exit, Relaunch starts the pinned entry point in the same disposable overlay.

When assistance is enabled, Astra replaces the ordinary walkthrough on an automation obstacle. Supervisor validates each structured response, rechecks ownership and frame state and operates the guest. Only actions reproducible by the independent observer can go to verdict admission. Gestures without a replay representation remain partial. Original assertions remain ordered. A missing trace, unsupported effect, altered screenshot or incomplete workflow cannot earn a pass. Two desktop failure receipts must show the same divergence. For protected behavioral plans, an independent reviewer must also confirm the measured contradiction.

Supervisor owns the product repair loop. Assisted QA cannot edit the product, tests or approval. Engineering, promotion, final evaluation and exhausted redesign blockers cannot dispatch the Recovery agent.

Measured product failures return to their original sprint. The existing repair limits, bounded split into smaller tasks, mini-rearchitecture and ineffective-redesign stop remain in force. An unavailable observer is not an Engineering failure. Product defects take precedence in mixed batches.

## Owner testing

Open **Independent QA** after a local delivery with disclosed availability gaps. Use the displayed folder, setup instructions and launch command for the current build. Perform the remaining checks on each listed target. Select **Mark OWNER CHECKED** and confirm only observed successes. Leave unsuccessful checks open. The original QA report remains unchanged.

Each owner receipt binds the approval, candidate, original QA report, criterion and target. The last eligible check can complete acceptance when all other gates pass. Changed source or altered evidence invalidates readiness. Failures, active or unreconciled work, protected checks, required native jobs and external delivery obligations cannot be signed off this way.

## Delivery and retry

A fully verified candidate can reach `completed`. A locally runnable candidate with only admitted QA availability gaps can reach `delivered`. The delivery report lists each gap and its reason. Until resolved, missing criteria remain blocked and `release-check` returns false. A changed candidate, missing report, failed protected evidence, unresolved ownership, owner stop or outstanding external delivery obligation cannot be excused by an availability gap.

After fixing the testing environment, choose **Retry missing tests** or use `qa-request`. The controller rechecks the same candidate and retains earlier evidence history. A confirmed product defect returns to the owning sprint. Resume normal execution to let Engineering repair it.
