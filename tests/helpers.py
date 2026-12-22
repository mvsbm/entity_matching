"""What several tests call: customers written by hand, stage 1 run on them, and a result held to the recorded one."""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import pandas as pd
import sqlglot
from sqlglot import exp

import nayose
from nayose import method
from nayose.engines import DuckDB

COLUMNS = method.config()["input"]["columns"]
RECORDED = Path(__file__).with_name("recorded.json")

# ---------- customers written by hand ----------


def customer(number: int, **columns: object) -> dict[str, object]:
    """Return an input row: the ID `number` in five digits, the columns given, and every other one empty."""
    return dict.fromkeys(COLUMNS) | {"CONT_ID": f"{number:05d}"} | columns


def write(path: Path, rows: list[dict[str, object]]) -> Path:
    """Write input rows as a Parquet file of text, and return its path."""
    pd.DataFrame(rows, columns=COLUMNS).astype("string").to_parquet(path, index=False)
    return path


def records_of(folder: Path, *batches: list[dict[str, object]]) -> DuckDB:
    """Run stage 1 on each batch of input rows in turn, and return the engine that holds the records."""
    engine = DuckDB()
    for rows in batches:
        nayose.records(engine, [write(folder / "batch.parquet", rows)])
    return engine


def fields_of(engine: DuckDB, *fields: str) -> dict[str, tuple[Any, ...]]:
    """Return these fields of every record, by its ID."""
    return {row[0]: row[1:] for row in engine.rows(f"SELECT id, {', '.join(fields)} FROM records")}


# ---------- a result held to the recorded one ----------


def check_recorded(name: str, got: object) -> None:
    """Check a result against the one recorded.json holds under `name`.

    One that moved is a change of results: say so in the pull request, and record it anew with the variable below
    set, in one process (no -n), as each test writes the whole file.
    """
    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
    if os.environ.get("NAYOSE_RECORD"):
        RECORDED.write_text(json.dumps(recorded | {name: got}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    assert got == recorded[name]


TABLES = {  # a run's tables as compared, on either engine: each one's rows in an order of their own
    "records": "SELECT * EXCEPT (batch, person_name__kana_fold_letters_lo, person_name__kana_fold_letters_hi) "
    "FROM records ORDER BY id",
    "model": "SELECT comparison, gamma, label, m, u, file_m, file_u, bits FROM model ORDER BY comparison, gamma",
    "fit": "SELECT probability, fit_records, records, prior_bits FROM fit",
    "scored": "SELECT * FROM scored ORDER BY id_l, id_r",
    "gated": "SELECT g, key, records, verdict FROM gated ORDER BY g, key",
    "placeholders": "SELECT * EXCEPT (batch) FROM placeholders ORDER BY field, value",
    "gold": "SELECT * FROM gold ORDER BY id",
}


def digest(frame: pd.DataFrame) -> str:
    """Return a table's row count and a hash of its rows in order, floats to 9 places: BigQuery's SUM has no order."""
    rounded = frame.apply(lambda column: column.round(9) if column.dtype.kind == "f" else column)
    text = rounded.to_csv(index=False, na_rep="", lineterminator="\n")
    return f"{len(frame)}:{short_hash(text)}"


def short_hash(text: str) -> str:
    """Return the first 16 hexadecimal digits of a text's SHA-256."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# ---------- what BigQuery refuses ----------

# GoogleSQL's reserved keywords: https://cloud.google.com/bigquery/docs/reference/standard-sql/lexical#reserved_keywords
RESERVED = """
    ALL AND ANY ARRAY AS ASC ASSERT_ROWS_MODIFIED AT BETWEEN BY CASE CAST COLLATE CONTAINS CREATE CROSS CUBE CURRENT
    DEFAULT DEFINE DESC DISTINCT ELSE END ENUM ESCAPE EXCEPT EXCLUDE EXISTS EXTRACT FALSE FETCH FOLLOWING FOR FROM
    FULL GRAPH_TABLE GROUP GROUPING GROUPS HASH HAVING IF IGNORE IN INNER INTERSECT INTERVAL INTO IS JOIN LATERAL LEFT
    LIKE LIMIT LOOKUP MERGE NATURAL NEW NO NOT NULL NULLS OF ON OR ORDER OUTER OVER PARTITION PRECEDING PROTO QUALIFY
    RANGE RECURSIVE RESPECT RIGHT ROLLUP ROWS SELECT SET SOME STRUCT TABLESAMPLE THEN TO TREAT TRUE UNBOUNDED UNION
    UNNEST USING WHEN WHERE WINDOW WITH WITHIN
"""


def reserved_names(sql: str) -> set[str]:
    """Return the names in `sql` that BigQuery refuses: a column, an alias, a table or a parameter of a function named
    as a reserved keyword without backquotes. A query's @name may be one."""
    return {
        name.name
        for tree in sqlglot.parse(sql, read="bigquery")
        if tree
        for name in tree.find_all(exp.Identifier)
        if not name.quoted and name.name.upper() in RESERVED.split()
    }


def code_of(sql: str) -> str:
    """Return SQL with its comments and strings taken out: the code alone."""
    return re.sub(method.NOT_CODE, "", sql)
