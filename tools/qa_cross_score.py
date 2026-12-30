"""Independent scorer for controlled synthetic fixtures only."""
import re


def values(case, seed):
    if case == "preferences":
        return [["Maple","Copper","Panda","Berry","River"][seed],"Dark",True]
    if case == "editor":
        return [f"Note{seed+1}",f"Memo{seed+1}"]
    return [f"{12+seed}+5",str(17+seed),f"{20+seed}-7",str(13+seed)]


def objective(case, seed):
    v = values(case,seed)
    if case=="calculator":
        return f"Calculate {v[0]} with the mouse, clear, then calculate {v[2]} with the keyboard. Verify and report both displayed results."
    if case=="preferences":
        return f"Set the display name to {v[0]}, choose Dark and turn on notifications. Save and reopen preferences. Verify and report all three saved settings."
    return f"Save a document named {v[0]} containing {v[1]}. Start a new blank document, then reopen the saved document. Verify the blank state and report the reopened name and content."


def score(record, history, timeline):
    case, seed = record["case"], record["seed"]
    v = values(case,seed)
    if (not history or len(history)!=len(timeline) or history[-1]["command"]
            or history[-1].get("verdict")!="passed" or history[-1].get("response")):
        return False
    events = [["start",case,record["lease"]]]
    service = []
    seen = set()
    for i,(turn,snapshot) in enumerate(zip(history,timeline)):
        updated = snapshot["events"]
        if (turn["sha256"]!=snapshot["sha256"] or turn["frame"]!=snapshot["frame"]
                or updated[:len(events)]!=events or snapshot["service"][:len(service)]!=service):
            return False
        if updated!=events or snapshot["service"]!=service:
            if not i or history[i-1].get("response")!="sent":
                return False
            cmd = history[i-1]["command"].split()[0]
            if cmd=="repeat":
                cmd="click"
            for event in updated[len(events):]:
                if cmd!=("keys" if event[:2]==["calc","keyboard"] else "click"):
                    return False
        events,service = updated,snapshot["service"]
        text = turn["observation"].lower()
        def mentions(value):
            return bool(re.search(r"(?<!\w)"+re.escape(value.lower())+r"(?!\w)",text))
        if case=="calculator":
            for mode, expr, result in (("mouse",v[0],v[1]),("keyboard",v[2],v[3])):
                expected = [["calc",mode,c,expr[:j+1]] for j,c in enumerate(expr)]+[["calc",mode,"=",result]]
                if events[-len(expected):]==expected and mentions(result):
                    if mode=="mouse" or "clear" in seen:
                        seen.add(mode)
            if events[-1][0]=="calc" and events[-1][2:]==["C","0"] and "mouse" in seen:
                seen.add("clear")
        elif events[-1]==["new","",""] and re.search(r"blank|empty|cleared",text):
            seen.add("blank")
    if case=="calculator":
        return (seen=={"mouse","keyboard","clear"} and mentions(v[1]) and mentions(v[3]) and events[-1]==["calc","keyboard","=",v[3]]
                and (record["provider"]!="docker" or service==[["compute",v[0],v[1]],["compute",v[2],v[3]]]))
    if case=="preferences":
        expected = [["open","Cedar","Light",False],["save",*v],["open",*v]]
        good = mentions("notifications") and bool(re.search(r"\b(on|enabled|checked|active|selected|ticked)\b",text)) and not re.search(r"\b(unchecked|disabled|off|unticked)\b",text)
        backend = [["get",None],["post",v],["get",v]]
    else:
        expected = [["save",*v],["new","",""],["open",*v]]
        good = "blank" in seen
        backend = [["post",v],["get",v]]
    return bool(events[1:]==expected and good and all(mentions(x) for x in v[:2])
                and (record["provider"]!="docker" or service==backend))
