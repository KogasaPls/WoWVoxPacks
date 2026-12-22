#!/usr/bin/env python3
"""Report Northern Sky Raid Tools alert strings that no tracked callout records."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from collections.abc import Iterable
from fnmatch import fnmatchcase
from pathlib import Path

# NSAPI:TTS resolves a string through LibSharedMedia, then Media/Sounds/<string>.ogg, and
# speaks it with C_VoiceChat.SpeakText when neither yields a sound handle. A string absent
# from both is the one alert in a pull that comes out in the Blizzard voice.
ALERT_TABLE = re.compile(r"\blocal\s+data\s*=\s*\{")
INTERNAL_ID_FIELD = re.compile(r"internalID\s*=(?!=)")
NOT_AN_ALERT = re.compile(r"(?:\blocal\s+data\s*=|CreateReminder\()\s*$")
DISPLAY_PLACEHOLDER = re.compile(r"%[a-z]")
LONG_STRING_OPEN = re.compile(r"\[(=*)\[")
ALERT_CALL = re.compile(r"AddEncounterAlert\(\s*$")
ALERT_ARGUMENT = re.compile(r"(?<![\w.:])(?<!function )[\w.:]*AddEncounterAlert\(\s*([^{\s)][^)]*)\)")
TEXT_FIELD = re.compile(r"\btext\s*=\s*\"([^\"]*)\"")
TTS_FIELD = re.compile(
    r"\bTTS\s*=\s*(?:\"([^\"]*)\"|(true|false|nil)|[\w.:]*EncounterAlertLoc\(\s*\"([^\"]*)\"\s*\))")
TTS_FIELD_CONTINUES = re.compile(r"^\s*\.\.")
SPECIAL_DISPLAY = re.compile(r"\bisSpecialDisplay\s*=\s*true\b")
NO_EDIT = re.compile(r"\bNoEdit\s*=\s*true\b")
VERSION_TABLE = re.compile(r"(?<![\w.])Version\s*=\s*\{")
TOP_LEVEL_TEXT = re.compile(r"(?<![\w.])text\s*=\s*\"([^\"]*)\"(\s*\.\.)?")
TEXT_REASSIGNMENT = re.compile(r"\bdata\.text\s*=\s*\"([^\"]+)\"")
LATE_TTS_ASSIGNMENT = re.compile(r"^\s*(?:local\s+)?([\w.]*\bTTS)\s*=\s*(.+)$")
LOCAL_BINDING = re.compile(r"^\s*local\s+(\w+)\s*=")
INTERNAL_ID = re.compile(r"\binternalID\s*=\s*\"([^\"]+)\"")
SETTING_COPY = re.compile(r"^\s*(\w+)\.TTS\s*,?\s*$")
BINDING = re.compile(r"^\s*(?:local\s+)?([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*=(.*)$")
ALERT_REFERENCE = re.compile(r"\bdiffData\.(\w+)")
CONCATENATED_TTS_FIELD = re.compile(r"\bTTS\s*=\s*\"([^\"]*)\"\s*\.\.")
LITERAL_CALL = re.compile(r"NSAPI:TTS\(\s*\"([^\"]+)\"\s*[,)]")
CONCATENATED_CALL = re.compile(r"NSAPI:TTS\(\s*\"([^\"]+)\"\s*\.\.")
STRING_LITERAL = re.compile(r"\"([^\"]*)\"")
CONCATENATION = re.compile(r"\.\.")
IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
COMPARISON = re.compile(r"~=|==|<|>")
REMINDER_SOUND_CALL = re.compile(r"(?<![\w.:])(?<!function )[\w.:]*PlayReminderSound\s*(?=[({])")
LOCALISER_CALL = re.compile(r"(?:self|NSI):(EncounterAlertLoc|Loc)\((.*)\)")
ENUS_ENTRY = re.compile(r'^L\["([^"\\]*)"\]\s*=\s*(?:"([^"\\]*)"|(true))', re.MULTILINE)

# What NSI:Loc says on enUS, read from the checkout by collect_spoken. None until then, which
# leaves every Loc call unreadable rather than guessed at.
ENUS_LOC: dict[str, str] | None = None
TABLE_TTS = re.compile(r"(?<![\w.])TTS\s*=\s*([^,}]+)")

# EncounterAlertLoc returns its key verbatim on enUS, so the key is what is spoken.
LOCALISED = re.compile(r"EncounterAlertLoc\(\s*\"([^\"]*)\"\s*\)")

BUFF_TABLE = re.compile(r"\blocal\s+buffs\s*=\s*\{")
BUFF_TABLE_ENTRY = re.compile(r"\[\s*\d+\s*\]\s*=\s*(\{[^}]*\}|\d+)")


class UpstreamShapeError(RuntimeError):
    """The source no longer looks like what the parser was written against."""


class Composed:
    """A spoken string built at runtime from a literal and something only the game knows."""

    def __init__(self, location: str, fragments: list[str]) -> None:
        self.location = location
        self.fragments = fragments

    def __str__(self) -> str:
        return f"{self.location}  " + " .. ".join(
            f'"{fragment}"' for fragment in self.fragments) + " .. <runtime>"


def strip_lua_comments(text: str) -> str:
    """Drop comments, so the NSAPI:TTS("Bait Frontal") in a comment is not a callout.

    A `--` inside a quoted or long string is text, not a comment. A `--[[` block comment goes
    up to its closing bracket, keeping its line breaks so line numbers still match.
    """
    kept: list[str] = []
    quote: str | None = None
    closing: str | None = None
    index = 0
    while index < len(text):
        character = text[index]
        if closing:
            if text.startswith(closing, index):
                kept.append(closing)
                index += len(closing)
                closing = None
            else:
                kept.append(character)
                index += 1
        elif quote:
            if character == "\\":
                kept.append(text[index:index + 2])
                index += 2
                continue
            if character in (quote, "\n"):
                quote = None
            kept.append(character)
            index += 1
        elif text.startswith("--", index):
            block = LONG_STRING_OPEN.match(text, index + 2)
            if block:
                close = text.find("]" + block.group(1) + "]", block.end())
                end = len(text) if close < 0 else close + len(block.group(1)) + 2
            else:
                end = text.find("\n", index)
                end = len(text) if end < 0 else end
            kept.append("\n" * text.count("\n", index, end))
            index = end
        elif long_string := LONG_STRING_OPEN.match(text, index):
            closing = "]" + long_string.group(1) + "]"
            kept.append(long_string.group(0))
            index = long_string.end()
        else:
            if character in "\"'":
                quote = character
            kept.append(character)
            index += 1

    return "".join(kept)


def composed_sites(text: str, pattern: re.Pattern[str], location: str) -> list[Composed]:
    return [
        Composed(f"{location}:{number}", [match.group(1)])
        for number, line in enumerate(text.splitlines(), start=1)
        if (match := pattern.search(line))
    ]


def packager_ignores(source: Path) -> list[str]:
    """The .pkgmeta ignore list: what the checkout holds but the published addon does not."""
    pkgmeta = source / ".pkgmeta"
    if not pkgmeta.is_file():
        return []
    ignored: list[str] = []
    listing = False
    for raw_line in pkgmeta.read_text(encoding="utf-8").splitlines():
        line = re.sub(r"(^|\s)#.*", "", raw_line).rstrip()
        entry = re.match(r"\s*-\s+(.+)", line)
        if entry and listing:
            ignored.append(entry.group(1).strip("\"'").rstrip("/"))
        elif line and not entry:
            listing = line == "ignore:"
    return ignored


def shipped_lua_files(source: Path) -> list[Path]:
    """NSRT's own Lua that players get, without libraries or its simulator and tests."""
    ignored = packager_ignores(source)

    def ships(path: Path) -> bool:
        name = path.relative_to(source).as_posix()
        return "Libs" not in path.parts and not any(
            fnmatchcase(name, entry) or name.startswith(f"{entry}/") for entry in ignored)

    return sorted(path for path in source.glob("**/*.lua") if ships(path))


def iter_alert_files(source: Path) -> list[Path]:
    alerts = source / "NorthernSkyRaidTools" / "EncounterAlerts"
    if not alerts.is_dir():
        matches = sorted(source.glob("**/EncounterAlerts"))
        if not matches:
            raise UpstreamShapeError(f"no EncounterAlerts directory under {source}")
        alerts = matches[0]

    return sorted(
        path
        for path in alerts.glob("**/*.lua")
        if "Locales" not in path.parts and "Example" not in path.name
    )


def literals_in(expression: str) -> list[str]:
    """The strings an expression can evaluate to.

    EncounterAlertLoc returns its key verbatim on enUS, so where an expression localises, its
    keys are the whole answer and the bare literals around them are arguments to it.
    """
    localised = LOCALISED.findall(expression)
    if localised:
        return localised

    return STRING_LITERAL.findall(expression)


def blank_strings(text: str) -> str:
    """The text with every string's contents blanked to spaces, so only code is left to match.

    Lengths and line breaks are kept, so offsets into the result are offsets into the text.
    Quoted strings end at their line, as Lua's do; `[[` opens a long string only in code.
    """
    characters = list(text)
    quote: str | None = None
    closing: str | None = None
    index = 0
    while index < len(characters):
        character = characters[index]
        if closing:
            if text.startswith(closing, index):
                index += len(closing)
                closing = None
                continue
            if character != "\n":
                characters[index] = " "
        elif quote:
            if character == "\n":
                quote = None
            elif character == "\\":
                for offset in (0, 1):
                    if index + offset < len(characters) and characters[index + offset] != "\n":
                        characters[index + offset] = " "
                index += 2
                continue
            elif character == quote:
                quote = None
            else:
                characters[index] = " "
        elif character in "\"'":
            quote = character
        elif long_string := LONG_STRING_OPEN.match(text, index):
            closing = "]" + long_string.group(1) + "]"
            index = long_string.end()
            continue
        index += 1
    return "".join(characters)


def alert_tables(text: str) -> list[tuple[str, str]]:
    """Each alert table's body, with the code after it where `data.text` may be reassigned.

    Older seasons build a `local data` table and pass it on. Season 3 passes the table literal
    to AddEncounterAlert or to a local helper that does, which leaves nothing after it to
    reassign. Any other table with an internalID field is an alert too, except the ones handed
    to CreateReminder, which are one-off reminders a player cannot edit, and so is any table
    handed straight to AddEncounterAlert.
    """
    tables = [(chunk.split("AddEncounterAlert")[0], chunk) for chunk in ALERT_TABLE.split(text)[1:]]
    code = blank_strings(text)
    open_tables: list[list] = []
    for index, character in enumerate(code):
        if character == "{":
            open_tables.append([index, bool(ALERT_CALL.search(code[max(0, index - 80):index]))])
        elif character == "}" and open_tables:
            start, identified = open_tables.pop()
            if identified and not NOT_AN_ALERT.search(code[max(0, start - 80):start]):
                tables.append((text[start + 1:index + 1], ""))
        elif (open_tables and character == "i" and INTERNAL_ID_FIELD.match(code, index)
              and not re.match(r"[\w.]", code[index - 1])):
            open_tables[-1][1] = True
    return tables


def declared_setting(match: re.Match[str]) -> tuple[str | None, str | None]:
    """A TTS field's string, localised or not, and its keyword."""
    literal = match.group(1) if match.group(1) is not None else match.group(3)
    return literal, match.group(2)


def spoken_in_alerts(text: str, path: str) -> tuple[Counter[str], list[Composed]]:
    """Count the strings each alert table in one file can speak.

    An alert speaks its `TTS` field when that is a string, nothing at all when it is false or
    nil, and its `text` otherwise. A special display is driven by encounter-specific code
    instead of the alert scheduler, so it may omit TTS entirely. A table reused for a second
    alert with `data.text` reassigned speaks the new value under the same TTS setting. A `TTS`
    field concatenated with something the game supplies is a site to enumerate, not a string.
    """
    for argument in ALERT_ARGUMENT.finditer(blank_strings(text)):
        if argument.group(1).strip() != "data":
            raise UpstreamShapeError(
                f"{path}: AddEncounterAlert({argument.group(1).strip()}) registers a table this "
                "script did not read; teach it that shape before trusting the result")

    spoken: Counter[str] = Counter()
    for table, chunk in alert_tables(text):
        match = TTS_FIELD.search(table)
        if not match:
            if SPECIAL_DISPLAY.search(table):
                continue
            raise UpstreamShapeError(
                "an alert declares no TTS field, so whether it speaks is the user's setting "
                "and this script cannot tell; teach it that shape before trusting the result")

        literal, keyword = declared_setting(match)
        if keyword in ("false", "nil"):
            continue

        if literal is not None:
            if TTS_FIELD_CONTINUES.match(table[match.end():]):
                if match.group(3) is not None:
                    raise UpstreamShapeError(
                        f"{path}: an alert appends to a localised TTS, which no composed-site "
                        "pattern reads; teach it that shape before trusting the result")
                continue
            spoken[literal.strip()] += 1
        else:
            declared = top_level_text(table)
            if declared and DISPLAY_PLACEHOLDER.search(declared):
                raise UpstreamShapeError(
                    f"{path}: an alert speaks its text {declared!r}, whose placeholder is filled "
                    "in at runtime; teach it that shape before trusting the result")
            if declared:
                spoken[declared] += 1

        for reassigned in TEXT_REASSIGNMENT.finditer(chunk):
            spoken[reassigned.group(1).strip()] += 1

    return spoken, composed_sites(text, CONCATENATED_TTS_FIELD, path)


def top_level_text(table: str) -> str | None:
    """The alert's own `text`, not a Version entry's or an isConditional description's.

    None when it is empty or concatenated with something the game supplies.
    """
    depth = 0
    in_string = False
    index = 0
    while index < len(table):
        character = table[index]
        if in_string:
            if character == "\\":
                index += 1
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character == "{":
            depth += 1
        elif character == "}":
            if depth == 0:
                return None
            depth -= 1
        elif depth == 0 and (match := TOP_LEVEL_TEXT.match(table, index)):
            if match.group(2) or not match.group(1).strip():
                return None
            return match.group(1).strip()
        index += 1
    return None


def balanced_table(text: str, start: int) -> str:
    """The table literal opening at text[start], braces inside strings ignored."""
    depth = 0
    in_string = False
    index = start
    while index < len(text):
        character = text[index]
        if in_string:
            if character == "\\":
                index += 1
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
        index += 1
    raise UpstreamShapeError("an alert's Version table never closes")


def optional_texts(text: str) -> Counter[str]:
    """The texts of alerts a player can make speak by ticking TTS with no TTS text.

    NSRT's alert editor saves TTS = true in that case, and a true TTS speaks the alert's text,
    whatever the source default was. The editor locks sound only for NoEdit alerts, so special
    displays are offered too: most build their reminder from the alert and speak it, and the
    few that hard-code their own TTS cost one unused recording. A text
    with a display placeholder such as %p is filled in on screen and cannot be recorded whole.
    A Version step's text is what NSRT writes into an older saved alert on upgrade, so a player
    may hold that text instead.
    """
    optional: Counter[str] = Counter()
    for table, chunk in alert_tables(text):
        if NO_EDIT.search(table):
            continue
        declared = top_level_text(table)
        if declared and not DISPLAY_PLACEHOLDER.search(declared):
            optional[declared] += 1
        version = VERSION_TABLE.search(table)
        if version:
            for upgraded in TEXT_FIELD.finditer(balanced_table(table, version.end() - 1)):
                if upgraded.group(1).strip():
                    optional[upgraded.group(1).strip()] += 1
        for reassigned in TEXT_REASSIGNMENT.finditer(chunk):
            optional[reassigned.group(1).strip()] += 1
    return optional


def collect_optional(source: Path) -> Counter[str]:
    optional: Counter[str] = Counter()
    for path in iter_alert_files(source):
        optional.update(optional_texts(
            strip_lua_comments(path.read_text(encoding="utf-8", errors="replace"))))
    return optional


def declared_tts_by_alert(text: str) -> dict[str, str]:
    """Each alert's declared TTS setting, keyed by internalID: its literal or its keyword."""
    declared: dict[str, str] = {}
    for table, _ in alert_tables(text):
        identity = INTERNAL_ID.search(table)
        setting = TTS_FIELD.search(table)
        if identity and setting:
            literal, keyword = declared_setting(setting)
            value = literal if literal is not None else keyword
            if value is not None:
                declared[identity.group(1)] = value

    return declared


def copied_setting(text: str, local: str, declared: dict[str, str]) -> str | None:
    """The declared TTS of the alerts a name is bound to from the difficulty's alert table.

    NSRT keys that table by internalID, so `local x = diffData and diffData.Waves` names the
    alert declared with internalID "Waves". Files reuse names like `alert` across functions and
    scopes, which no line scan can follow, so every binding of the name in the file has to be
    readable: one this script cannot read refuses the copy, and one to an alert declared true
    reports true whatever the others say.
    """
    if hidden_binding(text, local):
        return None

    settings: list[str] = []
    for line in text.splitlines():
        match = BINDING.match(line)
        if not match:
            continue
        names = [name.strip() for name in match.group(1).split(",")]
        if local not in names:
            continue
        values = match.group(2).split(",")
        if len(values) != len(names):
            return None
        referenced = [declared.get(key) for key in ALERT_REFERENCE.findall(values[names.index(local)])]
        if not referenced or None in referenced:
            return None
        settings.extend(setting for setting in referenced if setting is not None)

    if not settings:
        return None

    return "true" if "true" in settings else settings[0]


def function_parameter(text: str, name: str) -> bool:
    """Whether the name appears as a function parameter anywhere in the file."""
    return bool(re.search(rf"\bfunction\b[^(\n]*\([^)]*\b{re.escape(name)}\b", text))


def hidden_binding(text: str, name: str) -> bool:
    """Whether the name is also bound somewhere the line scan cannot read.

    A parameter, a loop variable, or an assignment to the bare name (not a field of it) after
    `then`, `do` or `;` would let a readable binding elsewhere in the file answer for a value
    it never held. String contents
    are blanked first: a `)` in `name = "Abyssal Domain (First Soak)"` is not code.
    """
    word = re.escape(name)
    text = blank_strings(text)
    if function_parameter(text, name):
        return True

    patterns = [
        re.compile(rf"\bfor\b.*\b{word}\b.*\bin\b"),
        re.compile(rf"\bfor\s+{word}\s*="),
        re.compile(rf"(?:\bthen\b|\belse\b|\bdo\b|\brepeat\b|;|\))[^=]*(?<![\w.]){word}\b(?!\s*[.\[:])[^=]*=(?!=)"),
    ]
    return any(
        pattern.search(line)
        for line in text.splitlines()
        if name in line
        for pattern in patterns)


def continued(lines: list[str], index: int) -> bool:
    """Whether the statement on this line carries on to the next, which a line scan cannot read."""
    code = blank_strings(lines[index]).rstrip()
    if re.search(r"(?:\b(?:and|or|not)|\.\.|[(=+\-*/])$", code):
        return True
    following = next((line.strip() for line in lines[index + 1:] if line.strip()), "")
    return bool(re.match(r"(?:(?:and|or)\b|\.\.)", following))


def boolean_valued(expression: str) -> bool:
    """Whether an expression holding no string can only be a boolean, false or nil.

    An `and` chain yields its first falsy operand or its last one, so it is boolean when the
    last is a comparison or a negation. Any `or` could hand back a string from a table field,
    and a call or index could turn a comparison into one.
    """
    if re.search(r"\bor\b|[(\[{]", expression):
        return False
    last = re.split(r"\band\b", expression.strip().rstrip(","))[-1].strip()
    return last == "true" or bool(re.match(r"not\b", last)) or bool(COMPARISON.search(last))


def split_top_level(expression: str, keyword: str) -> list[str]:
    """The expression split on a keyword outside parentheses and strings."""
    code = blank_strings(expression)
    parts: list[str] = []
    depth = 0
    start = 0
    for match in re.finditer(rf"[()]|\b{keyword}\b", code):
        if match.group(0) == "(":
            depth += 1
        elif match.group(0) == ")":
            depth -= 1
        elif depth == 0:
            parts.append(expression[start:match.start()])
            start = match.end()
    parts.append(expression[start:])
    return parts


def literal_values(expression: str) -> list[str] | None:
    """The strings an expression can evaluate to, when every result is a literal.

    A literal, NSRT's EncounterAlertLoc (the key on enUS) or Loc (the enUS locale's entry for
    the key, else the key) around one, or a `cond and A or B` chain whose every result is one of
    those. The conditions are not spoken.
    """
    expression = expression.strip()
    code = blank_strings(expression)
    if CONCATENATION.search(code):
        return None
    if code.startswith("(") and code.endswith(")") and balanced_parentheses(code[1:-1]):
        return literal_values(expression[1:-1])
    call = LOCALISER_CALL.fullmatch(code)
    if call and balanced_parentheses(call.group(2)):
        keys = literal_values(expression[call.start(2):call.end(2)])
        if keys is None or call.group(1) == "EncounterAlertLoc":
            return keys
        return None if ENUS_LOC is None else [ENUS_LOC.get(key, key) for key in keys]
    if re.fullmatch(r"\"[^\"]*\"", expression):
        return [expression[1:-1].strip()]

    branches = split_top_level(expression, "or")
    results = [split_top_level(branch, "and")[-1] for branch in branches]
    if len(branches) == 1 and len(split_top_level(expression, "and")) == 1:
        return None
    values: list[str] = []
    for result in results:
        held = literal_values(result)
        if held is None:
            return None
        values.extend(held)
    return values


def balanced_parentheses(code: str) -> bool:
    depth = 0
    for character in code:
        depth += {"(": 1, ")": -1}.get(character, 0)
        if depth < 0:
            return False
    return depth == 0


def bound_strings(text: str, name: str) -> list[str] | None:
    """Every string a local can hold, when every binding of it in the file is readable."""
    if hidden_binding(text, name):
        return None

    lines = text.splitlines()
    strings: list[str] = []
    for index, line in enumerate(lines):
        match = BINDING.match(line)
        if not match:
            continue
        names = [bound.strip() for bound in match.group(1).split(",")]
        if name not in names:
            continue
        values = match.group(2).split(",")
        if len(values) != len(names) or continued(lines, index):
            return None
        held = resolved_strings(text, values[names.index(name)], follow=False)
        if held is None:
            return None
        strings.extend(held)

    return strings or None


def resolved_strings(text: str, expression: str, follow: bool = True) -> list[str] | None:
    """The strings an expression speaks, following one bare local; None when unreadable."""
    expression = expression.strip().rstrip(",").strip()
    if follow and IDENTIFIER.fullmatch(expression):
        return bound_strings(text, expression)
    return literal_values(expression)


def indentation(line: str) -> int:
    return len(line) - len(line.lstrip())


def enclosing_function(lines: list[str], index: int) -> tuple[int, int] | None:
    """The first and last line of the function body holding lines[index], read off indentation."""
    depth = indentation(lines[index])
    for start in range(index - 1, -1, -1):
        line = lines[start]
        if line.strip() and indentation(line) < depth and re.search(r"\bfunction\b", blank_strings(line)):
            break
    else:
        return None
    for end in range(index + 1, len(lines)):
        line = lines[end]
        if line.strip() and indentation(line) == indentation(lines[start]) and re.match(r"\s*end\b", line):
            return start, end
    return None


def scoped_strings(lines: list[str], first: int, body: list[str], at: int, expression: str) -> list[str] | None:
    """What a write at body[at] speaks when its value is a local of the enclosing function.

    The local must be bound once in that function, ahead of the write, with nothing shallower
    in between, so no other binding of the name (a nested one, an upvalue) can be the one used.
    """
    expression = expression.strip().rstrip(",").strip()
    if not IDENTIFIER.fullmatch(expression):
        return literal_values(expression)
    if hidden_binding("\n".join(body), expression) or function_parameter(lines[first], expression):
        return None
    bindings = [
        offset for offset, line in enumerate(body)
        if (match := BINDING.match(line))
        and expression in [name.strip() for name in match.group(1).split(",")]]
    if len(bindings) != 1 or bindings[0] >= at:
        return None
    bound_at = bindings[0]
    binding = BINDING.match(body[bound_at])
    if (binding is None or binding.group(1).strip() != expression
            or not body[bound_at].lstrip().startswith("local ") or continued(body, bound_at)
            or any(line.strip() and indentation(line) < indentation(body[bound_at])
                   for line in body[bound_at + 1:at + 1])):
        return None
    return literal_values(binding.group(2))


def own_text(text: str, target: str, index: int) -> list[str] | None:
    """What a reminder speaks when its TTS is true: the text it was given before that.

    CreateReminder swaps a true TTS for the reminder's text. Within the function setting the
    TTS, the reminder has to be a CopyTable copy whose text is then overwritten unconditionally,
    so the copy's own text no longer matters, and every other write to its text has to be
    readable. Nothing between the copy and the TTS may sit shallower than the copy, or the TTS
    could belong to some other reminder. Anything else may speak something this scan never sees.
    """
    receiver = target[:-len(".TTS")] if target.endswith(".TTS") else None
    lines = text.splitlines()
    scope = enclosing_function(lines, index)
    if not receiver or not IDENTIFIER.fullmatch(receiver) or not scope:
        return None
    first, last = scope
    body = lines[first + 1:last]
    if hidden_binding("\n".join(body), receiver) or function_parameter(lines[first], receiver):
        return None

    bindings = [
        (offset, match) for offset, line in enumerate(body)
        if (match := BINDING.match(line))
        and receiver in [name.strip() for name in match.group(1).split(",")]]
    if len(bindings) != 1:
        return None
    bound_at, binding = bindings[0]
    tts_at = index - first - 1
    if any(line.strip() and indentation(line) < indentation(body[bound_at])
           for line in body[bound_at + 1:tts_at + 1]):
        return None
    if (binding.group(1).strip() != receiver or not body[bound_at].lstrip().startswith("local ")
            or not re.match(r"\s*CopyTable\(", binding.group(2))):
        return None

    name = re.escape(receiver)
    written = re.compile(rf"(?<![\w.]){name}\.text\s*(?:=(?!=)|,)|,\s*{name}\.text\b")
    readable = re.compile(rf"^\s*{name}\.text\s*=(?!=)(.+)$")
    strings: list[str] = []
    overwritten = False
    for offset, line in enumerate(body):
        if not written.search(blank_strings(line)):
            continue
        match = readable.match(line)
        if not match or continued(body, offset):
            return None
        held = scoped_strings(lines, first, body, offset, match.group(1))
        if held is None:
            return None
        strings.extend(held)
        if bound_at < offset < tts_at and indentation(line) == indentation(body[bound_at]):
            overwritten = True

    return strings if overwritten else None


def spoken_in_late_assignments(text: str, path: str) -> tuple[Counter[str], list[Composed]]:
    """Read every `TTS = <expression>` written outside an alert's table literal.

    Encounters swap an alert's speech at runtime through locals of their own naming, not only
    through `data`. A reminder built at runtime may copy another alert's TTS setting; it then
    speaks that alert's string (already read where it was declared), nothing when that is
    false or nil, and its own text when that is true.
    """
    spoken: Counter[str] = Counter()
    composed: list[Composed] = []
    readable: set[str] = set()
    declared = declared_tts_by_alert(text)
    lines = text.splitlines()
    for line_number, line in enumerate(lines, start=1):
        match = LATE_TTS_ASSIGNMENT.match(line)
        if not match:
            continue
        if continued(lines, line_number - 1):
            raise UpstreamShapeError(
                f"{path}:{line_number} sets {match.group(1)} over more than one line; teach it "
                "that shape before trusting the result")

        target, expression = match.group(1), match.group(2)
        fragments = literals_in(expression)

        if not fragments:
            # A pass-through of a local this file already spelled out is not a second value.
            if any(re.search(rf"(?<![\w.]){re.escape(name)}\b", expression) for name in readable):
                continue
            if expression.strip().rstrip(",").split()[0] in ("false", "nil"):
                continue
            if boolean_valued(expression):
                own = own_text(text, target, line_number - 1)
                if own is None:
                    raise UpstreamShapeError(
                        f"{path}:{line_number} sets {target} to a boolean, so it speaks its own "
                        "text, which this script cannot read; teach it that shape before "
                        "trusting the result")
                spoken.update(own)
                continue
            copy = SETTING_COPY.match(expression)
            setting = copied_setting(text, copy.group(1), declared) if copy else None
            if setting == "true":
                raise UpstreamShapeError(
                    f"{path}:{line_number} copies the TTS setting of an alert declared true, "
                    "so it speaks its own text; teach it that shape before trusting the result")
            if setting is not None:
                continue
            if copy and function_parameter(text, copy.group(1)):
                name = copy.group(1)
                has_diffdata_binding = False
                for file_line in text.splitlines():
                    m = BINDING.match(file_line)
                    if not m:
                        continue
                    names = [n.strip() for n in m.group(1).split(",")]
                    if name not in names:
                        continue
                    values = m.group(2).split(",")
                    if len(values) != len(names):
                        continue
                    if ALERT_REFERENCE.search(values[names.index(name)]):
                        has_diffdata_binding = True
                        break
                if not has_diffdata_binding:
                    continue
            raise UpstreamShapeError(
                f"{path}:{line_number} sets {target} from an expression holding no string "
                "this script can read; teach it that shape before trusting the result")

        if CONCATENATION.search(expression):
            composed.append(Composed(f"{path}:{line_number}", fragments))
        else:
            for fragment in fragments:
                spoken[fragment.strip()] += 1

        binding = LOCAL_BINDING.match(line)
        if binding:
            readable.add(binding.group(1))

    return spoken, composed


def reminder_sound_strings(text: str, start: int) -> list[str] | None:
    """What a PlayReminderSound call whose arguments open at text[start] can speak.

    It speaks its second argument when that is set, and otherwise the TTS of the table it is
    handed. A table built elsewhere is a reminder already read where its TTS was set. None when
    any of it is unreadable.
    """
    if text[start] == "{":
        first, rest = balanced_table(text, start), []
    else:
        code = blank_strings(text)
        depth = 1
        index = start + 1
        while index < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[index], 0)
            index += 1
        first, *rest = split_top_level_commas(text[start + 1:index - 1])
    if len(rest) > 1:
        return None

    strings: list[str] = []
    if rest:
        default = resolved_strings(text, rest[0])
        if default is None:
            return None
        strings.extend(default)
    if first.strip().startswith("{"):
        field = TABLE_TTS.search(first)
        if field and field.group(1).strip() not in ("false", "nil"):
            held = resolved_strings(text, field.group(1))
            if held is None:
                return None
            strings.extend(held)
    return strings


def split_top_level_commas(arguments: str) -> list[str]:
    code = blank_strings(arguments)
    parts: list[str] = []
    depth = 0
    begin = 0
    for index, character in enumerate(code):
        if character in "({[":
            depth += 1
        elif character in ")}]":
            depth -= 1
        elif character == "," and depth == 0:
            parts.append(arguments[begin:index])
            begin = index + 1
    parts.append(arguments[begin:])
    return parts


def spoken_in_direct_calls(source: Path) -> tuple[Counter[str], list[Composed]]:
    """Collect literal NSAPI:TTS arguments, and the prefixes a runtime value is appended to.

    A call passing a bare variable is NSRT's own plumbing handing along a string this script
    has already read off an alert. A call concatenating onto a literal is different: the
    string it speaks never exists in full in the source.
    """
    spoken: Counter[str] = Counter()
    composed: list[Composed] = []
    for path in shipped_lua_files(source):
        text = strip_lua_comments(path.read_text(encoding="utf-8", errors="replace"))
        for call in LITERAL_CALL.finditer(text):
            spoken[call.group(1).strip()] += 1
        for call in REMINDER_SOUND_CALL.finditer(text):
            held = reminder_sound_strings(text, call.end())
            if held is None:
                line_number = text.count("\n", 0, call.start()) + 1
                raise UpstreamShapeError(
                    f"{path.relative_to(source)}:{line_number} hands PlayReminderSound a TTS "
                    "this script cannot read; teach it that shape before trusting the result")
            spoken.update(held)
        composed.extend(
            composed_sites(text, CONCATENATED_CALL, str(path.relative_to(source))))

    return spoken, composed


def load_enus_locale(source: Path) -> dict[str, str] | None:
    """NSRT's own enUS strings, by key; None when the checkout has no such file."""
    paths = sorted(
        path for path in source.glob("**/Locales/enUS.lua")
        if path.parent.parent.name == "NorthernSkyRaidTools")
    if not paths:
        return None
    entries = ENUS_ENTRY.findall(paths[0].read_text(encoding="utf-8", errors="replace"))
    return {key: value if not literal_true else key for key, value, literal_true in entries}


def collect_spoken(source: Path) -> tuple[Counter[str], list[Composed]]:
    global ENUS_LOC
    ENUS_LOC = load_enus_locale(source)
    spoken: Counter[str] = Counter()
    composed: list[Composed] = []
    for path in iter_alert_files(source):
        text = strip_lua_comments(path.read_text(encoding="utf-8", errors="replace"))
        declared, declared_composed = spoken_in_alerts(text, path.name)
        spoken.update(declared)
        composed.extend(declared_composed)

        late, late_composed = spoken_in_late_assignments(text, path.name)
        spoken.update(late)
        composed.extend(late_composed)

    if not spoken:
        raise UpstreamShapeError(
            "no alert speaks anything, which is a parse failure rather than full coverage")

    direct, direct_composed = spoken_in_direct_calls(source)
    spoken.update(direct)
    composed.extend(direct_composed)
    return spoken, composed


def buff_table_ids(source: Path) -> list[int]:
    ids: set[int] = set()
    for path in shipped_lua_files(source):
        text = strip_lua_comments(path.read_text(encoding="utf-8", errors="replace"))
        for match in BUFF_TABLE.finditer(text):
            depth = 1
            end = match.end()
            while end < len(text) and depth > 0:
                if text[end] == "{":
                    depth += 1
                elif text[end] == "}":
                    depth -= 1
                end += 1
            for entry in BUFF_TABLE_ENTRY.finditer(text[match.end():end]):
                ids.update(int(number) for number in re.findall(r"\d+", entry.group(1)))

    return sorted(ids)


def composed_signatures(source: Path, composed: list[Composed]) -> list[str]:
    """Stable identities for the composed sites: file and fragments, no line numbers.

    The Rebuff site speaks GetSpellInfo(buffs[class]).name, so the strings it can produce
    change exactly when that table does; its signature pins the table's spell IDs.
    """
    signatures = {
        site.location.rsplit(":", 1)[0] + "  "
        + " .. ".join(f'"{fragment}"' for fragment in site.fragments)
        for site in composed
    }
    if any("Rebuff " in site.fragments for site in composed):
        ids = buff_table_ids(source)
        if not ids:
            raise UpstreamShapeError(
                "a Rebuff site composes from a buffs table this script cannot find; teach it "
                "the new shape before trusting the snapshot")
        signatures.add("buffs  " + " ".join(str(identifier) for identifier in ids))

    return sorted(signatures)


def load_vocabulary(paths: Iterable[Path]) -> set[str]:
    covered: set[str] = set()
    for path in paths:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#"):
                covered.add(line.casefold())

    if not covered:
        raise UpstreamShapeError("the tracked vocabulary is empty")

    return covered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="get a checkout with: mkdir nsrt-src && curl -sfL "
               "https://github.com/Reloe/NorthernSkyRaidTools/archive/refs/heads/main.tar.gz "
               "| tar -xz -C nsrt-src --strip-components=1")
    parser.add_argument("--source", type=Path, required=True,
                        help="a Northern Sky Raid Tools checkout")
    parser.add_argument("--vocabulary", type=Path, action="append", required=True,
                        help="a tracked callout vocabulary; repeat to merge several")
    parser.add_argument("--output", type=Path,
                        help="write the uncovered strings here, one per line")
    parser.add_argument("--composed", type=Path,
                        help="fail unless the composed-site snapshot in this file still holds")
    parser.add_argument("--write-composed", type=Path,
                        help="write the current composed-site snapshot here")
    parser.add_argument("--exit-zero", action="store_true",
                        help="report uncovered strings without failing")
    args = parser.parse_args(argv)

    try:
        spoken, composed = collect_spoken(args.source)
        optional = Counter({
            string: count for string, count in collect_optional(args.source).items()
            if string not in spoken})
        covered = load_vocabulary(args.vocabulary)
        signatures = (
            composed_signatures(args.source, composed)
            if args.composed or args.write_composed else [])
    except UpstreamShapeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.write_composed:
        args.write_composed.write_text(
            "# Runtime-composed TTS sites in Northern Sky Raid Tools, and the buff table the\n"
            "# Rebuff site reads. On a mismatch: enumerate what the new or changed site can\n"
            "# speak into nsrt-extra-vocabulary.txt (note phrases into nsrt-note-vocabulary.txt),\n"
            "# then regenerate this file by rerunning\n"
            "# scripts/check_nsrt_tts_coverage.py with --write-composed nsrt-composed-sites.txt.\n"
            + "".join(f"{signature}\n" for signature in signatures),
            encoding="utf-8")

    if args.composed:
        expected = {
            line.strip()
            for line in args.composed.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        }
        if expected != set(signatures):
            print("error: the composed-site snapshot no longer holds; enumerate what each "
                  "new or changed site can speak into nsrt-extra-vocabulary.txt (note phrases "
                  "into nsrt-note-vocabulary.txt), then "
                  "regenerate it with --write-composed", file=sys.stderr)
            for signature in sorted(set(signatures) - expected):
                print(f"  new:  {signature}", file=sys.stderr)
            for signature in sorted(expected - set(signatures)):
                print(f"  gone: {signature}", file=sys.stderr)
            return 1

    uncovered = sorted(
        ((count, string) for string, count in spoken.items()
         if string.casefold() not in covered),
        key=lambda pair: (-pair[0], pair[1].casefold()))

    uncovered_optional = sorted(
        ((count, string) for string, count in optional.items()
         if string.casefold() not in covered),
        key=lambda pair: (-pair[0], pair[1].casefold()))

    print(f"{len(spoken)} strings can be spoken, {len(spoken) - len(uncovered)} recorded")
    for count, string in uncovered:
        print(f"  {count:>3} alert(s)  {string}")

    print(f"{len(optional)} more alert texts speak once a player ticks TTS, "
          f"{len(optional) - len(uncovered_optional)} recorded")
    for count, string in uncovered_optional:
        print(f"  {count:>3} alert(s)  {string}")

    if composed:
        print(f"{len(composed)} built at runtime, so no recording matches them whole. "
              "Enumerate what the game can append and add the results by hand:")
        for site in composed:
            print(f"  {site}")

    if args.output:
        args.output.write_text(
            "".join(f"{string}\n" for _, string in uncovered + uncovered_optional),
            encoding="utf-8")

    return 0 if args.exit_zero or not (uncovered or uncovered_optional) else 1


if __name__ == "__main__":
    sys.exit(main())
