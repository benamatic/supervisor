"""Read-only GitHub issue routing for operator-approved local task contracts."""
import hashlib
import json
import os
import re
import urllib.request
import urllib.error
import time
import threading
from concurrent.futures import ThreadPoolExecutor
import time

from adapter import snapshot

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("GitHub API redirects are disabled")

def normalize(issue):
    labels = sorted(x["name"].lower() for x in issue.get("labels", []))
    if "pull_request" in issue:
        raise ValueError("Expected an issue")
    contract = {k: issue.get(k) for k in ("number", "title", "body", "state", "updated_at")}
    contract["labels"] = labels
    revision = hashlib.sha256(json.dumps(contract, sort_keys=True).encode()).hexdigest()
    return {"number": issue["number"], "title": issue["title"], "state": issue["state"],
            "labels": labels, "revision": revision,
            "dispatchable": issue["state"] == "open" and "agency:ready" in labels and "agency:blocked" not in labels}

def fetch(config, task_id):
    spec = config["github_issues"]
    repo = spec["repository"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or any(x in (".", "..") for x in repo.split("/")):
        raise ValueError("Invalid scoped GitHub repository")
    mapping = spec["tasks"][task_id]
    number = mapping["number"]
    if type(number) is not int or number < 1:
        raise ValueError("Invalid issue number")
    token = os.environ.get("SUPERVISOR_GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "supervisor-readonly"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/issues/{number}",
        headers=headers)
    opener = urllib.request.build_opener(NoRedirect)
    for attempt in range(3):
        try:
            with opener.open(req, timeout=15) as response:
                issue = normalize(json.load(response))
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code not in (502, 503, 504) or attempt == 2:
                raise
        except urllib.error.URLError:
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)
    if issue["number"] != number:
        raise ValueError("Issue identity mismatch")
    return issue

def mapping_for(config, task_id, state=None):
    mappings = config["github_issues"]["tasks"]
    seen = set()
    while task_id not in mappings and state and task_id not in seen:
        seen.add(task_id)
        repair = state.get("routed_tasks", {}).get(task_id, {})
        task_id = (repair.get("lineage") or {}).get("parent_task") or (repair.get("origin") or {}).get("parent_task")
    return task_id if task_id in mappings else None


_observations = {}
_observation_lock = threading.Lock()


def observe(config, mapped):
    spec = config["github_issues"]
    key = (spec["repository"], spec["tasks"][mapped]["number"])
    now = time.monotonic()
    with _observation_lock:
        cached = _observations.get(key)
        if cached and cached[0] > now:
            return cached[1]
    try:
        issue = fetch(config, mapped)
        delay = 15
    except (OSError, ValueError, urllib.error.URLError):
        issue = None
        delay = min(60, (cached[2] * 2 if cached and cached[1] is None else 5))
    with _observation_lock:
        _observations[key] = (time.monotonic() + delay, issue, delay)
    return issue


def dispatch_ids(config, state, task_ids):
    """Fetch each relevant issue once; an unavailable issue blocks only its tasks."""
    mappings = {}
    for tid in task_ids:
        mapped = mapping_for(config, tid, state)
        if mapped is not None:
            mappings[tid] = mapped
    numbers = {}
    for mapped in mappings.values():
        numbers.setdefault(config["github_issues"]["tasks"][mapped]["number"], mapped)
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="issues") as pool:
        observations = dict(zip(numbers, pool.map(lambda mapped: observe(config, mapped), numbers.values())))
    return [tid for tid, mapped in mappings.items()
            if (issue := observations[config["github_issues"]["tasks"][mapped]["number"]])
            and issue["dispatchable"] and issue["revision"] == config["github_issues"]["tasks"][mapped]["revision"]]


def eligible(config, task_id, state=None):
    mappings = config["github_issues"]["tasks"]
    seen = set()
    while task_id not in mappings and state and task_id not in seen:
        seen.add(task_id)
        repair = state.get("routed_tasks", {}).get(task_id, {})
        task_id = (repair.get("lineage") or {}).get("parent_task") or (repair.get("origin") or {}).get("parent_task")
        if not task_id:
            return False
    mapping = mappings.get(task_id)
    if not mapping:
        return False
    try:
        issue = fetch(config, task_id)
    except (OSError, ValueError, urllib.error.URLError):
        return False
    return bool(issue and issue["dispatchable"] and issue["revision"] == mapping["revision"])


def transient(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (502, 503, 504)
    return isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError))


class AssignmentMonitor:
    """Cancel owned work when a mapped issue changes or cannot be verified."""
    def __init__(self, config, state, interval=5):
        self.config, self.state, self.interval = config, state, interval
        self.cancelled = threading.Event()
        self.closed = threading.Event()
        self.reason = None
        self.lock = threading.Lock()
        self.invalid = set()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *unused):
        self.closed.set()
        self.thread.join(timeout=.2)

    def reset(self):
        self.reason = None
        self.cancelled.clear()

    def generations(self):
        active = self.state.get("active") or {}
        result = {(tid, (claim.get("active") or {}).get("cycle_id"))
                  for tid, claim in self.state.get("engineering_claims", {}).items()
                  if claim.get("state") in ("assigned", "prepared")}
        if active.get("task_id"):
            result.add((active["task_id"], active.get("cycle_id")))
        return {item for item in result if item[1]}

    def cancelled_for(self, tid, cycle):
        with self.lock:
            return (tid, cycle) in self.invalid

    def run(self):
        self.lock = threading.Lock()
        self.invalid = set()
        pending = {}
        due = {}
        pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="issue-monitor")
        try:
            while not self.closed.wait(min(self.interval, .25)):
                current = self.generations()
                with self.lock:
                    self.invalid.intersection_update(current)
                active = self.state.get("active") or {}
                serial = (active.get("task_id"), active.get("cycle_id"))
                if serial not in self.invalid:
                    self.reset()
                for item, future in list(pending.items()):
                    if not future.done():
                        continue
                    del pending[item]
                    try:
                        valid = future.result()
                    except Exception:
                        valid = False
                    if not valid and item in self.generations():
                        with self.lock:
                            self.invalid.add(item)
                        if item == serial:
                            self.reason = "Issue changed or could not be verified: " + item[0]
                            self.cancelled.set()
                now = time.monotonic()
                for item in current:
                    if item not in pending and item not in self.invalid and now >= due.get(item, 0):
                        pending[item] = pool.submit(eligible, self.config, item[0], self.state)
                        due[item] = now + self.interval
                due = {k: v for k, v in due.items() if k in current}
        finally:
            pool.shutdown(wait=False, cancel_futures=True)


def make_packet(config, state):
    from adapter import make_packet as local_packet
    packet = local_packet(config, state)
    ids = {t["id"] for t in packet["ready_tasks"]} | set(state.get("routed_tasks", {}))
    packet["dispatch_ids"] = [tid for tid in ids if eligible(config, tid, state)]
    return packet

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Read an issue and print its revision for operator review")
    p.add_argument("repository")
    p.add_argument("number", type=int)
    args = p.parse_args()
    print(json.dumps(fetch({"github_issues": {"repository": args.repository,
        "tasks": {"inspect": {"number": args.number}}}}, "inspect"), indent=2))
