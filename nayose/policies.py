"""The policies and claims of a record, as the page shows them ([gui] of config.toml says which columns, and how).

They are a context of their own (docs/domain.md): they are read from the file that the record came from, when the page
shows the record. No key, score or rule reads them, and tests/standards/test_code.py holds the SQL to that.
"""

import itertools
import typing
from collections import Counter
from pathlib import Path

import duckdb
import pyarrow.parquet as pq

from nayose import method
from nayose.engines import dicts
from nayose.method import InputError

Json = dict[str, typing.Any]


def columns_read() -> list[str]:
    """Return the columns that hold a record's policies ([gui] policies)."""
    return [c for row in method.config()["gui"]["policies"] for c in [*row["columns"], *row.get("under", [])]]


def of_records(given: list[str], records: list[str]) -> Json:
    """Return each record's rows of policies (view_of), from the first file that holds the record: an update leaves
    out a record that the run holds already. O(F) for F files, each of which is searched for the records alone."""
    id_column = method.config()["input"]["id"]
    found: Json = {}
    with duckdb.connect() as con:
        for file in given:
            if not Path(file).is_file():
                raise InputError(f"{file} isn't there any more", fix="choose the file of the records again")
            held = pq.read_schema(file).names
            columns = [column for column in columns_read() if column in held]
            if id_column not in held or not columns:
                raise InputError(f"{file} holds no policies", fix=f"give a file with {', '.join(columns_read())}")
            wanted = [record for record in records if record not in found]
            rows = "FROM read_parquet($file, file_row_number = true) WHERE"
            # the rows' places first, from the IDs alone: DuckDB then skips the long lists of every other record
            places = f"SELECT file_row_number {rows} {id_column}::VARCHAR IN (SELECT UNNEST($wanted))"
            page = f"SELECT {id_column}, {', '.join(columns)} {rows} file_row_number IN ({places})"
            for row in dicts(con, page, dict(file=file, wanted=wanted)) if wanted else []:
                found[str(row[id_column])] = row
    return view_of(found)


def view_of(found: Json) -> Json:
    """Return, for each record, a row per kind of [gui] policies: its values, at most policies_shown, and how many more.

    With mark_shared, a value that several of the records hold comes first and says so: it must never hide among the
    others.
    """
    config = method.config()  # read once: a record can hold thousands of policies
    view: Json = {record: [] for record in found}
    shown = int(config["gui"]["policies_shown"])
    for kind in config["gui"]["policies"]:
        values = {record: values_of_kind(kind, row, config) for record, row in found.items()}
        holders = Counter(text for held in values.values() for text in held if text and kind.get("mark_shared"))
        for record, held in values.items():
            first = sorted(held, key=lambda text: holders[text] < 2)
            rows = [dict(text=text, under=cut(held[text], shown), shared=holders[text] > 1) for text in first[:shown]]
            view[record].append(
                dict(title=kind["title"], note=kind.get("note", ""), values=rows, more=max(len(held) - shown, 0))
            )
    return view


def cut(texts: list[str], most: int) -> list[str]:
    """Return the first texts of a list, and how many more it has."""
    return texts if len(texts) <= most else [*texts[:most], f"and {len(texts) - most} more"]


def values_of_kind(kind: Json, record: Json, config: Json) -> dict[str, list[str]]:
    """Return a record's different values of one kind of [gui] policies, each with what stands under it."""
    below, newest = kind.get("under", []), kind.get("newest")
    lists = [value if isinstance(value, list) else [value] for value in map(record.get, [*kind["columns"], *below])]
    items = [dict(zip([*kind["columns"], *below], side, strict=True)) for side in itertools.zip_longest(*lists)]
    if newest:
        items.sort(key=lambda item: str(item[newest] or ""), reverse=True)
    values: dict[str, dict[str, None]] = {}  # each value once, in order, and what stands under it alike
    for item in items:
        text, under = text_of(item, kind["columns"], " ", config), text_of(item, below, " – ", config)
        values.setdefault(text, {})[under] = None
    held = {text: [under for under in unders if under] for text, unders in values.items()}
    return {text: unders for text, unders in held.items() if text or unders}


def text_of(item: Json, columns: list[str], between: str, config: Json) -> str:
    """Return an item's values side by side: a code in words where [gui.words] knows it, a date without its midnight,
    and a gap where a value is missing, so that a policy without an end reads as a start and a dash."""
    nulls, words = config["input"]["nulls"], config["gui"]["words"]
    given = [str("" if item[column] is None else item[column]).strip().removesuffix(" 00:00:00") for column in columns]
    texts = ["" if x in nulls else words.get(column, {}).get(x, x) for column, x in zip(columns, given, strict=True)]
    return between.join(texts).strip() if any(texts) else ""
