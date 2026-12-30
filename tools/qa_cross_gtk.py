#!/usr/bin/python3
"""Synthetic native Linux exercises. Only public variant and session identity are embedded."""
import json
from pathlib import Path
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk, Gdk

kind = "VARIANT"
file = Path("/tmp/LEASE.json")
win = Gtk.Window(title=kind.title())
win.fullscreen()
win.connect("destroy",Gtk.main_quit)
Gtk.Settings.get_default().set_property("gtk-cursor-blink",False)
css = Gtk.CssProvider()
css.load_from_data(b"* {font: 20px Sans;} button,entry {padding: 8px; min-height: 32px;} label {padding: 3px;}")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),css,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
box.set_halign(Gtk.Align.CENTER)
box.set_valign(Gtk.Align.CENTER)
box.set_size_request(480,-1)
win.add(box)


def emit(*args):
    print("LAB "+json.dumps(args),flush=True)


def save(*values):
    file.write_text(json.dumps(values))
    emit("save",*values)


def label(text):
    widget = Gtk.Label(label=text)
    box.add(widget)
    return widget


def page(title):
    for w in box.get_children():
        w.destroy()
    label(title)


def field(name, value=""):
    label(name)
    widget = Gtk.Entry()
    widget.set_text(value)
    box.add(widget)
    return widget


def button(name,fn):
    widget = Gtk.Button(label=name)
    widget.connect("clicked",lambda _:fn())
    box.add(widget)


def home(message=""):
    page("Account")
    button("Preferences",edit)
    label(message)
    win.show_all()


def edit():
    page("Preferences")
    name,theme,enabled = json.loads(file.read_text()) if file.exists() else ["Cedar","Light",False]
    display = field("Display name",name)
    toggle = Gtk.CheckButton(label="Notifications")
    toggle.set_active(enabled)
    box.add(toggle)
    dark = Gtk.CheckButton(label="Dark theme")
    dark.set_active(theme=="Dark")
    box.add(dark)
    def commit():
        save(display.get_text(),"Dark" if dark.get_active() else "Light",toggle.get_active())
        home("Saved")
    button("Save",commit)
    button("Cancel",home)
    win.show_all()
    emit("open",name,theme,enabled)


def editor():
    page("Notes")
    name = field("Document name")
    content = field("Contents")
    status = label("New document")
    def commit():
        save(name.get_text(),content.get_text())
        status.set_text("Saved")
    def load(blank=False):
        if not blank and not file.exists():
            status.set_text("No document")
            return
        title,body = ("","") if blank else json.loads(file.read_text())
        name.set_text(title)
        content.set_text(body)
        status.set_text("New document" if blank else "Opened")
        emit("new" if blank else "open",name.get_text(),content.get_text())
    button("Save",commit)
    button("New",lambda:load(True))
    button("Open",load)


def calculator():
    import re
    page("Calculator")
    display = label("0")
    expr = ""
    def press(ch,mode):
        nonlocal expr
        if ch=="C":
            expr=""
        elif ch=="=":
            m = re.fullmatch(r"(\d+)([+-])(\d+)",expr)
            expr = str(int(m[1])+(1 if m[2]=="+" else -1)*int(m[3])) if m else "Error"
        else:
            expr+=ch
        display.set_text(expr or "0")
        emit("calc",mode,ch,display.get_text())
    def keyboard(_,event):
        if event.string and event.string in "0123456789+-=":
            press(event.string,"keyboard")
            return True
        return False
    grid = Gtk.Grid(column_homogeneous=True,column_spacing=8,row_spacing=8)
    box.add(grid)
    for i,ch in enumerate("789-456+123C0="):
        key = Gtk.Button(label=ch)
        key.connect("clicked",lambda w:press(w.get_label(),"mouse"))
        grid.attach(key,i%4,i//4,1,1)
    win.connect("key-press-event",keyboard)


emit("start",kind,"LEASE")
{"preferences":home,"calculator":calculator,"editor":editor}[kind]()
win.show_all()
Gtk.main()
