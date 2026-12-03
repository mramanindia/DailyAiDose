"""Post the Friday puzzle, or reveal last Friday's answers in its thread.

    uv run python scripts/post_friday_puzzle.py post      # Friday, 2 PM IST
    uv run python scripts/post_friday_puzzle.py reveal    # Monday, 10 AM IST

Add --dry-run to print the message instead of sending it (state is left
untouched). Both modes are safe to rerun: a second "post" on the same day
and a second "reveal" for the same puzzle do nothing.

Required environment variables (same as the daily digest):
    CLICKUP_API_TOKEN, CLICKUP_WORKSPACE_ID, CLICKUP_CHANNEL_ID
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import friday_puzzle as fp  # noqa: E402
from src.services import clickup_chat  # noqa: E402


def post(dry_run: bool) -> int:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    bank = fp.load_bank()
    state = fp.load_state()

    posted = state["posted"]
    if posted and posted[-1].get("date") == today:
        print(f"Puzzle #{len(posted)} already posted today; nothing to do.")
        return 0

    puzzle = fp.next_puzzle(bank, state)
    number = fp.puzzle_number(state)
    content = fp.format_puzzle(puzzle, number)

    if dry_run:
        print(content)
        return 0

    target = clickup_chat.target_from_env()
    if target is None:
        return 0

    body = clickup_chat.send_message(target, content, "puzzle")
    if body is None:
        return 1

    message_id = clickup_chat.message_id(body)
    if message_id is None:
        print("No message id in the response; Monday's answers will post to the channel.")
    posted.append(
        {
            "number": number,
            "id": puzzle.id,
            "date": today,
            "message_id": message_id,
            "revealed": False,
        }
    )
    fp.save_state(state)
    print(f"Posted puzzle #{number}: {puzzle.title}")
    return 0


def reveal(dry_run: bool) -> int:
    bank = fp.load_bank()
    state = fp.load_state()

    entry = fp.pending_reveal(state)
    if entry is None:
        print("No puzzle waiting for its answers; nothing to do.")
        return 0

    puzzle = fp.find(bank, str(entry.get("id")))
    if puzzle is None:
        print(f"Puzzle {entry.get('id')!r} is no longer in the bank; skipping.")
        return 1

    content = fp.format_reveal(puzzle, int(entry.get("number") or len(state["posted"])))
    if dry_run:
        print(content)
        return 0

    target = clickup_chat.target_from_env()
    if target is None:
        return 0

    # The reply lands under the puzzle, where the guesses are, and notifies
    # everyone who answered. Without a message id the answers still go out,
    # just as a normal channel message.
    if entry.get("message_id"):
        body = clickup_chat.send_reply(target, entry["message_id"], content, "answers")
    else:
        body = clickup_chat.send_message(target, content, "answers")
    if body is None:
        return 1

    entry["revealed"] = True
    fp.save_state(state)
    print(f"Revealed the answers to puzzle #{entry.get('number')}.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=["post", "reveal"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    return post(args.dry_run) if args.mode == "post" else reveal(args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
