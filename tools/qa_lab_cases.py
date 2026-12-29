"""Host-only exercise definitions and independent event checks."""
import re


def tasks(s):
    return [
        f"Use the mouse to calculate {12+s}+5, clear the display, then use the keyboard to calculate {20+s}-7. Verify and report both displayed results.",
        f"Verify submission with empty fields shows validation, then register User{s+1} from City{s+1}. Navigate from name to city with Tab and verify focus and successful registration.",
        "Select and copy the entire original text using the guest clipboard, paste it at the end to duplicate it, then undo the paste. Verify and report the original, doubled and restored text.",
        f"Turn on notifications, choose Dark and select {['Medium','Large'][s%2]} in the size dropdown. Save, reopen preferences and verify all three settings.",
        f"Enter Memo{s+1} and use Save As to save Note{s+1}.txt. Start a new blank document, then use Open to reopen the saved file. Verify the filename and contents.",
        "Drag from inside the green circle to inside the blue circle. Verify that a black line connects them.",
        f"Scroll down the records, sort descending, then search for Item {130+s} and select it. Verify the sort and the selected record.",
        f"Review Ticket {40+s} in a separate window, approve it, handle the confirmation and verify its new status in the main window.",
        f"Fetch report {72+s}. Verify the loading state and disabled control, wait until ready, then publish and verify the published report.",
        f"Try quantity {80+s}, verify the error dialog, dismiss it, correct to {20+s}, and verify acceptance."
    ]


def ordered(events, *needed):
    it = iter(events)
    return all(any(row == target for row in it) for target in needed)


def calc(events, commands, s, seen):
    data = [e[1:] for e in events if e[0]=="calc"]
    for i,(mode,ch,value) in enumerate(data):
        if mode!="button" or ch!="=" or value!=str(17+s):
            continue
        if i<4 or (i>4 and data[i-5][1:]!=["C","0"]):
            continue
        if "".join(x[1] for x in data[max(i-4,0):i] if x[0]=="button")!=f"{12+s}+5":
            continue
        for j,item in enumerate(data[i+1:],i+1):
            if item[1:]!=["C","0"]:
                continue
            keys = data[j+1:]
            if (keys and all(x[0]=="key" for x in keys) and "".join(x[1] for x in keys)==f"{20+s}-7="
                    and keys[-1][-1]==str(13+s)):
                return commands.count("click")>=5 and commands.count("key")>=5 and seen(17+s,13+s)
    return False


def registration_state(events,s):
    data = {}
    result = None
    for row in events:
        if row[0]=="edit":
            data[row[1]]=row[2]
        elif row[0]=="submit":
            result=row[1:]
    return (data=={"Name":f"User{s+1}","City":f"City{s+1}"} and
            result==[data["Name"],data["City"],"Registered"])


def check(case, s, events, history):
    if not events or events[0]!=["start_app",case,s]:
        return False
    sent = [r["command"] for r in history if r.get("response")=="sent"]
    verbs = [c.split()[0] for c in sent]
    facts = " ".join(r["observation"] for r in history).lower()
    def seen(*items):
        return all(re.search(r"(?<!\w)"+re.escape(str(x).lower())+r"(?!\w)",facts) for x in items)
    def has(*rows):
        return ordered(events,*rows)
    if not sent or not history[-1]["observation"].strip():
        return False
    if case==1:
        return calc(events,verbs,s,seen)
    if case==2:
        return ("key 0 0 tab" in sent and has(["submit","","","Missing required fields"],["focus","Name"],
            ["tab","Name"],["focus","City"],["submit",f"User{s+1}",f"City{s+1}","Registered"])
            and registration_state(events,s) and seen("Registered",f"User{s+1}",f"City{s+1}") and ("missing" in facts or "required" in facts))
    if case==3:
        a = ["Amber","Silver","Oak","Maple","Cedar"][s]
        restored = [e for e in events if e[0]=="Undo" and e[-1]==a]
        return (any(has(["Copy",a,a],["Paste","",a*2],undo) for undo in restored)
                and events[-1][-1]==a and seen(a,a*2)
                and re.search(r"\bundo\b|\bctrl\s*\+\s*z\b|\bcontrol\s*\+\s*z\b",facts) is not None)
    if case==4:
        size = ["Medium","Large"][s%2]
        values = [True,"Dark",size]
        return (all(x in events for x in [["checkbox",True],["radio","Dark"],["dropdown",size]])
                and has(["saved",*values],["open",*values]) and seen("Dark",size,"notifications") and events[-1]==["open",*values])
    if case==5:
        name,text = f"Note{s+1}.txt",f"Memo{s+1}"
        return seen(name,text) and any(has(["save",name,text,e[-1]],["new",""],["load",name,text,e[-1]])
                                        for e in events if e[0]=="save")
    if case==6:
        return ("drag" in verbs and ["motion"] in events and events[-1][0]=="stroke" and events[-2]==["release",*events[-1][-2:]] and seen("green","blue","black")
                and any((x-90)**2+(y-90-s*10)**2<=900 and (u-420)**2+(v-250+s*10)**2<=900
                        for name,x,y,u,v in (e for e in events[-1:] if e[0]=="stroke")))
    if case==7:
        item=f"Item {130+s}"
        return ("scroll" in verbs and seen(item) and ("descend" in facts or "▼" in facts) and
                any(has(w,["sort","Item 159"],q,["selected",item]) for w in events if w[0]=="wheel" and w[1]>0
                    for q in events if q[0]=="search" and q[1] and item in q[2]))
    if case==8:
        ticket=f"Ticket {40+s}"
        return has(["child"],["modal",ticket],["confirmed",True],["parent",ticket+" approved"]) and seen(ticket,"approved")
    if case==9:
        return (has(["loading","disabled"],["ready","normal"],["published",f"Published report {72+s}"])
                and seen("loading","published",72+s) and re.search("disabled|gr[ae]y|inactive",facts))
    if case==10:
        return has(["invalid",str(80+s)],["dismissed"],["accepted",str(20+s)]) and seen("accepted",20+s) and ("invalid" in facts or "error" in facts)
    return False


def corroborate(case, seed, events, history, timeline):
    """Match observations to telemetry already present at the same turn."""
    from supervisor.governance import digest
    if (not history or len(timeline)!=len(history)+1 or timeline[-1]["count"]!=len(events)
            or any(e[0]=="exception" for e in events)):
        return False
    previous = 0
    for i,row in enumerate(timeline):
        count=row["count"]
        if (row["frame"]!=i or not previous<=count<=len(events)
                or row["digest"]!=digest(events[:count])):
            return False
        previous=count
    if not check(case,seed,events,history):
        return False
    def observed(predicate, *expressions, final=False):
        pairs=list(zip(history,timeline))
        if final:
            pairs=pairs[-1:]
        for turn,sample in pairs:
            sequence=events[:sample["count"]]
            if predicate(sequence) and all(re.search(pattern,turn["observation"],re.I) for pattern in expressions):
                return True
        return False
    def last(name):
        return lambda seq: seq and seq[-1][0]==name
    def active(name):
        return lambda seq:any(e[0]==name for e in seq)
    if case==1:
        return (observed(lambda seq:seq[-1][1:]==["button","=",str(17+seed)],rf"\b{17+seed}\b")
                and observed(lambda seq:seq[-1][2:]==["C","0"],r"\b0\b")
                and observed(lambda seq:seq[-1][1:]==["key","=",str(13+seed)],rf"\b{13+seed}\b",final=True))
    if case==2:
        return (observed(lambda seq:["submit","","","Missing required fields"] in seq,"missing|required")
                and observed(active("tab"),"city","focus|caret|cursor|insertion|tab")
                and observed(lambda seq:registration_state(seq,seed),"registered",final=True))
    if case==3:
        word=["Amber","Silver","Oak","Maple","Cedar"][seed]
        return (observed(lambda seq:seq[-1][-1]==word*2,word*2)
                and observed(active("Undo"),rf"\b{word}\b",final=True))
    if case==4:
        size=["Medium","Large"][seed%2]
        return observed(last("open"),"notifications","dark",size,final=True)
    if case==5:
        return observed(last("load"),rf"Note{seed+1}\.txt",rf"\bMemo{seed+1}\b",final=True)
    if case==6:
        return observed(last("stroke"),"black","line|stroke",final=True)
    if case==7:
        return (observed(active("sort"),"descend|descending|▼")
                and observed(last("selected"),f"Item {130+seed}","select|highlight",final=True))
    if case==8:
        return (observed(active("modal"),"yes|confirm|dialog")
                and observed(active("parent"),f"Ticket {40+seed}","approved",final=True))
    if case==9:
        return (observed(last("loading"),"loading","disabled|gr[ae]y|inactive")
                and observed(last("ready"),"ready|publish")
                and observed(last("published"),"published",str(72+seed),final=True))
    if case==10:
        return (observed(last("invalid"),"invalid|error")
                and observed(last("accepted"),"accepted",rf"\b{20+seed}\b",final=True))
    return False
