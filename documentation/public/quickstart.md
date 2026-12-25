# Quickstart

Install Git, Python 3.12 or later and an authenticated supported native coding CLI on a Windows host. Open a terminal in your product folder.

```powershell
git clone https://github.com/benamatic/supervisor.git supervisor
python -B supervisor/tools/supervisor.py serve
```

Leave the service running and open the **Operator dashboard** link printed in the terminal. The link is single use and expires after ten minutes. Keep it private. To open another operator session from the same product folder, run

```powershell
python -B supervisor/tools/supervisor.py operator-link
```

Open the product folder in your coding assistant and ask it to use Supervisor to finish the remaining roadmap and independently verify the result. The service starts without authorizing work. Configure a pinned runtime and the required desktop VM before execution.

Use Settings for default and role-specific engine, provider, model and reasoning selections. Configure named connections using native profile names and authenticate with the native CLI using its documented login mechanism. Check the saved role before execution. Review the plan in Onboarding before approval. The Infrastructure view requires a configured native installation.

Connection checks can use the selected provider account. Keep credentials in
the native login or operator-owned environment reference. A catalog entry
alone does not establish authenticated role readiness.

The same listener serves Onboarding, Supervisor, Engineering Teams, Independent QA, Infrastructure and KPIs. Keep the terminal open while using the dashboard or CLI. Stop the foreground service with Ctrl+C.

Continue with [adoption](adopt.md).
