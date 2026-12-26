"""Tests for minitoml: values, keys, tables, and the errors that make a config
parser usable when the config is wrong."""

import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minitoml import TomlError, parse


class TestScalars(unittest.TestCase):
    def test_integers(self):
        doc = parse('a = 0\nb = -17\nc = +5\nd = 1_000_000\n')
        self.assertEqual(doc, {"a": 0, "b": -17, "c": 5, "d": 1000000})

    def test_bases(self):
        doc = parse("a = 0xff\nb = 0o17\nc = 0b1010\n")
        self.assertEqual(doc, {"a": 255, "b": 15, "c": 10})

    def test_floats(self):
        doc = parse("a = 0.75\nb = 1e3\nc = -2.5e-2\nd = 1_0.5\n")
        self.assertEqual(doc, {"a": 0.75, "b": 1000.0, "c": -0.025, "d": 10.5})

    def test_booleans(self):
        self.assertEqual(parse("a = true\nb = false\n"), {"a": True, "b": False})

    def test_special_floats(self):
        doc = parse("a = inf\nb = -inf\n")
        self.assertEqual(doc["a"], float("inf"))
        self.assertEqual(doc["b"], float("-inf"))

    def test_datetime_with_a_space_instead_of_a_t(self):
        doc = parse("a = 1979-05-27 07:32:00\n")
        self.assertEqual(doc["a"], datetime.datetime(1979, 5, 27, 7, 32))

    def test_windows_line_endings(self):
        doc = parse("a = 1\r\nb = 2\r\n[c]\r\nd = [1,\r\n 2]\r\n")
        self.assertEqual(doc, {"a": 1, "b": 2, "c": {"d": [1, 2]}})

    def test_dates_and_times(self):
        doc = parse("d = 2026-12-26\nt = 07:32:00\ndt = 2026-12-26T07:32:00Z\n")
        self.assertEqual(doc["d"], datetime.date(2026, 12, 26))
        self.assertEqual(doc["t"], datetime.time(7, 32))
        self.assertEqual(doc["dt"], datetime.datetime(2026, 12, 26, 7, 32, tzinfo=datetime.timezone.utc))


class TestStrings(unittest.TestCase):
    def test_basic_escapes(self):
        doc = parse('a = "tab:\\there"\nb = "quote: \\" and backslash: \\\\"\n')
        self.assertEqual(doc["a"], "tab:\there")
        self.assertEqual(doc["b"], 'quote: " and backslash: \\')

    def test_unicode_escapes(self):
        self.assertEqual(parse('a = "caf\\u00e9"')["a"], "café")

    def test_literal_strings_do_not_escape(self):
        self.assertEqual(parse(r"a = 'C:\Users\no\escapes'")["a"], r"C:\Users\no\escapes")

    def test_multiline_basic(self):
        doc = parse('a = """\nline one\nline two"""\n')
        self.assertEqual(doc["a"], "line one\nline two")

    def test_multiline_literal(self):
        doc = parse("a = '''\nraw \\n stays\n'''\n")
        self.assertEqual(doc["a"], "raw \\n stays\n")

    def test_multiline_line_continuation(self):
        # A backslash at the end of the line joins the next one, dropping the
        # newline and the indentation. Real pyproject.toml files rely on this.
        doc = parse('a = """\none \\\n     two \\\n     three"""\n')
        self.assertEqual(doc["a"], "one two three")

    def test_empty_string(self):
        self.assertEqual(parse('a = ""')["a"], "")


class TestKeysAndTables(unittest.TestCase):
    def test_dotted_keys_make_nested_dicts(self):
        self.assertEqual(parse("a.b.c = 1"), {"a": {"b": {"c": 1}}})

    def test_quoted_keys(self):
        self.assertEqual(parse('"a b" = 1'), {"a b": 1})
        self.assertEqual(parse("'x.y' = 1"), {"x.y": 1})

    def test_tables(self):
        doc = parse("[server]\nhost = 'x'\n[server.tls]\nenabled = true\n")
        self.assertEqual(doc, {"server": {"host": "x", "tls": {"enabled": True}}})

    def test_dotted_key_inside_a_table(self):
        doc = parse("[s]\nlimits.max = 10\nlimits.window = 60\n")
        self.assertEqual(doc["s"]["limits"], {"max": 10, "window": 60})

    def test_arrays_of_tables(self):
        doc = parse('[[items]]\nname = "one"\n[[items]]\nname = "two"\n')
        self.assertEqual(doc["items"], [{"name": "one"}, {"name": "two"}])

    def test_table_after_an_array_of_tables_lands_in_the_last_one(self):
        doc = parse('[[a]]\nx = 1\n[a.sub]\ny = 2\n')
        self.assertEqual(doc["a"], [{"x": 1, "sub": {"y": 2}}])

    def test_comments_and_blank_lines(self):
        doc = parse("# leading\na = 1  # trailing\n\n# another\nb = 2\n")
        self.assertEqual(doc, {"a": 1, "b": 2})


class TestArraysAndInlineTables(unittest.TestCase):
    def test_arrays(self):
        self.assertEqual(parse("a = []")["a"], [])
        self.assertEqual(parse("a = [1, 2, 3]")["a"], [1, 2, 3])
        self.assertEqual(parse("a = [[1, 2], [3]]")["a"], [[1, 2], [3]])
        self.assertEqual(parse('a = ["x", 1, true]')["a"], ["x", 1, True])

    def test_multiline_arrays_with_comments_and_trailing_comma(self):
        doc = parse("a = [\n  1,  # one\n  2,\n]\n")
        self.assertEqual(doc["a"], [1, 2])

    def test_inline_tables(self):
        self.assertEqual(parse("a = {}")["a"], {})
        self.assertEqual(parse("a = {x = 1, y = 2}")["a"], {"x": 1, "y": 2})
        self.assertEqual(parse("a = {b.c = 1}")["a"], {"b": {"c": 1}})


class TestErrors(unittest.TestCase):
    def assertError(self, text, fragment):
        with self.assertRaises(TomlError) as ctx:
            parse(text)
        self.assertIn(fragment, str(ctx.exception))

    def test_duplicate_key(self):
        self.assertError("a = 1\na = 2\n", "duplicate key 'a'")

    def test_duplicate_table(self):
        self.assertError("[t]\n[t]\n", "defined twice")

    def test_table_where_a_value_is(self):
        self.assertError("a = 1\n[a]\n", "is a value, not a table")

    def test_table_and_array_of_tables_conflict(self):
        self.assertError("[[a]]\n[a]\n", "array of tables")

    def test_unterminated_string(self):
        self.assertError('a = "no end\n', "unterminated string")

    def test_unterminated_multiline_string(self):
        self.assertError('a = """no end\n', "unterminated string")

    def test_bad_escape(self):
        self.assertError('a = "bad \\q"', "unknown escape")

    def test_leading_zero(self):
        self.assertError("a = 01\n", "leading zero")

    def test_missing_value(self):
        self.assertError("a =\n", "expected a value")

    def test_invalid_date(self):
        self.assertError("a = 2026-13-45\n", "not a valid date")

    def test_unterminated_array(self):
        self.assertError("a = [1, 2\n", "expected ',' or ']'")

    def test_unterminated_inline_table(self):
        self.assertError("a = {x = 1\n", "expected ',' or '}'")

    def test_junk_after_a_value(self):
        self.assertError("a = 1 b = 2\n", "unexpected")

    def test_missing_equals(self):
        self.assertError("a 1\n", "expected '='")

    def test_errors_carry_the_line_number(self):
        self.assertError("a = 1\nb = 2\nc = 3\nd = [\n", "line 5")


class TestWholeDocument(unittest.TestCase):
    SAMPLE = """
title = "mini-toml"
enabled = true
answer = 42
tags = ["a", "b"]

[server]
host = "127.0.0.1"
port = 8080

[server.tls]
enabled = false

[[items]]
name = "one"

[[items]]
name = "two"
"""

    def test_sample(self):
        doc = parse(self.SAMPLE)
        self.assertEqual(doc["title"], "mini-toml")
        self.assertTrue(doc["enabled"])
        self.assertEqual(doc["answer"], 42)
        self.assertEqual(doc["tags"], ["a", "b"])
        self.assertEqual(doc["server"]["host"], "127.0.0.1")
        self.assertEqual(doc["server"]["port"], 8080)
        self.assertFalse(doc["server"]["tls"]["enabled"])
        self.assertEqual([item["name"] for item in doc["items"]], ["one", "two"])

    def test_empty_document(self):
        self.assertEqual(parse(""), {})
        self.assertEqual(parse("# only a comment\n"), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
