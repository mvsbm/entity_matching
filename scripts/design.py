"""Write nayose's design document for one setup from docs/architecture.template.md.

    .venv/bin/python scripts/design.py bigquery     writes docs/architecture.md, the document of the setup in use
    .venv/bin/python scripts/design.py local        writes docs/architecture-local.md, and so on for each setup

The template holds the text of every setup. Text that only some setups have stands in a block between two marks. In
the Markdown, the marks are `<!-- only: jenkins -->` and `<!-- /only -->`. Inside a Mermaid diagram, they are
`%% only: pc` and `%% /only`, which Mermaid reads as comments, so the template still draws. Both marks can also stand
within one line, around a part of it. A setup keeps a block when it has one of the tags that the block names, and
blocks can nest. The text outside every block belongs to every setup. Only the document of the setup in use is
tracked, and git ignores the others.
"""

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "docs" / "architecture.template.md"
SETUPS = {  # each setup: its tags, its name in the documents, and whether it is in use
    "local": ({"local", "pc"}, "local only", "planned"),
    "bigquery": ({"bigquery", "console"}, "BigQuery only", "in use"),
    "local-bigquery-jenkins": ({"pc", "bigquery", "jenkins"}, "local and BigQuery with Jenkins", "planned"),
    "local-bigquery-dataform-jenkins": (
        {"pc", "bigquery", "jenkins", "dataform"},
        "local, BigQuery and Dataform with Jenkins",
        "planned",
    ),
}
TODAY = "bigquery"  # the setup in use, whose document is docs/architecture.md
MARK = re.compile(r"^(?:<!--|%%) (/?)only(?:: ([\w ]+?))?(?: -->)?$")
INLINE = re.compile(r"<!-- only: ([\w ]+?) -->(.*?)<!-- /only -->")  # a block within one line, as in a table's cell
SETUP_LINE = "<!-- the setup -->"  # the template's line that says which setup a document is for


def path_of(setup: str) -> Path:
    """Return where the document of a setup is written."""
    return ROOT / "docs" / ("architecture.md" if setup == TODAY else f"architecture-{setup}.md")


def shown(tags: set[str], line: str) -> str:
    """Return a line of the template with each block within it kept or left out, as the setup's tags say."""
    return INLINE.sub(lambda block: block[2] if tags & set(block[1].split()) else "", line)


def follow(blocks: list[set[str]], mark: re.Match[str], where: str) -> None:
    """Open the block that a mark opens, or close the block that it closes, in the list of open blocks."""
    if mark[1] and blocks:
        blocks.pop()
    elif not mark[1] and mark[2]:
        blocks.append(set(mark[2].split()))
    else:
        raise ValueError(f"{where}: a block's mark without its pair: {mark[0]}")


def kept_lines(tags: set[str]) -> list[str]:
    """Return the template's lines that a setup with these tags keeps, without the marks of the blocks and without the
    first line, which is the template's own note."""
    kept: list[str] = []
    blocks: list[set[str]] = []  # the tags of each block the line is in
    for number, whole in enumerate(TEMPLATE.read_text(encoding="utf-8").split("\n")[1:], 2):
        line = shown(tags, whole)
        if mark := MARK.match(line.strip()):
            follow(blocks, mark, f"{TEMPLATE.name}:{number}")
        elif all(tags & block for block in blocks):
            kept.append(line)
    if blocks:
        raise ValueError(f"{TEMPLATE.name}: a block is never closed")
    return kept


def page(setup: str) -> str:
    """Return the design document of a setup: the template's lines that the setup keeps, with the setup named where
    the template says."""
    tags, name, status = SETUPS[setup]
    others = [f"`{other}`" for other in SETUPS if other != setup]
    state = "is in use today" if status == "in use" else "is planned and not set up yet"
    header = (
        f"This document describes the setup **{name}** (`{setup}`), which {state}. nayose has three other setups:"
        f" {', '.join(others[:-1])} and {others[-1]}. All four documents come from one template,"
        " [architecture.template.md](architecture.template.md). To change this document, edit the template and then"
        f" execute `python scripts/design.py {setup}`."
    )
    return "\n".join(kept_lines(tags)).replace(SETUP_LINE, header)


def main() -> None:
    """Write the document of the setup the command line names."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("setup", choices=SETUPS)
    setup = parser.parse_args().setup
    path_of(setup).write_text(page(setup), encoding="utf-8", newline="\n")
    print(path_of(setup).relative_to(ROOT))


if __name__ == "__main__":
    main()
