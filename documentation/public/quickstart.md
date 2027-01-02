# Quickstart

## Install or run the local service

Install Git, Python and an authenticated Codex CLI on the Windows coordinator. Use a reviewed Supervisor v0.4.10 source checkout or extract the verified v0.4.10 release archive. Product execution may require an operator-owned pinned runtime and resources. The dashboard itself needs no Docker or VM.

From the Supervisor checkout, choose an existing folder as a stable control anchor.

```powershell
$Control = 'G:/Projects/reading-list-control'
New-Item -ItemType Directory -Path $Control -Force
python -B tools/supervisor.py serve --workspace $Control
```

Leave the service running and open the **Operator dashboard** link printed in the terminal. It is private, single use and expires in ten minutes. Request another link from a second terminal when needed.

```powershell
python -B tools/supervisor.py operator-link --workspace $Control
```

The dashboard lets you describe an objective, enter an optional product location and application target, provide supporting context, review the generated contract and correct it conversationally. Confirm the authorized reviewed runtime-profile path on the approval panel when needed. Exact approval of the current review starts authorized work. Keep project source, control records, runtimes and credentials in their intended separate locations.

## Start a reviewed project

In **Onboarding**, enter a project name and describe what you want to build. Choose **+** to add a source, target, references or files. Press **Enter** in the description or select **↑** to submit for review. Use **Shift+Enter** for a new line. Onboarding shows progress in place of the form until the queue is clear.

Choose an existing project in **Workspace**. A name is a display label, so two projects can share a name without sharing data. To find an older workspace, choose **Open control folder** and select its original control anchor. Switching never submits or approves an intake.

Separate multiple reference paths or URLs with commas or new lines. Wrap any reference containing a comma in double quotes. On the command line, repeat `--reference` for each item.

Use Onboarding in the dashboard or submit from a second terminal.

```powershell
python -B tools/supervisor.py submit --workspace $Control --name "Reading list" --objective "Build a persistent reading list"
python -B tools/supervisor.py status --workspace $Control --json
```

Submission returns a job ID. Use `job --workspace $Control --id JOB_ID` to inspect its result. Review the exact contract and current hash in the dashboard. [Adopt a project](adopt.md) covers source locations, optional runtime profiles and approval.

An ordinary local CLI workload does not need a guest. Explicit native desktop acceptance requires a compatible registered resource, approved build and typed independent observation. The current focus is Windows and Linux application workloads. See [capability status](capabilities.md) and [desktop VM prerequisites](desktop.md).

The service can be started without authorizing work. Select Codex in Settings and configure any role overrides needed by the project. The engine must already be authenticated. Model calls may consume account usage.

## Install a versioned local copy

After extracting the reviewed release archive, run the installer from that extraction.

```powershell
$Prefix = 'G:/Supervisor'
python -B tools/install_supervisor.py --prefix $Prefix
python -B "$Prefix/supervisor.py" serve --workspace $Control
```

The installer verifies the release manifest, installs a content-addressed version and updates the installation pointer after verification. A new prefix is appropriate for isolated manual testing. Previous versions remain available at their installed paths. Keep the compatible pinned version for existing v0.3.x profiles or use their reviewed migration.

Use the installed launcher in place of `tools/supervisor.py` for subsequent [commands](commands.md). Always supply the same control anchor to find the corresponding project service and records.

The default control data is stored under the user's local application-data directory. Allow enough disk space there as well as at the product and runtime roots.

Continue with [adoption](adopt.md).
