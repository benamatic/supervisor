"""Conservative observations of verbose Python unittest runs."""
import re

ROW = re.compile(r"^(test\w+) \(([\w.]+)\)(?:\n[^\n]*)? \.\.\. (ok|FAIL|ERROR)$", re.MULTILINE)
HEADER = re.compile(r"^(FAIL|ERROR): (test\w+) \(([\w.]+)\)$", re.MULTILINE)
SUMMARY = re.compile(r"^Ran (\d+) tests? in [\d.]+s$", re.MULTILINE)


def validate_command(text, exit_code):
    """Validate ordinary verbose unittest completion without admitting exceptions."""
    counts = SUMMARY.findall(text)
    if len(counts) != 1 or int(counts[0]) < 1 or "_FailedTest" in text:
        raise ValueError("Incomplete or empty unittest collection")
    if re.search(r'^  File ".+", line \d+, in (?:setUp|tearDown|setUpClass|tearDownClass|setUpModule|tearDownModule)\s*$', text, re.MULTILINE):
        raise ValueError("Unittest setup or teardown error")
    outcome = re.findall(r"^(OK|FAILED)(?: \([^\n]*\))?$", text, re.MULTILINE)
    if len(outcome) != 1 or (outcome[0] == "OK") != (exit_code == 0):
        raise ValueError("Unrecognized unittest result")
    return int(counts[0])


def command_summary(text):
    """Report unittest's own totals, including skips and expected failures."""
    counts = SUMMARY.findall(text)
    outcome = re.findall(r"^(?:OK|FAILED) \(([^\n]*)\)$", text, re.MULTILINE)
    details = dict((key, int(value)) for key, value in re.findall(
        r"(\w+)=(\d+)", outcome[0])) if outcome else {}
    return {"tests_run": int(counts[0]) if len(counts) == 1 else None, **details}


def supported(argv):
    return (len(argv) >= 5 and "-m" in argv and
            argv[argv.index("-m") + 1:argv.index("-m") + 2] == ["unittest"]
            and "-v" in argv)


def _summarize_failures(failed, rows, exit_code, text):
    if failed:
        failures = sum(status == "FAIL" for _, _, status in rows)
        errors = sum(status == "ERROR" for _, _, status in rows)
        parts = ([f"failures={failures}"] if failures else []) + ([f"errors={errors}"] if errors else [])
        if exit_code != 1 or not re.search(
            r"^FAILED \(" + re.escape(", ".join(parts)) + r"\)$", text, re.MULTILINE
        ):
            raise ValueError("Unrecognized unittest failure")
    elif exit_code != 0 or not re.search(r"^OK$", text, re.MULTILINE):
        raise ValueError("Unrecognized unittest result")


def parse(text, exit_code):
    total = validate_command(text, exit_code)
    rows = ROW.findall(text)
    if len(rows) != total:
        raise ValueError("Incomplete or empty unittest collection")
    identities = [name if name.endswith("." + method) else name + "." + method
                  for method, name, _ in rows]
    if len(set(identities)) != len(identities):
        raise ValueError("Duplicate or uncollected unittest identity")
    failed = {identity for identity, (_, _, status) in zip(identities, rows) if status != "ok"}
    expected = {(status, method, name) for method, name, status in rows if status != "ok"}
    headers = HEADER.findall(text)
    if set(headers) != expected or len(headers) != len(expected) or re.search(
            r"^(?:SKIP|UNEXPECTED SUCCESS|FAIL|ERROR):", HEADER.sub("", text), re.MULTILINE):
        raise ValueError("Unittest collection or execution error")
    # unittest also reports setUp/tearDown exceptions against a test. Require
    # the test method itself in the traceback before admitting an error.
    for match in HEADER.finditer(text):
        if match[1] == "ERROR":
            # The first separator normally follows the header and traceback
            # follows it on older Python versions.
            section = text[match.end():]
            section = re.split(r"^={10,}|^Ran \d+ tests? in ", section, maxsplit=1, flags=re.MULTILINE)[0]
            infrastructure = re.search(r"^(?:[\w.]*\.)?(?:ImportError|ModuleNotFoundError|OSError|FileNotFoundError|PermissionError|TimeoutError|ConnectionError|MemoryError):", section, re.MULTILINE)
            setup = re.search(r'^  File ".+", line \d+, in (?:setUp|tearDown|setUpClass|tearDownClass|setUpModule|tearDownModule)\s*$', section, re.MULTILINE)
            if infrastructure or setup or not re.search(r'^  File ".+", line \d+, in ' + re.escape(match[2]) + r'\s*$', section, re.MULTILINE):
                raise ValueError("Unittest setup or infrastructure error")
    _summarize_failures(failed, rows, exit_code, text)
    return {"tests": sorted(identities), "failed": sorted(failed),
            "failure_types": {identity: status for identity, (_, _, status) in zip(identities, rows) if status != "ok"}}


def permits(previous, observed, *, complete=False):
    """Previously passing tests cannot disappear or regress."""
    old_tests, old_failed = set(previous["tests"]), set(previous["failed"])
    tests, failed = set(observed["tests"]), set(observed["failed"])
    old_types = previous.get("failure_types", {})
    new_types = observed.get("failure_types", {})
    return (old_tests <= tests and failed <= old_failed and not (complete and failed)
            and all(not old_types or old_types.get(test) == new_types.get(test) for test in failed))
