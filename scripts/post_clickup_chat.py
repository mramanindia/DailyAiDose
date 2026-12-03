"""Post the latest daily summary to a ClickUp chat channel.

Reads the newest markdown file from data/summaries/, reformats it into a
compact chat-friendly message (no oversized headings, bold linked titles,
small footer), and sends it via the ClickUp API v3.

On a quiet day (no items, or a single item) the message says what was
scanned and stays short. Puzzles live in the Friday post only
(scripts/post_friday_puzzle.py).

Required environment variables:
    CLICKUP_API_TOKEN     Personal API token (Settings -> Apps -> API Token)
    CLICKUP_WORKSPACE_ID  Numeric workspace (team) id
    CLICKUP_CHANNEL_ID    Chat channel id
"""

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.services import clickup_chat  # noqa: E402

# ClickUp chat messages are capped well above this; stay conservative so the
# message stays readable in the chat pane.
MAX_CHARS = 30000

HEADER_TITLE = "DailyAiDose for Unloq"
FOOTER = "*This is an automated message from Agent DailyAiDose managed by Aman*"

# Markdown collapses consecutive blank lines, so use a line holding a single
# non-breaking space to force an extra visual gap between stories.
SPACER = "\u00a0"

# Source lines rendered by the compact digest start with the source type.
_SOURCE_LINE_RE = re.compile(
    r"^(?P<type>rss|hackernews|reddit|github|twitter|telegram|gdelt|"
    r"google_news|openbb|ossinsight|events)(?P<rest>( · .*)?)$"
)
_ITEM_HEADING_RE = re.compile(
    r"^##\s+\[(?P<title>.+?)\]\((?P<url>\S+?)\)(\s+⭐️?\s*(?P<score>[\d.?]+)/10)?\s*$"
)
_STATS_RE = re.compile(r"^>\s*From (?P<total>\d+) items?, (?P<selected>\d+)\b.*")
# The empty digest reports only a scanned count, with nothing selected.
_EMPTY_STATS_RE = re.compile(r"^>\s*(?:Analyzed|Scanned) (?P<total>\d+) items?\b.*")
# Category section headers emitted by the compact digest ("### 📅 Events").
_GROUP_HEADING_RE = re.compile(r"^###\s+(?P<name>.+?)\s*$")

# Friendly names for source types shown in the small info line. "rss" is
# dropped entirely — the feed name that follows it is enough.
_SOURCE_TYPE_LABELS = {
    "rss": None,
    "hackernews": "Hacker News",
    "reddit": None,  # the r/subreddit token that follows is enough
    "github": "GitHub",
    "google_news": "Google News",
    "twitter": "X",
    "telegram": "Telegram",
    "gdelt": "GDELT",
    "openbb": "OpenBB",
    "ossinsight": "OSS Insight",
    "events": None,  # the site domain that follows it is enough
}


def latest_summary(summaries_dir: Path) -> Path | None:
    files = sorted(summaries_dir.glob("horizon-*-en.md"))
    return files[-1] if files else None


def truncate_markdown(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, limit)
    return text[: cut if cut > 0 else limit] + "\n\n_…truncated_"


def _pretty_source(line: str) -> str:
    """Condense a digest source line for the small info row.

    "rss · Simon Willison · Jul 15, 23:59"  ->  "Simon Willison · Jul 15, 23:59"
    "hackernews · someone · Jul 15, 18:12"  ->  "Hacker News · Jul 15, 18:12"
    """
    tokens = line.split(" · ")
    source_type = tokens[0]
    rest = tokens[1:]
    label = _SOURCE_TYPE_LABELS.get(source_type, source_type)
    if label == "Hacker News" and len(rest) >= 2:
        rest = rest[1:]  # drop the submitter username, keep date + discussion
    if label:
        rest = [label] + rest
    return " · ".join(rest) if rest else line


def _render_text_chart(items: list[dict]) -> str:
    """Render a per-category overview as an aligned text bar chart.

    ClickUp chat does not fetch external images, so the "chart" is a fenced
    code block — monospace alignment is what makes the bars readable.

    Evals & Observability  ▇▇▇     1 pick   · avg 8.0/10
    Events & Conferences   ▇▇▇▇▇▇  2 picks  · avg 7.2/10
    """
    groups: dict[str, list[float | None]] = {}
    for item in items:
        if not item["group"]:
            return ""  # ungrouped digest: no overview
        score = item["score"]
        groups.setdefault(item["group"], []).append(
            float(score) if score and score != "?" else None
        )

    if len(groups) < 2:
        return ""  # a one-category chart says nothing

    label_width = max(len(g) for g in groups)
    bar_width = 3 * max(len(s) for s in groups.values())
    lines = []
    for group, scores in groups.items():
        bar = "▇" * (3 * len(scores))
        count = f"{len(scores)} pick" + ("s" if len(scores) > 1 else " ")
        known = [s for s in scores if s is not None]
        avg = f" · avg {sum(known) / len(known):.1f}/10" if known else ""
        lines.append(
            f"{group.ljust(label_width)}  {bar.ljust(bar_width)}  {count}{avg}"
        )
    return "```\n" + "\n".join(lines) + "\n```"


def _format_item(item: dict, label: str = "") -> str:
    """Render one story as a bold title line, a summary, and a link row."""
    score = f" \u00b7 {item['score']}/10" if item["score"] else ""
    tag = f" `{item['group']}`" if item["group"] else ""
    # Conferences/events are attendable and time-bound, so they carry a
    # calendar marker, the one deliberate emoji in the digest.
    marker = "\U0001f4c5 " if "event" in item["group"].lower() else ""
    lines = [f"**{label}{marker}{item['title']}**{score}{tag}"]
    if item["summary"]:
        lines.append(" ".join(item["summary"]))
    link_line = f"[Read more]({item['url']})"
    if item["source"]:
        link_line += f" \u00b7 *{item['source']}*"
    lines.append(link_line)
    return "\n".join(lines)


def _format_sparse_message(
    header: str,
    items: list[dict],
    total_fetched: int | None,
) -> str:
    """Build the message for a day with nothing, or one story, to report.

    The message says what was scanned and keeps any lone story. The digest
    stats line and the category chart are dropped: "1 pick from 294 items"
    undersells the one story that did make it.
    """
    scanned = (
        f"Scanned {total_fetched} items today"
        if total_fetched
        else "Scanned the feeds today"
    )
    if items:
        lead = f"{scanned} and found just one thing worth sharing."
    else:
        lead = f"{scanned} and found nothing worth sharing here."

    sections = [f"{header}\n\n{lead}"]
    sections.extend(_format_item(item) for item in items)
    sections.append(FOOTER)
    return f"\n\n{SPACER}\n\n".join(sections)


def format_chat_message(digest_md: str, date: str) -> str:
    """Convert the digest markdown into a simple, readable chat message.

    ## DailyAiDose for Unloq, 17 July 2026
    *5 picks from 323 items*
    [text bar chart of picks per category]

    **1. Title of the story** \u00b7 8.0/10 `Events & Conferences`
    One-sentence plain-language summary.
    [Read more](url) \u00b7 *Source \u00b7 date*

    ...

    *footer*

    Items are one flat score-sorted list; the category appears as an inline
    code tag at the end of the title line, not as section headers. Formatting
    is deliberately emoji-free (per user preference, 2026-08-12) with one
    exception: event/conference items carry a calendar marker so they stand
    out as attendable and time-bound.

    Fewer than two stories takes the sparse layout instead, which leads with
    the scan count.
    """
    header = f"## {HEADER_TITLE}, {date}"
    subtitle = ""
    total_fetched: int | None = None
    intro_lines: list[str] = []
    items: list[dict] = []
    current: dict | None = None
    current_group = ""

    for raw_line in digest_md.splitlines():
        line = raw_line.rstrip()

        if line.startswith("# ") or line == "---" or line.startswith("<a id="):
            continue

        stats = _STATS_RE.match(line)
        if stats:
            total_fetched = int(stats.group("total"))
            subtitle = (
                f"*{stats.group('selected')} picks from "
                f"{stats.group('total')} items*"
            )
            continue

        empty_stats = _EMPTY_STATS_RE.match(line)
        if empty_stats:
            total_fetched = int(empty_stats.group("total"))
            continue

        group = _GROUP_HEADING_RE.match(line)
        if group:
            current_group = group.group("name")
            continue

        heading = _ITEM_HEADING_RE.match(line)
        if heading:
            current = {
                "title": heading.group("title"),
                "url": heading.group("url"),
                "score": heading.group("score"),
                "summary": [],
                "source": "",
                "group": current_group,
            }
            items.append(current)
            continue

        if not line:
            continue

        source = _SOURCE_LINE_RE.match(line)
        if source and current is not None:
            current["source"] = _pretty_source(line)
            continue

        if current is not None:
            current["summary"].append(line)
        elif line.startswith("> "):
            intro_lines.append(line[2:])
        else:
            intro_lines.append(line)

    # A quiet day drops the digest's own intro prose, which is written for
    # whoever is tuning the pipeline rather than for the channel.
    if len(items) < 2:
        return _format_sparse_message(header, items, total_fetched)

    intro = [header]
    if subtitle:
        intro.append(subtitle)
    chart = _render_text_chart(items)
    if chart:
        intro.append(chart)
    intro.extend(intro_lines)

    # One flat list, best story first; the digest file groups items by
    # category section, so re-sort by score for the chat message.
    def sort_key(item: dict) -> float:
        try:
            return float(item["score"])
        except (TypeError, ValueError):
            return 0.0

    items.sort(key=sort_key, reverse=True)

    sections: list[str] = ["\n\n".join(intro)]
    sections.extend(
        _format_item(item, f"{i}. ") for i, item in enumerate(items, start=1)
    )
    sections.append(FOOTER)
    return f"\n\n{SPACER}\n\n".join(sections)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Post the latest daily summary to a ClickUp chat channel."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the message instead of posting it.",
    )
    args = parser.parse_args()

    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    date = f"{now.day} {now.strftime('%B %Y')}"  # e.g. "22 July 2026"

    summary_path = latest_summary(Path("data/summaries"))
    if summary_path is not None and today not in summary_path.name:
        # A run that fetched nothing writes no summary for today. Posting the
        # newest file on disk would replay an old digest under today's date.
        print(
            f"Newest summary {summary_path.name} is not today's; "
            "treating today as a quiet day."
        )
        summary_path = None

    digest_md = summary_path.read_text(encoding="utf-8") if summary_path else ""

    content = truncate_markdown(format_chat_message(digest_md, date), MAX_CHARS)

    if args.dry_run:
        print(content)
        return 0

    target = clickup_chat.target_from_env()
    if target is None:
        return 0
    if clickup_chat.send_message(target, content) is None:
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
