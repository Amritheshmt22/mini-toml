# mini-toml

A TOML parser in one Python file. It reads a config file into nested dicts, or
tells you which line is wrong and why. No dependencies, no schema, no `pip`.

```
$ cat app.toml
title = "mini-toml"
tags = ["a", "b"]

[server]
host = "127.0.0.1"
port = 8080

[[items]]
name = "one"

$ python3 minitoml.py app.toml
{
  "title": "mini-toml",
  "tags": ["a", "b"],
  "server": {"host": "127.0.0.1", "port": 8080},
  "items": [{"name": "one"}]
}
```

## What it does

- Tables `[a.b]`, arrays of tables `[[items]]`, and dotted keys `a.b.c = 1`.
- All four string forms: basic `"..."`, literal `'...'`, and the multi-line
  versions of each, including line continuations.
- Integers in decimal, hex, octal and binary, with `_` separators; floats with
  exponents; `inf` and `nan`.
- Booleans, arrays (multi-line, trailing commas, comments inside), inline tables.
- Dates, times and date-times as real `datetime` objects, not strings.
- Errors with the line number and what was expected, because a config parser is
  only useful when the config is wrong.

## How it works

One character-level parser with a position and a line counter. Everything else
is derived from those two numbers.

```
document  := statement*
statement := table_header | key_value
table_header := '[' path ']' | '[[' path ']]'
key_value := path '=' value
path      := key_part ('.' key_part)*
value     := string | number | bool | date | array | inline_table
```

**The current table is a pointer, not a path.** `[server]` walks to the dict for
`server` and stores it; every following `key = value` writes into that dict
until the next header. `[[items]]` appends a new dict to a list and points at it,
which is why a `[items.sub]` header after two `[[items]]` blocks lands inside the
second one.

**Strings are read character by character**, because escapes, multi-line forms
and line continuations all need to know where the terminator is. A literal
string copies bytes untouched; a basic string decodes `\t`, `\n`, `\"`, `\\`,
`\uXXXX` and `\UXXXXXXXX`, and a `\` at the end of a line inside a multi-line
string joins the next line.

**Numbers are classified after the fact.** The parser reads a token up to the
next delimiter, then decides what it is: a date-time pattern, a date, a time, a
based integer, a decimal integer, or a float. That keeps the value parser small
and makes the error message specific ("`01` has a leading zero").

**Duplicate keys are an error, not a last-write-wins.** `a = 1` followed by
`a = 2` reports line 2; a table defined twice reports both. Silence here is how
configs become impossible to debug.

## Run it

```bash
python3 minitoml.py app.toml            # pretty-printed JSON
python3 minitoml.py app.toml --check    # parse only, print a summary
sh tests/run_tests.sh                   # 42 tests
```

```python
import minitoml
doc = minitoml.parse(open("app.toml").read())
```

No dependencies beyond the Python 3 standard library.

## Real output

Errors, one per line, with the line number:

```
$ python3 minitoml.py bad.toml
bad.toml: line 2: duplicate key 'a'
bad.toml: line 1: unterminated string (a newline inside a single-line string)
bad.toml: line 1: '01' has a leading zero
bad.toml: line 1: unknown escape \q
bad.toml: line 1: '2026-13-45' is not a valid date
bad.toml: line 5: expected ',' or ']' in an array but found ''
bad.toml: line 1: unexpected 'b' after the value
```

Values come back typed, not as strings:

| TOML | Python |
| --- | --- |
| `a = 2026-12-26` | `datetime.date(2026, 12, 26)` |
| `a = 07:32:00` | `datetime.time(7, 32)` |
| `a = 2026-12-26T07:32:00Z` | `datetime.datetime(2026, 12, 26, 7, 32, tzinfo=utc)` |
| `a = 0xff` | `255` |
| `a = 1_000_000` | `1000000` |
| `a = 1e3` | `1000.0` |

### It parses the TOML files that are actually on this machine

The best check was not a test I wrote: it was pointing the parser at every
`.toml` file installed on the system, which includes real `pyproject.toml` and
`Cargo.toml` files from npm, ESLint, Jupyter and pandas.

```
parsed 11 real .toml files, 0 failed
```

That number started at 10 of 11. The file that failed was pandas'
`pyproject.toml`, on a multi-line string with backslash line continuations, a
feature I had skipped. It is implemented now and has a test.

Throughput on a generated document:

| document | time |
| --- | --- |
| 2,000 tables, 195 KB, ~10,000 keys | 128 ms |

## Tests

42 tests in `tests/test_minitoml.py`, run with `sh tests/run_tests.sh`:

- integers in four bases, floats, exponents, `_` separators, `inf`
- dates, times and date-times becoming `datetime` objects
- all four string forms, escapes, unicode escapes, line continuations
- bare, quoted and dotted keys; tables; arrays of tables; the "table after an
  array of tables lands inside the last one" rule
- arrays: empty, nested, multi-line, trailing commas, comments inside
- inline tables, including dotted keys inside one
- a date-time separated by a space, and a document with Windows line endings
- fifteen error cases, each checked for the message *and* the line number
- a whole-document test, plus the empty document

## Bugs this caught in itself

**1. Real files found a missing feature that my own tests never would have.**
Running the parser over every `.toml` file on the machine failed on pandas'
`pyproject.toml`: a multi-line basic string with a backslash at the end of each
line. That is the TOML line-continuation rule, and I had not implemented it. My
own 39 tests passed while it was missing, because I wrote them from the same
mental model that wrote the parser, and that model did not include
continuations. Running the thing on real input found the gap in seconds.

**2. A date-time written with a space failed to parse.** `a = 1979-05-27
07:32:00` is valid TOML, and the parser reported `unexpected '0' after the
value`: the scalar scanner stops at the space, so it read a date, and then found
the time sitting in the middle of the line. The date branch now looks ahead for a
time when it sees a space.

**3. Windows line endings broke every line.** A file saved with CRLF failed with
`'1\r' is not a valid value`, because `\r` was not a delimiter and not a
newline. Both are fixed: CRLF ends a statement like any other newline, and a
carriage return ends a scalar. Half the config files on a Windows machine would
have hit this.

All three were found the same way, and it was not by reading the code: I fed the
parser inputs I had not written tests for, including the ones already on the
disk.

## Limits

- No dotted-key-in-inline-table edge cases beyond the simple ones, and inline
  tables are not checked for the spec's "must be on one line" rule.
- Integer and float ranges are not checked against the 64-bit limits the spec
  sets; Python's integers are unbounded, so a value that TOML would reject parses
  here.
- Local dates with offsets are parsed by `datetime.fromisoformat`, so behaviour
  follows Python's rules rather than the spec's in a few unusual shapes.
- No encoder: this reads TOML, it does not write it.
- No schema, no defaults, no environment expansion. Those are the job of whatever
  loads the config, not of the parser.
- Keys are plain strings, so `"a b"` and `a-b` are different keys but `"1"` and
  `1` are both the string `"1"`, as the spec requires.

## What I learned

- A parser is easy to test into a false sense of security. My 39 tests passed
  while a real `pyproject.toml` on the same disk failed, because the tests were
  written from the same understanding as the code. Running the thing on real
  input found the gap in seconds.
- Errors with line numbers are the feature. Every time I hit a failure while
  building this, the line number told me what the grammar had actually done
  versus what I thought it had done.
- The current-table pointer is what makes tables and arrays of tables cheap to
  support: no path resolution at write time, just a walk when the header is read.
- Classifying a scalar token after reading it keeps the value parser tiny, and
  the error messages more specific than a single "invalid value".

## AI assistance

Built with an AI coding agent (Instinct), directed and reviewed by Amrithesh Mt:
the parser, the tests and this README were produced in that session, and every
output above is copied from real runs of this code, including the run over the
TOML files installed on this machine. It is not a copy of an existing parser. The
bugs listed above were real failures hit while building it, kept in rather than
tidied away.
