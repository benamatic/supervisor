"""Coordinate input checks shared by all cross-provider lab sessions."""
import re

TOOLS = ["click X Y", "type X Y TEXT (click and replace one text field, letters, digits and spaces)",
         "keys TEXT (send literal arithmetic keys at current focus, digits + - =)", "wait SECONDS (1-10)"]
REPEAT = "repeat X Y (only to deliberately click the last sent click position again)"
CONFIRM = "No input sent. That click was already sent. Inspect the new view. If intentional, use repeat X Y."


def action(command, width, height):
    hit = re.fullmatch(r"(click|type) (\d{1,4}) (\d{1,4})(?: ([a-zA-Z0-9 ]{1,60}))?", command)
    if hit:
        op, x, y, value = hit.groups()
        if int(x) < width and int(y) < height and (op == "type") == bool(value):
            return [op, int(x), int(y)] + ([value] if value else [])
    if re.fullmatch(r"keys [0-9+=-]{1,32}|wait (?:[1-9]|10)", command):
        return command.split()
    return None


def prepare(command, width, height, history):
    """A stale or rejected request never becomes a delivered click."""
    def parse(raw):
        return action(re.sub(r"^repeat ", "click ", raw), width, height)

    requested = parse(command)
    if not requested:
        return None, "rejected before input, check syntax"
    if requested[0]=="click":
        previous = next((row["command"] for row in reversed(history) if row.get("response")=="sent"), "")
        same = parse(previous)==requested
        if command.startswith("repeat ") and not same:
            return None, "No input sent. Repeat requires the same coordinates as the last sent click."
        if same and not command.startswith("repeat "):
            return None, CONFIRM
    return requested, None
