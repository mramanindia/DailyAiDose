import json
import re
from pathlib import Path

from src import friday_puzzle as fp


def _bank(*ids: str) -> list[fp.Puzzle]:
    return [
        fp.Puzzle(
            id=i,
            emoji="🧩",
            title=f"Title {i}",
            story=f"Story {i}",
            questions={
                s: {"q": f"{s} question {i}", "a": f"{s} answer {i}"}
                for s in fp.SECTIONS
            },
        )
        for i in ids
    ]


# ---- the shipped bank -------------------------------------------------------


def test_shipped_bank_is_complete_and_well_formed() -> None:
    raw = json.loads(fp.BANK_PATH.read_text(encoding="utf-8"))["puzzles"]
    bank = fp.load_bank()

    # Half a year of Fridays before anything repeats
    assert len(bank) >= 26
    ids = [p.id for p in bank]
    assert len(ids) == len(set(ids)), "duplicate puzzle ids"

    for entry, puzzle in zip(raw, bank):
        assert re.fullmatch(r"[a-z0-9-]+", puzzle.id), puzzle.id
        assert puzzle.title and puzzle.story and puzzle.emoji
        for section in fp.SECTIONS:
            assert set(entry[section]) == {"q", "a"}, (puzzle.id, section)
            assert entry[section]["q"].strip() and entry[section]["a"].strip()


def test_shipped_bank_has_no_em_dashes() -> None:
    text = fp.BANK_PATH.read_text(encoding="utf-8")
    assert "—" not in text


def test_shipped_bank_never_leaks_answers_into_the_post() -> None:
    for number, puzzle in enumerate(fp.load_bank(), start=1):
        msg = fp.format_puzzle(puzzle, number)
        for section in fp.SECTIONS:
            assert puzzle.questions[section]["a"] not in msg, puzzle.id


# ---- rotation ---------------------------------------------------------------


def test_puzzles_go_out_in_bank_order() -> None:
    bank = _bank("a", "b", "c")
    state = {"posted": [{"id": "a"}]}
    assert fp.next_puzzle(bank, state).id == "b"
    assert fp.next_puzzle(bank, {"posted": []}).id == "a"


def test_new_puzzles_added_later_are_used_before_any_repeat() -> None:
    bank = _bank("a", "b", "c")
    state = {"posted": [{"id": "a"}, {"id": "b"}]}
    assert fp.next_puzzle(bank + _bank("d"), state).id == "c"


def test_exhausted_bank_repeats_the_one_posted_longest_ago() -> None:
    bank = _bank("a", "b", "c")
    state = {"posted": [{"id": "b"}, {"id": "a"}, {"id": "c"}]}
    assert fp.next_puzzle(bank, state).id == "b"

    state["posted"].append({"id": "b"})
    assert fp.next_puzzle(bank, state).id == "a"


def test_puzzle_number_counts_every_post() -> None:
    assert fp.puzzle_number({"posted": []}) == 1
    assert fp.puzzle_number({"posted": [{}, {}, {}]}) == 4


# ---- state ------------------------------------------------------------------


def test_missing_or_corrupt_state_starts_fresh(tmp_path: Path) -> None:
    assert fp.load_state(tmp_path / "nope.json") == {"posted": []}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert fp.load_state(bad) == {"posted": []}


def test_state_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    state = {"posted": [{"id": "a", "number": 1, "revealed": False}]}
    fp.save_state(state, path)
    assert fp.load_state(path) == state


def test_pending_reveal_is_the_latest_unrevealed_post() -> None:
    assert fp.pending_reveal({"posted": []}) is None
    assert fp.pending_reveal({"posted": [{"id": "a", "revealed": True}]}) is None

    latest = {"id": "b", "revealed": False, "message_id": None}
    assert fp.pending_reveal({"posted": [{"id": "a", "revealed": True}, latest]}) is latest


# ---- message shape ----------------------------------------------------------


def test_puzzle_post_has_title_questions_and_thread_call_to_action() -> None:
    puzzle = _bank("a")[0]
    msg = fp.format_puzzle(puzzle, 7)

    assert msg.startswith("## 🧩 Friday Puzzle #7: 🧩 Title a")
    assert "Story a" in msg
    for section in fp.SECTIONS:
        assert puzzle.questions[section]["q"] in msg
        assert puzzle.questions[section]["a"] not in msg
    assert "thread" in msg
    assert "Monday at 10 AM IST" in msg
    assert msg.endswith(fp.FOOTER)


def test_openers_rotate_week_to_week() -> None:
    puzzle = _bank("a")[0]
    first = fp.format_puzzle(puzzle, 1).split("\n\n")[1]
    second = fp.format_puzzle(puzzle, 2).split("\n\n")[1]
    assert first != second


def test_reveal_carries_every_answer() -> None:
    puzzle = _bank("a")[0]
    msg = fp.format_reveal(puzzle, 3)

    assert msg.startswith("## 🔓 Puzzle #3 answers are in!")
    for section in fp.SECTIONS:
        assert puzzle.questions[section]["a"] in msg
    assert "—" not in msg
