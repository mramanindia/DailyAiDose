"""The Friday puzzle: a weekly scenario posted to the team channel.

Every Friday at 2 PM IST one scenario from the hand-written bank in
data/puzzles.json goes out, with three questions of rising difficulty:

  warm-up    anyone can get it, so quieter people have a way in
  main       the actual puzzle
  wildcard   no right answer, so the thread stays alive after it is solved

People answer in the message thread. On Monday the answers are posted as a
reply in that same thread, which also pings everyone who had a go.

No AI is involved. Every puzzle in the bank has been solved by hand, because
a broken puzzle in front of the whole company kills the habit. Puzzles are
used in bank order, so new ones are added at the end, and once every puzzle
has run the oldest one comes round again.

What has been posted lives in data/puzzle_state.json, which the workflow
commits back so the next run knows which puzzle is next and which message
to reveal the answers under.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

BANK_PATH = Path("data/puzzles.json")
STATE_PATH = Path("data/puzzle_state.json")

FOOTER = "*Automated weekly puzzle from Agent DailyAiDose, managed by Aman*"

# The channel spans India, the UK and the US, so the openers stay away from
# anything that only makes sense in one timezone. One is picked per puzzle
# number so consecutive Fridays never open the same way.
OPENERS = [
    "🎉 The week is nearly done. Time to switch your brain to puzzle mode!",
    "🧠 Friday brain workout time. No laptops were harmed in the making of this puzzle.",
    "☕ Grab a chai, a coffee or a suspiciously large snack. It's puzzle time!",
    "🚀 You survived the week. Here's your reward: a fresh mystery to crack.",
    "🕵️ Detectives, assemble! A new case has landed on the desk.",
    "🔥 Last stretch of the week. Let's see who still has brain cells left!",
]

SECTION_LABELS = {
    "warmup": "🟢 **Warm-up**",
    "main": "🔥 **Main event**",
    "wildcard": "🎲 **Wildcard** (no wrong answers!)",
}
REVEAL_LABELS = {
    "warmup": "🟢 **Warm-up**",
    "main": "🔥 **Main event**",
    "wildcard": "🎲 **Wildcard**",
}
SECTIONS = ("warmup", "main", "wildcard")

# Line holding a single non-breaking space: ClickUp markdown collapses blank
# lines, and this keeps a visible gap between the story and the questions.
SPACER = " "


@dataclass
class Puzzle:
    id: str
    emoji: str
    title: str
    story: str
    questions: dict  # section -> {"q": ..., "a": ...}


def load_bank(bank_path: Path = BANK_PATH) -> list[Puzzle]:
    data = json.loads(bank_path.read_text(encoding="utf-8"))
    return [
        Puzzle(
            id=str(entry["id"]),
            emoji=str(entry.get("emoji", "🧩")),
            title=str(entry["title"]),
            story=str(entry["story"]),
            questions={section: entry[section] for section in SECTIONS},
        )
        for entry in data["puzzles"]
    ]


def load_state(state_path: Path = STATE_PATH) -> dict:
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"posted": []}
    if not isinstance(data, dict) or not isinstance(data.get("posted"), list):
        return {"posted": []}
    return data


def save_state(state: dict, state_path: Path = STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def next_puzzle(bank: list[Puzzle], state: dict) -> Puzzle:
    """The first puzzle never posted, else the one posted longest ago."""
    last_posted: dict[str, int] = {}
    for index, entry in enumerate(state.get("posted", [])):
        last_posted[str(entry.get("id"))] = index
    unused = [p for p in bank if p.id not in last_posted]
    if unused:
        return unused[0]
    return min(bank, key=lambda p: last_posted[p.id])


def puzzle_number(state: dict) -> int:
    """The running number of the next puzzle: #1, #2, ..."""
    return len(state.get("posted", [])) + 1


def format_puzzle(puzzle: Puzzle, number: int) -> str:
    opener = OPENERS[(number - 1) % len(OPENERS)]
    questions = "\n\n".join(
        f"{SECTION_LABELS[s]}: {puzzle.questions[s]['q']}" for s in SECTIONS
    )
    instructions = "\n".join(
        [
            "💬 **Drop your answers in the thread** 👇 (number them 1, 2, 3)",
            "🙈 No peeking at other replies until you've had a go!",
            "🏆 Answers land in this thread on Monday at 10 AM IST.",
        ]
    )
    sections = [
        f"## 🧩 Friday Puzzle #{number}: {puzzle.emoji} {puzzle.title}\n\n{opener}",
        puzzle.story,
        questions,
        instructions,
        FOOTER,
    ]
    return f"\n\n{SPACER}\n\n".join(sections)


def format_reveal(puzzle: Puzzle, number: int) -> str:
    answers = "\n\n".join(
        f"{REVEAL_LABELS[s]}: {puzzle.questions[s]['a']}" for s in SECTIONS
    )
    return "\n\n".join(
        [
            f"## 🔓 Puzzle #{number} answers are in!",
            answers,
            "👏 Thanks to everyone who had a go! How did you do? "
            "The next puzzle drops Friday at 2 PM IST. 🧩",
        ]
    )


def pending_reveal(state: dict) -> Optional[dict]:
    """The latest posted puzzle, if its answers have not gone out yet."""
    posted = state.get("posted", [])
    if not posted or posted[-1].get("revealed"):
        return None
    return posted[-1]


def find(bank: list[Puzzle], puzzle_id: str) -> Optional[Puzzle]:
    return next((p for p in bank if p.id == puzzle_id), None)
