"""Fixed, read-only FlaUI comparison for disposable Windows source QA.

Never execute a model-written Robot program. Inspect only the pinned launcher
and its directly owned candidate process. Output is advisory discovery.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "wheelhouse"))


def inspect(pid, app_pid):
    import robot
    import FlaUILibrary  # loads pinned FlaUI assemblies
    from FlaUI.UIA2 import UIA2Automation
    from FlaUI.UIA3 import UIA3Automation
    result = {"robot": robot.__version__, "flaui": FlaUILibrary.FlaUILibrary.ROBOT_LIBRARY_VERSION, "trees": {}}
    for backend in (UIA2Automation, UIA3Automation):
        automation = backend()
        try:
            rows = []
            for window in automation.GetDesktop().FindAllChildren():
                if int(window.Properties.ProcessId.ValueOrDefault) not in (pid, app_pid):
                    continue
                for element in [window, *window.FindAllDescendants()][:100]:
                    properties = element.Properties
                    rows.append({
                        "pid": int(properties.ProcessId.ValueOrDefault),
                        "name": str(properties.Name.ValueOrDefault or "")[:80],
                        "id": str(properties.AutomationId.ValueOrDefault or "")[:80],
                        "class": str(properties.ClassName.ValueOrDefault or "")[:60],
                        "role": str(properties.ControlType.ValueOrDefault),
                    })
            result["trees"][backend.__name__] = rows[:100]
        finally:
            automation.Dispose()
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(inspect(int(sys.argv[1]), int(sys.argv[2])), separators=(",", ":")), flush=True)
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__, "detail": str(exc)[:300]}), flush=True)
