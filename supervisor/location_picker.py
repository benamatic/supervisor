"""Run Tk outside the threaded loopback service."""
import json
import sys


def select(kind):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "folder":
            return filedialog.askdirectory(parent=root, title="Choose a folder for Supervisor")
        patterns = {"media":"*.iso *.qcow2 *.vhd *.vhdx", "tools":"*.zip", "browser":"*.exe"}
        return filedialog.askopenfilename(parent=root, title="Choose a file for Supervisor",
                                          filetypes=[("Supported files",patterns[kind]),("All files","*")])
    finally:
        root.destroy()


if __name__ == "__main__":
    print(json.dumps(select(sys.argv[1])))
