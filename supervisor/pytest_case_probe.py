"""Pytest plugin recording phase outcomes for trusted structured case verification."""
import json
import os
from pathlib import Path

_reports = {}


def pytest_runtest_logreport(report):
    _reports.setdefault(report.nodeid, []).append({
        "phase": report.when, "outcome": report.outcome, "xfail": hasattr(report, "wasxfail"),
    })


def pytest_sessionfinish(session, exitstatus):
    path = Path(os.environ["SUPERVISOR_PYTEST_CASES"])
    path.write_text(json.dumps(_reports, sort_keys=True), encoding="utf-8")
