# Adopt or start a project

Supervisor v0.4.10 uses one conversational intake for a new product, an existing local directory or a GitHub repository. The session should supply the complete milestone, acceptance criteria, known progress, constraints and relevant project evidence. Use the real product path. Intake can investigate an existing source read-only and fingerprint accessible nonsecret context files.

The control anchor identifies the Supervisor service and durable control records. Keep its managed control data, source inventory, runtime and credentials separate. Approval authorizes work only within the reviewed project scope.

## Submit an existing project

Start the local service as described in [Quickstart](quickstart.md). In another terminal, send the objective and supplied context.

```powershell
python -B tools/supervisor.py submit --workspace $Control --location "G:/Projects/product" --name "My project" --objective "Complete the roadmap and verify the delivered functionality" --spec roadmap.md --acceptance-matrix acceptance.json
```

Supply real paths and omit optional flags when there is no corresponding file. Additional nonsecret session context uses `--handoff PATH`. Focused supporting files or accessible HTTPS references use repeated `--reference`, and local uploads use repeated `--attachment`. Use `--editable-path` to state narrower relative editable scope when appropriate.

A canonical URL such as `https://github.com/OWNER/REPOSITORY` is accepted in `--location`, with optional `--repository-ref` to select a specific revision. Supervisor creates separate managed repository storage and records the resolved commit. Repository intake grants no authority to push or publish.

## Start a new project

Omit the location to use managed workspace allocation, or give the intended new product directory.

```powershell
python -B tools/supervisor.py submit --workspace $Control --location "G:/Projects/new-product" --name "My project" --objective "Build the specified product" --spec specification.md
```

A new product may have an explicit empty or nonexistent source directory. Supervisor admits the source under the approved project identity. With no location, it reserves a managed source location.

For a reviewed native Windows or Linux requirement, provide the matching operator-owned configuration with `--runtime-profile PROFILE` when selected. See [desktop VMs](desktop.md). The approved criteria determine when a guest is needed.

## Review and approve

Inspect the returned job and `status`. Review the full JSON contract and its human-readable HTML report in Onboarding. Verify the objective, source, outcome IDs, criterion targets, dependencies, context and authority. Resolve consequential ambiguity with the owner and carry forward every applicable requirement.

```powershell
python -B tools/supervisor.py job --workspace $Control --id JOB_ID
python -B tools/supervisor.py clarify --workspace $Control --intake-id INTAKE_ID --reviewed-sha256 REVIEW_HASH --answer "Also support the described export case"
```

Use the current review hash for a correction. A revised review receives a new hash. If intake awaits its first answer and has no reviewed revision, use the intake ID and answer. Once the resulting exact contract is acceptable, authorize it explicitly.

```powershell
python -B tools/supervisor.py approve --workspace $Control --intake-id INTAKE_ID --sha256 CURRENT_HASH
```

The dashboard provides an optional application target at intake and an operator-owned runtime-profile path on the approval panel. The CLI also accepts `--runtime-profile PROFILE` at approval. Supply the exact selected profile and ensure its resources are operator-owned. A missing native capability prevents dispatch when a reviewed criterion requires it.

The approval admits the v2 project profile and starts its original sprint workflow. Existing compatible v2 work resumes through its own profile and anchor. For legacy projects retain their original pinned v0.3.x release or use reviewed migration, as described in [operations](operations.md).

Continue with [operate and recover](operations.md).
