"""Shared guest tool inventory and host-side assertion comparison."""
from supervisor import governance as g

TOOL_NAMES = frozenset("""
activate cancel capture_audio cleanup click clipboard double drag error_detection fill hover
identify image_match key_combo launch move multiline navigate ocr open_dialog
playback position private_clipboard read_text reopen resize right save save_dialog screenshot
scroll select_option shortcut stt submit timeout tts waits
""".split())


def qualified(report, count):
    results=report["results"]
    if count not in (1,5) or set(results)!=TOOL_NAMES:
        raise ValueError("Unexpected qualification inventory")
    return all(clean_rows(rows, count) for rows in results.values())


def clean_rows(rows, count):
    def matches(a,b):
        if type(a) in (int,float) and type(b) in (int,float):
            return a==b
        if isinstance(a,list) and isinstance(b,list):
            return len(a)==len(b) and all(matches(x,y) for x,y in zip(a,b))
        return g.canonical(a)==g.canonical(b)
    def clean(row, attempt):
        if (row["attempt"]!=attempt or row["result"]!="pass" or "error" in row
                or row["retries"]!=0 or not 0<=row["seconds"]<850 or not row["checks"]):
            return False
        return all(matches(a,b) for a,b in row["checks"])
    return len(rows)==count and all(clean(row,i) for i,row in enumerate(rows,1))
