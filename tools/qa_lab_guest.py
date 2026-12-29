"""Windows desktop exercise fixture. Only this file and public data enter the VM."""
import json
import mmap
import os
from pathlib import Path
import struct
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

case, seed = PUBLIC_VARIANT
root = tk.Tk()
root.title("Workshop")
root.geometry(f"680x540+{30+seed*21}+{24+seed*9}")
root.option_add("*Font", "Arial 16")
root.option_add("*insertOffTime", 0)
ttk.Style().configure("Treeview", font=("Arial", 14), rowheight=33)
ttk.Style().configure("Treeview.Heading", font=("Arial", 14))
journal = mmap.mmap(-1, 16384, tagname="SupervisorLab"+str(os.getpid()))
events = []


def log(name, *values):
    events.append([name, *values])
    raw = json.dumps(events).encode()
    journal[4:4+len(raw)] = raw
    journal[:4] = struct.pack("<I", len(raw))


def label(text, parent=root):
    w = tk.Label(parent, text=text)
    w.pack(pady=8)
    return w


def button(text, command, parent=root):
    tk.Button(parent, text=text, command=command, padx=12).pack(pady=6)


def calculator():
    label("Calculator")
    display = label("0")
    display.configure(font="Consolas 26", bg="white", width=21)
    grid = tk.Frame(root)
    grid.pack(pady=10)
    expr = ""
    def push(ch, mode):
        nonlocal expr
        if ch == "C":
            expr = ""
        elif ch == "=":
            import re
            m = re.fullmatch(r"(-?\d+)([+*-])(\d+)", expr)
            if m:
                a, op, b = m.groups()
                a, b = int(a), int(b)
                expr = str({"+":a+b, "-":a-b, "*":a*b}[op])
        else:
            expr += ch
        display.configure(text=expr or "0")
        log("calc", mode, ch, display["text"])
    for i, ch in enumerate("789+456-123*C0="):
        tk.Button(grid, text=ch, width=5, height=2, takefocus=False,
                  command=lambda c=ch: push(c, "button")).grid(row=i//4, column=i%4, padx=4, pady=4)
    def pressed(e):
        c = {"Return":"=", "Escape":"C"}.get(e.keysym, e.char)
        if c and c in "0123456789+-*=":
            push(c, "key")
    root.bind("<KeyPress>", pressed)


def registration():
    label("Registration")
    fields = []
    for name in ["Name", "City"]:
        label(name)
        value = tk.StringVar()
        value.trace_add("write",lambda *args,n=name,v=value:log("edit",n,v.get()))
        w = tk.Entry(root,textvariable=value)
        w.variable = value
        w.pack()
        w.bind("<FocusIn>", lambda e,n=name: log("focus", n))
        w.bind("<Tab>", lambda e,n=name: log("tab", n))
        fields.append(w)
    status = label("")
    def submit():
        data = [w.get() for w in fields]
        result = "Registered" if all(data) else "Missing required fields"
        status.config(text=result)
        log("submit", *data, result)
    button("Register", submit)


def editor():
    label("Text editor")
    text = tk.Text(root, width=36, height=5, undo=True, autoseparators=True)
    text.pack()
    text.insert("1.0", ["Amber","Silver","Oak","Maple","Cedar"][seed])
    text.edit_reset()
    def select_all(event):
        # Tk's final sentinel newline is not part of the editable document.
        text.tag_add("sel","1.0","end-1c")
        text.mark_set("insert","end-1c")
        return "break"
    text.bind("<Control-a>",select_all)
    text.bind("<<SelectAll>>",select_all)
    status = label("")
    def report(action, selected):
        value = text.get("1.0", "end-1c")
        status.config(text=action + "   •   " + str(len(value))+" characters")
        log(action, selected, value)
    def before(e, action):
        selection = text.get("sel.first","sel.last") if text.tag_ranges("sel") else ""
        text.after_idle(report, action, selection)
    for action in ("Copy","Paste","Undo"):
        text.bind("<<"+action+">>", lambda e,a=action: before(e,a))
    text.bind("<KeyRelease>", lambda e: log("text",text.get("1.0","end-1c")))


def settings():
    file = Path.home()/"Documents"/"preferences.json"
    def clear():
        for child in root.winfo_children():
            child.destroy()
    def home():
        clear()
        label("Workspace")
        button("Preferences", edit)
    def edit():
        clear()
        data = json.loads(file.read_text()) if file.exists() else [False,"Light","Small"]
        log("open", *data)
        alert, theme, size = [cls(value=v) for cls,v in zip((tk.BooleanVar,tk.StringVar,tk.StringVar),data)]
        label("Preferences")
        tk.Checkbutton(root,text="Notifications",variable=alert,command=lambda:log("checkbox",alert.get())).pack()
        for name in ["Light","Dark"]:
            tk.Radiobutton(root,text=name,value=name,variable=theme,command=lambda:log("radio",theme.get())).pack()
        label("Size")
        box = ttk.Combobox(root,state="readonly",textvariable=size,values=["Small","Medium","Large"])
        box.pack()
        box.bind("<<ComboboxSelected>>",lambda e:log("dropdown",size.get()))
        def save():
            file.write_text(json.dumps([alert.get(),theme.get(),size.get()]))
            log("saved", *json.loads(file.read_text()))
            home()
        button("Save", save)
    home()


def files():
    label("Documents")
    field = tk.Entry(root,width=30)
    field.pack()
    status = label("New document")
    base = Path.home()/"Documents"
    options = dict(parent=root, initialdir=str(base), defaultextension=".txt",filetypes=[("Text","*.txt")])
    def save():
        path = filedialog.asksaveasfilename(**options)
        if path:
            p = Path(path)
            p.write_text(field.get())
            log("save",p.name,p.read_text(),str(p))
            status.config(text="Saved "+p.name)
    def new():
        field.delete(0,"end")
        status.config(text="New document")
        log("new", field.get())
    def load():
        path = filedialog.askopenfilename(**options)
        if path:
            p = Path(path)
            field.delete(0,"end")
            field.insert(0,p.read_text())
            status.config(text="Opened "+p.name)
            log("load",p.name,field.get(),str(p))
    for name, fn in [("Save As",save),("New",new),("Open",load)]:
        button(name,fn)


def drawing():
    label("Drawing board")
    c = tk.Canvas(root,width=520,height=340,bg="white")
    c.pack()
    for x,y,color in [(90,90+seed*10,"green"),(420,250-seed*10,"blue")]:
        c.create_oval(x-30,y-30,x+30,y+30,fill=color)
    line = None
    def start(e):
        nonlocal line
        line = c.create_line(e.x,e.y,e.x,e.y,width=6,fill="black")
        log("start",e.x,e.y)
    def move(e):
        if line:
            c.coords(line,*c.coords(line)[:2],e.x,e.y)
            log("motion")
    def end(e):
        if line:
            # A coalesced mouse move may leave the last motion short of release.
            move(e)
            log("release",e.x,e.y)
            log("stroke", *c.coords(line))
    c.bind("<ButtonPress-1>",start)
    c.bind("<B1-Motion>",move)
    c.bind("<ButtonRelease-1>",end)


def table():
    label("Records")
    field = tk.Entry(root)
    field.pack()
    rows = [f"Item {100+i}" for i in range(60)]
    grid = ttk.Treeview(root,columns=("record",),show="headings",height=7)
    status = label("")
    def render(data):
        grid.delete(*grid.get_children())
        for item in data:
            grid.insert("","end",values=(item,))
    def sort():
        rows.reverse()
        render(rows)
        log("sort",rows[0])
        grid.heading("record",text="Record ▼" if rows[0]=="Item 159" else "Record ▲")
    def search():
        data = [r for r in rows if field.get().lower() in r.lower()]
        render(data)
        log("search",field.get(),data)
    button("Search",search)
    grid.heading("record",text="Record ▲",command=sort)
    grid.pack()
    render(rows)
    def select(e):
        if grid.selection():
            item = grid.item(grid.selection()[0],"values")[0]
            status.config(text="Selected "+item)
            log("selected",item)
    grid.bind("<<TreeviewSelect>>",select)
    grid.bind("<MouseWheel>",lambda e:root.after_idle(lambda:log("wheel",*grid.yview())))


def windows():
    item = "Ticket "+str(40+seed)
    status = label(item+" pending")
    def review():
        child = tk.Toplevel(root)
        child.title("Review")
        child.geometry("380x230+250+200")
        child.bind("<FocusIn>",lambda e:log("child"))
        label(item, child)
        def approve():
            log("modal",item)
            ok = messagebox.askyesno("Confirm","Approve "+item+"?",parent=child)
            log("confirmed",ok)
            if ok:
                child.destroy()
                status.config(text=item+" approved")
                log("parent",status["text"])
        button("Approve",approve,child)
        child.focus_force()
    button("Review",review)


def dynamic():
    label("Report "+str(72+seed))
    status = label("Loading")
    def publish():
        status.config(text="Published report "+str(72+seed))
        log("published",status["text"])
    control = tk.Button(root,text="Please wait",state="disabled",command=publish)
    control.pack()
    def ready():
        control.config(state="normal",text="Publish")
        status.config(text="Ready")
        log("ready",control["state"])
    def fetch():
        control.config(state="disabled",text="Please wait")
        status.config(text="Loading")
        log("loading",control["state"])
        root.after(18000,ready)
    button("Fetch",fetch)
    status.config(text="No report loaded")


def recovery():
    label("Quantity (1 to 50)")
    w = tk.Entry(root)
    w.pack()
    status = label("")
    def apply():
        if not w.get().isdigit() or not 1<=int(w.get())<=50:
            log("invalid",w.get())
            messagebox.showerror("Invalid quantity","Choose 1 to 50",parent=root)
            log("dismissed")
        else:
            status.config(text="Accepted "+w.get())
            log("accepted",w.get())
    button("Apply",apply)


[calculator,registration,editor,settings,files,drawing,table,windows,dynamic,recovery][case-1]()
root.after(400,root.focus_force)
def record_exception(kind, error, trace):
    log("exception",kind.__name__,str(error)[:300])
root.report_callback_exception = record_exception
log("start_app",case,seed)
root.mainloop()
