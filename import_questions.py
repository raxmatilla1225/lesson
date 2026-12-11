"""Convert the supplied question files to the JSON format used by the bot."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pdfplumber
from docx import Document


QUESTION_RE = re.compile(r"^#\s*(?:\d+\.\s*)?(?P<text>.+)$")
LABELED_OPTION_RE = re.compile(r"^(?P<mark>\+)?[A-D][.)]\s*(?P<text>.+)$")
MARKED_OPTION_RE = re.compile(r"^(?P<mark>[+\u2014\ufffd-])\s*(?P<text>.+)$")


def clean_text(value: str) -> str:
    value = (
        value.replace("\u00a0", " ")
        .replace("\ufffd", "'")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
    )
    return re.sub(r"\s+", " ", value).strip()


def parse_lines(
    lines: list[str],
    labeled_options: bool,
    allow_indented_unmarked_options: bool = False,
) -> list[dict]:
    option_re = LABELED_OPTION_RE if labeled_options else MARKED_OPTION_RE
    blocks: list[dict] = []
    current: dict | None = None

    for raw_line in lines:
        # Keep the leading replacement-character marker from the DOCX until
        # option detection; clean_text turns that character into an apostrophe.
        had_leading_whitespace = bool(raw_line and raw_line[0].isspace())
        line = re.sub(r"\s+", " ", raw_line.replace("\u00a0", " ")).strip()
        if not line:
            continue
        question_match = QUESTION_RE.match(line)
        if question_match:
            if current is not None:
                blocks.append(current)
            current = {"text": question_match.group("text"), "options": []}
            continue
        if current is None:
            continue

        option_match = option_re.match(line)
        if option_match:
            current["options"].append(
                {
                    "text": clean_text(option_match.group("text")),
                    "correct": option_match.group("mark") == "+",
                }
            )
        elif (
            allow_indented_unmarked_options
            and current["options"]
            and had_leading_whitespace
        ):
            # A few DOCX options are indented but have no dash marker. They
            # are still separate answer choices, not wrapped text.
            current["options"].append(
                {"text": clean_text(line), "correct": False}
            )
        elif not current["options"]:
            # PDF pages can wrap a question stem before the first option.
            current["text"] = clean_text(current["text"] + " " + line)
        else:
            # Keep wrapped option text intact if a source line is split.
            current["options"][-1]["text"] = clean_text(
                current["options"][-1]["text"] + " " + line
            )

    if current is not None:
        blocks.append(current)
    return blocks


def normalize_blocks(blocks: list[dict], source: str) -> list[dict]:
    result: list[dict] = []
    for number, block in enumerate(blocks, start=1):
        options = block["options"]
        if len(options) < 2:
            raise ValueError(
                f"{source}: question {number} has only {len(options)} options"
            )
        correct_ids = [i for i, option in enumerate(options) if option["correct"]]
        result.append(
            {
                "text": clean_text(block["text"]),
                "options": [option["text"] for option in options],
                "correct_option_ids": correct_ids,
            }
        )
    return result


def parse_docx(path: Path) -> list[dict]:
    lines = [paragraph.text for paragraph in Document(path).paragraphs]
    questions = normalize_blocks(
        parse_lines(
            lines,
            labeled_options=False,
            allow_indented_unmarked_options=True,
        ),
        str(path),
    )
    # Question 85 in the supplied DOCX has no '+' marker. The definition of
    # emphysema identifies its first option as the correct answer.
    for question in questions:
        if question["text"].startswith("O'pka emfizemasi deb nimaga aytiladi?"):
            question["correct_option_ids"] = [0]
    return questions


def parse_pdf(path: Path) -> list[dict]:
    lines: list[str] = []
    with pdfplumber.open(path) as document:
        for page in document.pages:
            lines.extend((page.extract_text() or "").splitlines())
    return normalize_blocks(parse_lines(lines, labeled_options=True), str(path))


def parse_txt(path: Path) -> list[dict]:
    lines = path.read_bytes().decode("cp1251").splitlines()
    return normalize_blocks(parse_lines(lines, labeled_options=False), str(path))


def write_questions(questions: list[dict], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(questions, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--terapiya", type=Path, required=True)
    parser.add_argument("--gistologiya", type=Path, required=True)
    parser.add_argument("--jsst", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("questions"))
    args = parser.parse_args()

    datasets = {
        "terapiya.json": parse_docx(args.terapiya),
        "gistologiya.json": parse_pdf(args.gistologiya),
        "jsst.json": parse_txt(args.jsst),
    }
    for filename, questions in datasets.items():
        write_questions(questions, args.output_dir / filename)
        keyed = sum(bool(question["correct_option_ids"]) for question in questions)
        print(f"{filename}: {len(questions)} questions, {keyed} with answer keys")


if __name__ == "__main__":
    main()
