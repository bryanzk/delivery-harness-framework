"""The English specification is a line-by-line translation of the Chinese one.

The Chinese file is the authority. These tests fail when the two files stop
matching in structure, and when the English text breaks the writing rules it
follows (ASD-STE100: short sentences, no Chinese text outside literals).
"""
from __future__ import annotations

import re
import unittest

from _support import ROOT

SOURCE = ROOT / "docs" / "dhf-spec.md"
TRANSLATION = ROOT / "docs" / "dhf-spec.en.md"
MAX_WORDS = 25

HAN = re.compile(r"[㐀-鿿]")
CODE_SPAN = re.compile(r"`[^`]*`")
NUMBER_PREFIX = re.compile(r"^(#+ )(\d+\.|I-\d+)")
FIX = (
    "docs/dhf-spec.md is the authority. Make the same change on the same line of "
    "docs/dhf-spec.en.md: one line there translates one line here."
)


def lines(path):
    return path.read_text(encoding="utf-8").split("\n")


def kind(line):
    """The structure of one Markdown line, without its text."""
    if not line.strip():
        return "blank"
    heading = re.match(r"^(#+) ", line)
    if heading:
        number = NUMBER_PREFIX.match(line)
        return f"heading {len(heading.group(1))} {number.group(2) if number else ''}".strip()
    if line.startswith("|"):
        cells = line.strip().strip("|").split("|")
        divider = all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells)
        return f"table {'divider' if divider else 'row'} {len(cells)}"
    if line.startswith("- "):
        return "bullet"
    numbered = re.match(r"^(\d+)\. ", line)
    if numbered:
        return f"numbered {numbered.group(1)}"
    return "text"


def sentences(line):
    """Split one line of the translation into sentences, table cell by table cell."""
    text = re.sub(r"^(#+ |- |\d+\. )", "", line)
    parts = []
    for cell in text.split("|"):
        parts += re.split(r"(?<=[.?!])\s+", cell.strip())
    return [part for part in parts if part.strip()]


def word_count(sentence):
    return len([word for word in CODE_SPAN.sub("CODE", sentence).split() if re.search(r"\w", word)])


class SpecTranslationTest(unittest.TestCase):
    def test_translation_has_the_same_structure_line_by_line(self):
        source, translation = lines(SOURCE), lines(TRANSLATION)
        self.assertEqual(
            len(translation), len(source),
            f"docs/dhf-spec.en.md has {len(translation)} lines and docs/dhf-spec.md has {len(source)}. {FIX}",
        )
        different = [
            f"line {number}: source is '{kind(a)}', translation is '{kind(b)}'"
            for number, (a, b) in enumerate(zip(source, translation), 1)
            if kind(a) != kind(b)
        ]
        self.assertEqual(different, [], f"{FIX} Lines that differ: " + "; ".join(different))

    def test_translation_keeps_every_literal_of_the_source_line(self):
        """A literal is a code span with no Chinese text: a path, a command, a field name."""
        missing = []
        for number, (a, b) in enumerate(zip(lines(SOURCE), lines(TRANSLATION)), 1):
            for span in CODE_SPAN.findall(a):
                if not HAN.search(span) and span not in b:
                    missing.append(f"line {number}: {span}")
        self.assertEqual(missing, [], f"{FIX} Literals not in the translated line: " + "; ".join(missing))

    def test_translation_has_chinese_text_only_inside_literals(self):
        hits = [
            f"line {number}"
            for number, line in enumerate(lines(TRANSLATION), 1)
            if HAN.search(CODE_SPAN.sub("", line))
        ]
        self.assertEqual(hits, [], "translate these lines of docs/dhf-spec.en.md into English: " + ", ".join(hits))

    def test_translation_sentences_are_short(self):
        long = []
        for number, line in enumerate(lines(TRANSLATION), 1):
            for sentence in sentences(line):
                count = word_count(sentence)
                if count > MAX_WORDS:
                    long.append(f"line {number} ({count} words): {sentence[:60]}...")
        self.assertEqual(
            long, [],
            f"a sentence in docs/dhf-spec.en.md has at most {MAX_WORDS} words; split these: " + "; ".join(long),
        )


if __name__ == "__main__":
    unittest.main()
