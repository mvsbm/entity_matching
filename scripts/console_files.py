"""Write data/console's deploy.sql, for the BigQuery console (docs/console.md), and the generated records of its
optional test:

    .venv/bin/python scripts/console_files.py                       # data/console/, YOUR_PROJECT.cif_dm_masked_data
    .venv/bin/python scripts/console_files.py OUT --dataset PROJECT.DATASET     # for your own names

- deploy.sql: deploy/deploy.py --sql, every read of the table input (mapping.sql's, and records.sql's of the rows
  it sets aside) a read of the table TABLE of the dataset (input_records);
- full_run.sql: data/console/smoke_run.sql for every CONT_ID, not the first 100,000;
- synthetic_first.parquet: a generated population's records, for a build, every column the mapping reads among them
  (a column the generator doesn't fill is empty), as text, or as a list of text for [input] lists;
- synthetic_batch.parquet: the 5% held back from it, for an update.
With --sql-only, deploy.sql and full_run.sql alone: what data/console/'s must equal (tests/test_deploy.py).
"""

import argparse
import hashlib
import importlib.util
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # this checkout's nayose and design

from design.generate import generate, load_reference, load_spec
from nayose import method
from nayose.procedures import CONSOLE_DATASET

ROOT = Path(__file__).resolve().parents[1]
DATASET, TABLE = CONSOLE_DATASET, "input_records"  # data/console/'s: docs/console.md replaces the project


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("out", nargs="?", type=Path, default=ROOT / "data" / "console")
    p.add_argument("--dataset", default=DATASET, help="PROJECT.DATASET nayose is installed in")
    p.add_argument("--table", default=TABLE, help="the table of the dataset the records are uploaded to")
    p.add_argument("--entities", type=int, default=10_000)
    p.add_argument("--sql-only", action="store_true", help="deploy.sql and full_run.sql alone")
    a = p.parse_args(argv)
    if os.environ.get("NAYOSE_CONFIG"):
        p.error("NAYOSE_CONFIG is set: these files hold nayose/config.toml's values; unset it")
    if a.out == ROOT / "data" / "console" and (a.dataset, a.table) != (DATASET, TABLE):
        p.error(f"give OUT for your own names: data/console holds {DATASET}'s files, which the repository keeps")
    spec = importlib.util.spec_from_file_location("deploy", ROOT / "deploy" / "deploy.py")
    deploy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(deploy)
    deploy.main([a.dataset, "--mapping", str(method.HERE / "mapping.sql"), "--sql", str(a.out)])
    made = a.out / "deploy.sql"  # each table it reads is `dataset`.name (procedures.in_dataset), input among them
    sql, n = re.subn(
        rf"`{re.escape(a.dataset)}`\.input\b", f"`{a.dataset}.{a.table}`", made.read_text(encoding="utf-8")
    )
    assert n, "deploy.sql reads no table input"
    made.write_text(sql, encoding="utf-8", newline="\n")
    smoke = (ROOT / "data" / "console" / "smoke_run.sql").read_text(encoding="utf-8")
    (a.out / "full_run.sql").write_text(full_run(smoke), encoding="utf-8", newline="\n")
    if a.sql_only:
        return 0
    population = replace(load_spec(ROOT / "config" / "generator.toml")[0], entities=a.entities)
    records = generate(population, *load_reference(ROOT / "data" / "reference")).df
    records = records.reindex(columns=method.config()["input"]["columns"]).astype("string")
    later = records["CONT_ID"].map(lambda x: int(hashlib.md5(x.encode()).hexdigest(), 16) % 100 < 5)
    write(records[~later], a.out / "synthetic_first.parquet")
    write(records[later], a.out / "synthetic_batch.parquet")
    print(
        f"wrote {a.out}: deploy.sql, full_run.sql, synthetic_first.parquet ({(~later).sum():,} records), "
        f"synthetic_batch.parquet ({later.sum():,})"
    )
    return 0


def full_run(smoke: str) -> str:
    """Return full_run.sql: smoke_run.sql for every CONT_ID, its last statement counting the pairs listed, not showing
    them (millions of rows, which the console can't show and a read of would bill the table whole)."""
    edits = [
        (
            "-- nayose's smoke run on BigQuery: the first 100,000 CONT_IDs of the CIF_DM tables, matched from end to end.",
            "-- nayose's full run on BigQuery: every CONT_ID of the CIF_DM tables, matched from end to end. Run\n"
            "-- smoke_run.sql first: this is the same run, for every record.\n"
            "-- scripts/console_files.py writes this file from smoke_run.sql: change that one.",
        ),
        (
            "-- It bills about 1.5 GB for the build and match of 100,000 records, plus statement 2's read of the columns it "
            "names\n-- of the whole external tables.",
            "-- It bills about 10 GB for the build and match of 1.27 million records (docs/performance.md, on generated\n"
            "-- records shaped as yours), plus statement 2's read of the columns it names of the whole external tables.",
        ),
        ("one row a CONT_ID, the first 100,000.", "one row a CONT_ID, every one."),
        (" To take more records, raise the LIMIT.", ""),
        (" ORDER BY CONT_ID LIMIT 100000", ""),
        ("(config.toml's keep_from), best first: both", "(config.toml's keep_from): both"),
        (
            "SELECT * FROM `YOUR_PROJECT.cif_dm_masked_data`.matched ORDER BY points DESC, id_l, id_r;",
            "-- The pairs are too many to show here: open the table matched in the Explorer, its Preview tab (free).\n"
            "SELECT COUNT(*) AS pairs, MAX(points) AS most_points FROM `YOUR_PROJECT.cif_dm_masked_data`.matched;",
        ),
    ]
    for old, new in edits:
        assert smoke.count(old) == 1, f"smoke_run.sql changed: {old!r}"
        smoke = smoke.replace(old, new)
    return smoke


def write(records, path: Path) -> None:
    """Write records as Parquet: a column of [input] lists as a list of text (the generator fills none), any other as
    text, so that BigQuery makes the table the mapping reads."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    lists = set(method.config()["input"]["lists"])
    plain = pa.Table.from_pandas(records.drop(columns=list(lists)), preserve_index=False)
    columns = [pa.nulls(len(records), pa.list_(pa.string())) if c in lists else plain[c] for c in records.columns]
    pq.write_table(pa.table(columns, names=list(records.columns)), path)


if __name__ == "__main__":
    sys.exit(main())
