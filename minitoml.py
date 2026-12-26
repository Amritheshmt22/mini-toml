#!/usr/bin/env python3
"""minitoml - a TOML parser for the parts of the format people actually write.

Tables, arrays of tables, dotted keys, all four string forms, integers (with
bases and `_` separators), floats, booleans, arrays, inline tables and
date/times. Every error carries the line it happened on, which is the only
thing that makes a config parser usable when the config is wrong.
"""

import datetime
import json
import re
import sys

__all__ = ["TomlError", "parse"]


class TomlError(ValueError):
    """A TOML document that cannot be parsed, with the line number in the text."""


_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_DEC_INT = re.compile(r"[+-]?(?:0|[1-9](?:_?\d)*)")
_FLOAT = re.compile(r"[+-]?(?:0|[1-9](?:_?\d)*)(?:\.[0-9](?:_?\d)*)?(?:[eE][+-]?[0-9](?:_?\d)*)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_TIME = re.compile(r"\d{2}:\d{2}:\d{2}(?:\.\d+)?")
_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")
_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r",
            '"': '"', "\\": "\\"}


def parse(text):
    """Parse a TOML document into nested dicts."""
    return _Parser(text).parse()


class _Parser:
    def __init__(self, text):
        self.text = text
        self.pos = 0
        self.line = 1
        self.root = {}
        self.current = self.root
        self.explicit_tables = set()      # paths written as [table]
        self.table_arrays = set()         # paths written as [[array]]

    # ---- character helpers ----------------------------------------

    def peek(self, offset=0):
        index = self.pos + offset
        return self.text[index] if index < len(self.text) else ""

    def advance(self, count=1):
        for _ in range(count):
            if self.pos >= len(self.text):
                return
            if self.text[self.pos] == "\n":
                self.line += 1
            self.pos += 1

    def startswith(self, text):
        return self.text.startswith(text, self.pos)

    def error(self, message):
        raise TomlError("line %d: %s" % (self.line, message))

    def expect(self, char):
        if self.peek() != char:
            found = self.peek() or "end of file"
            self.error("expected %r but found %r" % (char, found))
        self.advance()

    def skip_inline_ws(self):
        while self.peek() in (" ", "\t"):
            self.advance()

    def skip_comment(self):
        if self.peek() == "#":
            while self.peek() not in ("", "\n"):
                self.advance()

    def skip_blank(self):
        """Whitespace, comments and newlines: the filler between statements.

        Windows line endings count as newlines too. A config file saved with
        CRLF is not a rare edge case, and without this every value on every
        line fails with a stray carriage return in the token.
        """
        while True:
            self.skip_inline_ws()
            self.skip_comment()
            if self.peek() == "\r" and self.peek(1) == "\n":
                self.advance()
                continue
            if self.peek() == "\n":
                self.advance()
                continue
            return

    def end_of_statement(self):
        self.skip_inline_ws()
        self.skip_comment()
        if self.peek() == "\r" and self.peek(1) == "\n":
            return
        if self.peek() not in ("", "\n"):
            self.error("unexpected %r after the value" % self.peek())

    # ---- document -------------------------------------------------

    def parse(self):
        while True:
            self.skip_blank()
            if self.peek() == "":
                break
            if self.peek() == "[":
                self.parse_table_header()
            else:
                self.parse_key_value()
            self.end_of_statement()
        return self.root

    def parse_table_header(self):
        self.expect("[")
        is_array = False
        if self.peek() == "[":
            is_array = True
            self.advance()
        self.skip_inline_ws()

        path = self.parse_dotted_key()
        self.skip_inline_ws()
        self.expect("]")
        if is_array:
            self.expect("]")

        if is_array:
            self.open_table_array(path)
        else:
            self.open_table(path)

    def open_table(self, path):
        key = tuple(path)
        if key in self.explicit_tables:
            self.error("table %s is defined twice" % ".".join(path))
        if key in self.table_arrays:
            self.error("%s is an array of tables, not a table" % ".".join(path))

        target = self.root
        for depth, part in enumerate(path):
            if part not in target:
                target[part] = {}
            if isinstance(target[part], list):
                if not target[part]:
                    self.error("%s is an empty array of tables" % ".".join(path[:depth + 1]))
                target = target[part][-1]
                continue
            if not isinstance(target[part], dict):
                self.error("%s is a value, not a table" % ".".join(path[:depth + 1]))
            target = target[part]

        self.explicit_tables.add(key)
        self.current = target

    def open_table_array(self, path):
        key = tuple(path)
        if key in self.explicit_tables:
            self.error("%s is a table, not an array of tables" % ".".join(path))

        target = self.root
        for depth, part in enumerate(path[:-1]):
            if part not in target:
                target[part] = {}
            if isinstance(target[part], list):
                target = target[part][-1]
                continue
            if not isinstance(target[part], dict):
                self.error("%s is a value, not a table" % ".".join(path[:depth + 1]))
            target = target[part]

        last = path[-1]
        if last not in target:
            target[last] = []
        if not isinstance(target[last], list):
            self.error("%s is a table, not an array of tables" % ".".join(path))

        new_table = {}
        target[last].append(new_table)
        self.table_arrays.add(key)
        self.current = new_table

    def parse_key_value(self):
        path = self.parse_dotted_key()
        self.skip_inline_ws()
        self.expect("=")
        self.skip_inline_ws()
        value = self.parse_value()

        target = self.current
        for part in path[:-1]:
            if part not in target:
                target[part] = {}
            if not isinstance(target[part], dict):
                self.error("key %r is already a value, not a table" % part)
            target = target[part]

        if path[-1] in target:
            self.error("duplicate key %r" % path[-1])
        target[path[-1]] = value

    def parse_dotted_key(self):
        parts = []
        while True:
            self.skip_inline_ws()
            parts.append(self.parse_key_part())
            self.skip_inline_ws()
            if self.peek() == ".":
                self.advance()
                continue
            return parts

    def parse_key_part(self):
        if self.peek() == '"':
            return self.parse_basic_string()
        if self.peek() == "'":
            return self.parse_literal_string()
        match = _BARE_KEY.match(self.text, self.pos)
        if not match:
            self.error("expected a key but found %r" % (self.peek() or "end of file"))
        self.advance(len(match.group(0)))
        return match.group(0)

    # ---- values ---------------------------------------------------

    def parse_value(self):
        char = self.peek()
        if char == "":
            self.error("expected a value but the document ended")
        if char == '"':
            return self.parse_basic_string()
        if char == "'":
            return self.parse_literal_string()
        if char == "[":
            return self.parse_array()
        if char == "{":
            return self.parse_inline_table()
        if self.startswith("true"):
            self.advance(4)
            return True
        if self.startswith("false"):
            self.advance(5)
            return False
        return self.parse_scalar()

    def parse_basic_string(self):
        if self.startswith('"""'):
            self.advance(3)
            if self.peek() == "\n":
                self.advance()
            return self.read_string('"""', escapes=True, multiline=True)
        self.expect('"')
        return self.read_string('"', escapes=True, multiline=False)

    def parse_literal_string(self):
        if self.startswith("'''"):
            self.advance(3)
            if self.peek() == "\n":
                self.advance()
            return self.read_string("'''", escapes=False, multiline=True)
        self.expect("'")
        return self.read_string("'", escapes=False, multiline=False)

    def read_string(self, terminator, escapes, multiline):
        out = []
        while True:
            if self.peek() == "":
                self.error("unterminated string")
            if self.startswith(terminator):
                self.advance(len(terminator))
                return "".join(out)
            char = self.peek()
            if char == "\n" and not multiline:
                self.error("unterminated string (a newline inside a single-line string)")
            if escapes and char == "\\":
                self.advance()
                if multiline and self.skip_line_continuation():
                    continue
                out.append(self.read_escape())
                continue
            out.append(char)
            self.advance()

    def skip_line_continuation(self):
        """A backslash at the end of a line inside a multi-line basic string
        joins the lines: the newline and the next line's leading whitespace go
        away. Without this, every wrapped command string in a real pyproject.toml
        fails to parse."""
        start = self.pos
        while self.peek() in (" ", "\t"):
            self.advance()
        if self.peek() != "\n":
            self.pos = start          # not a continuation after all
            return False
        while self.peek() in (" ", "\t", "\n"):
            self.advance()
        return True

    def read_escape(self):
        char = self.peek()
        if char in _ESCAPES:
            self.advance()
            return _ESCAPES[char]
        if char == "u":
            self.advance()
            return self.read_unicode_escape(4)
        if char == "U":
            self.advance()
            return self.read_unicode_escape(8)
        self.error("unknown escape \\%s" % (char or ""))

    def read_unicode_escape(self, digits):
        text = self.text[self.pos:self.pos + digits]
        if len(text) < digits or any(c not in "0123456789abcdefABCDEF" for c in text):
            self.error("\\u escape needs %d hex digits" % digits)
        self.advance(digits)
        try:
            return chr(int(text, 16))
        except ValueError:
            self.error("\\u%s is not a valid character" % text)

    def parse_array(self):
        self.expect("[")
        items = []
        while True:
            self.skip_blank()                  # newlines and comments are allowed here
            if self.peek() == "]":
                self.advance()
                return items
            if self.peek() == "":
                self.error("unterminated array")
            items.append(self.parse_value())
            self.skip_blank()
            if self.peek() == ",":
                self.advance()
                continue
            if self.peek() == "]":
                self.advance()
                return items
            self.error("expected ',' or ']' in an array but found %r" % self.peek())

    def parse_inline_table(self):
        self.expect("{")
        table = {}
        self.skip_inline_ws()
        if self.peek() == "}":
            self.advance()
            return table
        while True:
            self.skip_inline_ws()
            if self.peek() in ("", "\n"):
                self.error("unterminated inline table")
            path = self.parse_dotted_key()
            self.skip_inline_ws()
            self.expect("=")
            self.skip_inline_ws()
            value = self.parse_value()

            target = table
            for part in path[:-1]:
                if part not in target:
                    target[part] = {}
                if not isinstance(target[part], dict):
                    self.error("key %r is already a value" % part)
                target = target[part]
            if path[-1] in target:
                self.error("duplicate key %r in an inline table" % path[-1])
            target[path[-1]] = value

            self.skip_inline_ws()
            if self.peek() == ",":
                self.advance()
                continue
            if self.peek() == "}":
                self.advance()
                return table
            self.error("expected ',' or '}' in an inline table but found %r" % self.peek())

    def parse_scalar(self):
        start = self.pos
        while self.peek() not in ("", " ", "\t", "\n", "\r", ",", "]", "}", "#"):
            self.advance()
        token = self.text[start:self.pos]
        if not token:
            self.error("expected a value")

        if _DATETIME.fullmatch(token):
            return self.build_datetime(token)

        # TOML allows a space between the date and the time, but the scalar
        # scanner stops at the space, so the time has to be picked up here.
        if _DATE.fullmatch(token) and self.peek() == " ":
            saved = self.pos
            self.advance()
            time_start = self.pos
            while self.peek() not in ("", " ", "\t", "\n", "\r", ",", "]", "}", "#"):
                self.advance()
            time_token = self.text[time_start:self.pos]
            if _TIME.fullmatch(time_token):
                return self.build_datetime(token + " " + time_token)
            self.pos = saved

        if _DATE.fullmatch(token):
            return self.build_date(token)
        if _TIME.fullmatch(token):
            return self.build_time(token)

        if token in ("inf", "+inf", "-inf", "nan", "+nan", "-nan"):
            return float(token.replace("inf", "Infinity").replace("nan", "NaN"))

        for prefix, base in (("0x", 16), ("0o", 8), ("0b", 2)):
            body = token[1:] if token.startswith(("+", "-")) else token
            if body.startswith(prefix):
                digits = body[2:].replace("_", "")
                if not digits:
                    self.error("%r has no digits" % token)
                try:
                    return int(token.replace("_", ""), 0)
                except ValueError:
                    self.error("%r is not a valid integer in base %d" % (token, base))

        if _DEC_INT.fullmatch(token):
            return int(token.replace("_", ""))

        if _FLOAT.fullmatch(token) and ("." in token or "e" in token or "E" in token):
            return float(token.replace("_", ""))

        stripped = token.replace("_", "").lstrip("+-")
        if len(stripped) > 1 and stripped[0] == "0" and stripped[1].isdigit():
            self.error("%r has a leading zero" % token)
        self.error("%r is not a valid value" % token)

    def build_date(self, token):
        try:
            return datetime.date.fromisoformat(token)
        except ValueError:
            self.error("%r is not a valid date" % token)

    def build_time(self, token):
        try:
            return datetime.time.fromisoformat(token)
        except ValueError:
            self.error("%r is not a valid time" % token)

    def build_datetime(self, token):
        text = token.replace(" ", "T", 1)
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return datetime.datetime.fromisoformat(text)
        except ValueError:
            self.error("%r is not a valid date-time" % token)


# ----------------------------------------------------------------------
# command line
# ----------------------------------------------------------------------

def _dump(value):
    if isinstance(value, dict):
        return {k: _dump(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_dump(v) for v in value]
    if isinstance(value, (datetime.date, datetime.time, datetime.datetime)):
        return value.isoformat()
    return value


def main(argv):
    if len(argv) < 2:
        print("usage: minitoml.py <file.toml> [--check]", file=sys.stderr)
        return 2

    path = argv[1]
    check_only = "--check" in argv[2:]

    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError as err:
        print("minitoml: %s" % err, file=sys.stderr)
        return 2

    try:
        document = parse(text)
    except TomlError as err:
        print("%s: %s" % (path, err), file=sys.stderr)
        return 1

    if check_only:
        print("ok: %d top-level keys" % len(document))
    else:
        print(json.dumps(_dump(document), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
