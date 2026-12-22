"""Deploy into one BigQuery dataset, the run's. It makes, in this order:
- a stub of each job's procedure, which refuses (procedures.stubs);
- the functions (procedures.functions): the comparisons, in JavaScript or over BigQuery's own EDIT_DISTANCE;
  EM and the key plan, in Python; the hash;
- the method's SQL functions, and one procedure a job, declaring the values config.toml gives
  (procedures.procedures), in place of the stubs.
Each statement is CREATE OR REPLACE, so a deploy run again makes the same. A deploy stopped partway leaves the stubs,
so every job refuses ("deploy again") rather than run with half of a version.

    python deploy/deploy.py [PROJECT[.DATASET]] [--mapping mapping.sql] [--sql DIR]
    python deploy/deploy.py --write

PROJECT.DATASET: where to deploy. A project alone takes config.toml's dataset, and with neither both come from it.
--mapping: the deployment's own column mapping (its secret); without it, the one method.mapping() gives.
--sql DIR: send nothing; write the deploy to DIR as deploy.sql, to run in the BigQuery console (docs/console.md). Its
build reads the table input_records, which data/console/run.sql makes, in place of input, which deploy/run.py loads. No
Google account is needed to make it.
--write: send nothing; write each file that config.toml's [bigquery] decides, in its place (WRITTEN), with the
repository's own mapping. A test holds each of them to config.toml (CONTRIBUTING.md).

Runs as the deployer account (deploy/Jenkinsfile).
"""

import argparse
import json
import os
import re
import sys
import types
import typing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # this checkout's package

from nayose import method
from nayose.engines import BigQuery
from nayose.procedures import functions, procedures, stubs

ROOT = Path(__file__).resolve().parents[1]
WRITTEN = [  # what --write writes, from the repository's root
    "data/console/deploy.sql",
    "data/console/run.sql",
    "data/console/checks.sql",
    "workflow_settings.yaml",
    "deploy/terraform/config.auto.tfvars.json",
]
MADE_FROM = "deploy/deploy.py --write writes this file from nayose/config.toml: change that, then run it again."

RUN = """\
-- The run on BigQuery: the records of the source tables, matched from end to end. As it is, it is a smoke run, of the
-- first {smoke:,}. For every record, delete the line of statement 2 that says so.
-- {made_from}
-- Before it: deploy.sql, which makes the procedures in the same dataset. docs/console.md says more.
-- In the BigQuery console: paste it all, and click Run.
-- Each statement's result is under Results: click View results on it.

-- 1. Every column this file reads is in the table it reads it from. Else it stops here, naming each column missing
--    and the source tables that hold it.
WITH wanted AS (
  SELECT t AS table_name, c AS column_name
  FROM UNNEST([
{wanted}
  ]), UNNEST(cs) AS c
),
found AS (
  SELECT LOWER(table_name) AS table_name, UPPER(column_name) AS column_name
  FROM `{dataset}`.INFORMATION_SCHEMA.COLUMNS
  WHERE LOWER(table_name) IN (  -- the source tables: the run's own hold some of these names too
{tables}
  )
),
holders AS (
  SELECT column_name, STRING_AGG(table_name, ', ' ORDER BY table_name) AS tables FROM found GROUP BY column_name
),
missing AS (
  SELECT CONCAT(w.table_name, '.', w.column_name, ' (in ', COALESCE(h.tables, 'no table'), ')') AS what
  FROM wanted AS w
  LEFT JOIN found AS f ON f.table_name = w.table_name AND f.column_name = w.column_name
  LEFT JOIN holders AS h ON h.column_name = w.column_name
  WHERE f.column_name IS NULL
)
SELECT IF(COUNT(*) = 0, 'every column is where this file reads it',
          ERROR(CONCAT('not found: ', STRING_AGG(what, '; ')))) AS columns
FROM missing;

-- 2. input_records, the table the build reads: one row per record. A source table that holds one row per record gives
--    plain columns. Each other one gives lists, each in the order that config.toml names.
CREATE OR REPLACE TABLE `{dataset}.input_records` AS
WITH ids AS (
  SELECT DISTINCT {id} FROM `{dataset}.{ids}`
  ORDER BY {id} LIMIT {smoke}  -- the smoke run: delete this line for every record
){with_}
SELECT
  CAST(c.{id} AS STRING) AS {id},
{columns},
  -- the columns that the mapping reads and no source table gives: empty here
{empty}
FROM `{dataset}.{ids}` AS c JOIN ids USING ({id})
{joins};

-- 3. The build: the matching job, a new run from input_records. It cleans and compares the records, learns the
--    model, makes the records' keys, scores the pairs and makes the entities.
CALL `{dataset}`.build(TRUE);

-- 4. The run's counts: records, pairs, entities.
SELECT * FROM report_counts;

-- 5. How many records the build's model was learned on (fit_records), of how many.
SELECT records, fit_records FROM `{dataset}`.fit;

-- 6. Every pair the run kept, from {keep_from:g} points up (config.toml's keep_from), in the table matched: both
--    records' values side by side, their customer IDs (customer_id_l, customer_id_r) among them. To list fewer, give
--    match a higher number: it lists the pairs from that many points up. To look at the pairs, open matched's Preview
--    tab, which bills nothing. A query of matched bills each column it reads, whatever its LIMIT.
CALL `{dataset}`.match({keep_from});
"""

CHECKS = """\
-- The checks of a finished run. Each lists what is wrong, so a good run answers every one with no rows. They read the
-- run and change nothing. In the BigQuery console: paste it all, and click Run, after run.sql. In Dataform
-- (docs/dataform.md) each is an assertion of its name.
-- {made_from}
-- A check starts with its name, a colon and what must hold, and ends at its first semicolon.

-- check_run_holds_pairs: the run has records, and pairs it kept. An empty run would pass every other check.
SELECT records, pairs
FROM (SELECT COUNT(*) AS records FROM `{dataset}`.records),
     (SELECT COUNT(*) AS pairs FROM `{dataset}`.scored)
WHERE records = 0 OR pairs = 0;

-- check_no_record_is_lost: every ID of input_records is a record of the run, or set aside with its reason.
SELECT given, kept, set_aside
FROM (SELECT COUNT(DISTINCT {id}) AS given FROM `{dataset}`.input_records),
     (SELECT COUNT(*) AS kept FROM `{dataset}`.records),
     (SELECT COUNT(DISTINCT {id}) AS set_aside FROM `{dataset}`.set_aside)
WHERE given > kept + set_aside;

-- check_every_field_is_filled: each field the model compares has a value in some record. One with none was read from
-- the wrong column, or its table's rows joined no record, and the run matched without it.
SELECT f.field
FROM (SELECT COUNT(person_name) AS person_name, COUNT(company_name) AS company_name, COUNT(address) AS address,
             COUNT(phone) AS phone, COUNT(customer_id) AS customer_id, COUNT(birth_date) AS birth_date
      FROM `{dataset}`.records),
     UNNEST([STRUCT('person_name' AS field, person_name AS filled), STRUCT('company_name', company_name),
             STRUCT('address', address), STRUCT('phone', phone), STRUCT('customer_id', customer_id),
             STRUCT('birth_date', birth_date)]) AS f
WHERE f.filled = 0;

-- check_equal_values_add_points: for each field compared, two equal values make a match likelier. Where they add
-- nothing, the model saw no evidence for the field (a few hundred records are too few). Where they take points off, it
-- learned the field wrongly. Either way, high points no longer mean the same customer as surely.
SELECT comparison, label, bits
FROM `{dataset}`.model
WHERE TRUE
QUALIFY gamma = MAX(gamma) OVER (PARTITION BY comparison) AND NOT COALESCE(bits > 0, FALSE);

-- check_every_score_is_sound: each pair kept has points and a probability from 0 to 1, and reaches the lowest points
-- kept (config.toml's keep_from) unless a rule keeps it.
SELECT id_l, id_r, points, match_probability, rule
FROM `{dataset}`.scored
WHERE NOT COALESCE(match_probability BETWEEN 0 AND 1 AND (points >= {keep_from:g} OR rule IS NOT NULL), FALSE);

-- check_every_pair_is_two_records_once: each pair kept is two different records of the run, the smaller ID first, and
-- is there once.
SELECT s.id_l, s.id_r, COUNT(*) AS times
FROM `{dataset}`.scored AS s
LEFT JOIN `{dataset}`.records AS x ON x.id = s.id_l
LEFT JOIN `{dataset}`.records AS y ON y.id = s.id_r
GROUP BY s.id_l, s.id_r
HAVING COUNT(*) > 1 OR COUNT(x.id) = 0 OR COUNT(y.id) = 0 OR NOT COALESCE(s.id_l < s.id_r, FALSE);

-- check_every_record_has_one_entity: each record is in gold once, gold holds no other record, and each entity is named
-- by its smallest ID.
SELECT id, COUNT(r) AS in_records, COUNT(g) AS in_gold, MAX(e) AS entity
FROM (SELECT id, 1 AS r, NULL AS g, NULL AS e, NULL AS smallest FROM `{dataset}`.records
      UNION ALL
      SELECT id, NULL, 1, entity, MIN(id) OVER (PARTITION BY entity) FROM `{dataset}`.gold)
GROUP BY id
HAVING COUNT(r) <> 1 OR COUNT(g) <> 1 OR NOT COALESCE(MAX(e) = MAX(smallest), FALSE);

-- check_decided_matches_are_one_entity: two records that people's latest decision calls a match are one entity.
SELECT d.id_l, d.id_r
FROM `{dataset}`.decisions AS d
JOIN `{dataset}`.gold AS x ON x.id = d.id_l
JOIN `{dataset}`.gold AS y ON y.id = d.id_r
WHERE d.latest AND d.decision = 'match' AND x.entity <> y.entity;

-- check_every_pair_is_listed: matched lists each pair kept from the lowest points up, but the pairs people said are no
-- match and the pairs already one entity. After a match at more points than the lowest, the pairs under it show here.
SELECT s.id_l, s.id_r, s.points
FROM `{dataset}`.scored AS s
JOIN `{dataset}`.gold AS x ON x.id = s.id_l
JOIN `{dataset}`.gold AS y ON y.id = s.id_r
LEFT JOIN `{dataset}`.matched AS m ON m.id_l = s.id_l AND m.id_r = s.id_r
LEFT JOIN `{dataset}`.decisions AS d
  ON d.id_l = s.id_l AND d.id_r = s.id_r AND d.latest AND d.decision = 'no_match'
WHERE s.points >= {keep_from:g} AND x.entity <> y.entity AND m.id_l IS NULL AND d.id_l IS NULL;
"""

WORKFLOW_SETTINGS = """\
# This repository as a BigQuery Dataform project: docs/dataform.md. The steps are in definitions/.
# {made_from}
defaultProject: {project}
defaultLocation: {location}  # where the dataset is
defaultDataset: {dataset}  # the one dataset: the source tables, the procedures and the run
dataformCoreVersion: {dataform_core_version}  # the version the tests compile with (.github/workflows/tests.yml)
vars:
  run: full  # what data/console/run.sql takes: full (every record) or smoke (the first {smoke_records:,})
  files_dataset: {project}.{dataset}  # the dataset data/console's files name, which each step replaces
"""


class Part(typing.NamedTuple):
    """What one source table adds to run.sql: the columns it is read for, its WITH, its columns, its join."""

    wanted: list[tuple[str, list[str]]]  # each table read, with the columns read from it
    with_: str  # its WITH query, or "" for a table read in place
    columns: str  # its columns of input_records, as the SELECT lists them
    join: str
    made: list[str]  # the names of its columns of input_records


def packed(items: list[str], indent: str, start: str | None = None, end: str = "") -> str:
    """Return the items joined by commas, as many on a line as keep it within 120 characters, then `end`.

    The first line starts with `start` (else `indent`), and each other line with `indent`. Each line leaves room for
    `end` and a comma after it.
    """
    lines = [indent if start is None else start]
    for item in items:
        if len(lines[-1]) > len(indent) and len(lines[-1]) + len(item) + 2 + len(end) > 120:
            lines.append(indent)
        lines[-1] += f"{item}, "
    return "\n".join(line.rstrip() for line in lines).removesuffix(",") + end


def plain(source: dict[str, typing.Any], dataset: str, key: str, alias: str) -> Part:
    """Return the part of a source table that holds one row per record: each column as it is, cast to text."""
    dates = source.get("dates", [])
    columns = [
        f"  {f'SUBSTR(CAST({alias}.{x} AS STRING), 1, 10)' if x in dates else f'CAST({alias}.{x} AS STRING)'} AS {x}"
        for x in source["columns"]
    ]
    return Part(
        wanted=[(source["table"], [key, *source["columns"]])],
        with_="",
        columns=",\n".join(columns),
        join=f"LEFT JOIN `{dataset}.{source['table']}` AS {alias} USING ({key})",
        made=source["columns"],
    )


def listed(source: dict[str, typing.Any], dataset: str, key: str) -> Part:
    """Return the part of a source table that holds several rows per record: each column as a list, in order.

    Item n of each column is the table's row n, as the mapping reads them (mapping.sql). So a row that lacks a value
    keeps its place as an empty text, which the mapping reads as missing: BigQuery stores no NULL in an array.
    """
    name, order, made = f"{source['table'].lower()}_lists", source["order"], source["columns"]
    wanted = [(source["table"], [key, order, *source["columns"]])]
    side, read = "x", f"`{dataset}.{source['table']}` AS x JOIN ids USING ({key})"
    if via := source.get("via"):
        on = source["on"]
        wanted = [(via, [key, on]), (source["table"], [on, order, *source["columns"]])]
        side = "v"
        joined = f"`{dataset}.{source['table']}` AS x\n    ON x.{on} = v.{on}"
        read = f"`{dataset}.{via}` AS v JOIN ids USING ({key})\n  JOIN {joined}"
    aggregated = ",\n".join(
        f"    ARRAY_AGG(COALESCE(CAST(x.{x} AS STRING), '') ORDER BY x.{order}) AS {x}" for x in source["columns"]
    )
    return Part(
        wanted=wanted,
        with_=f",\n{name} AS (\n  SELECT {side}.{key},\n{aggregated}\n  FROM {read}\n  GROUP BY {side}.{key}\n)",
        columns=packed([f"{name}.{x}" for x in made], "  "),
        join=f"LEFT JOIN {name} USING ({key})",
        made=made,
    )


SOURCE_KEYS = {  # the keys a source table of [bigquery] must have, and those it may have, by whether it has `order`
    False: ({"table", "columns"}, {"dates"}),
    True: ({"table", "columns", "order"}, {"via", "on"}),
}


def source_faults(sources: list[dict[str, typing.Any]], key: str, inputs: list[str]) -> list[str]:
    """Return what is wrong with config.toml's source tables, each fault naming its table or column: none if sound.

    Each column that the tables make must be one of [input]'s columns (`inputs`), and only one table may make it.
    """
    faults, made = [], [key]
    for s in sources:
        must, may = SOURCE_KEYS["order" in s]
        if wrong := sorted((must - s.keys()) | (s.keys() - must - may)):
            faults.append(
                f"{s.get('table')}: {', '.join(wrong)} missing or not taken (SOURCE_KEYS in deploy/deploy.py)"
            )
            continue
        if ("via" in s) != ("on" in s) or not set(s.get("dates", [])) <= set(s["columns"]):
            faults.append(f"{s['table']}: via comes with on, and dates names columns of columns")
        made += s["columns"]
    faults += [f"{x}: made twice" for x in sorted({x for x in made if made.count(x) > 1})]
    faults += [f"{x}: not a column of [input]" for x in sorted(set(made) - set(inputs))]
    return faults


def run_sql(dataset: str) -> str:
    """Return data/console/run.sql: the source tables joined into input_records, the build, and the pairs listed."""
    c = method.config()
    b, key = c["bigquery"], c["input"]["id"]
    if faults := source_faults(b["sources"], key, c["input"]["columns"]):
        raise ValueError("config.toml: [bigquery] sources: " + "; ".join(faults))
    parts = [
        listed(s, dataset, key) if "order" in s else plain(s, dataset, key, f"s{i}")
        for i, s in enumerate(b["sources"], start=1)
    ]
    made = {x for part in parts for x in part.made}
    wanted = [(b["ids"], [key]), *(w for part in parts for w in part.wanted)]
    starts = [f"    STRUCT('{t.lower()}'{' AS t' * (i == 0)}, [" for i, (t, _) in enumerate(wanted)]
    structs = [
        packed([repr(x.upper()) for x in cs], " " * len(start), start, f"]{' AS cs' * (i == 0)})")
        for i, (start, (_, cs)) in enumerate(zip(starts, wanted, strict=True))
    ]
    return RUN.format(
        made_from=MADE_FROM,
        dataset=dataset,
        id=key,
        ids=b["ids"],
        smoke=b["smoke_records"],
        keep_from=float(c["score"]["keep_from"]),
        wanted=",\n".join(structs),
        tables=packed([repr(t.lower()) for t, _ in wanted], "    ", "    "),
        with_="".join(part.with_ for part in parts),
        columns=",\n".join(part.columns for part in parts),
        joins="\n".join(part.join for part in parts),
        empty=packed(
            [
                f"CAST(NULL AS {'ARRAY<STRING>' if x in c['input']['lists'] else 'STRING'}) AS {x}"
                for x in c["input"]["columns"]
                if x not in made | {key}
            ],
            "  ",
        ),
    )


def deploy_sql(dataset: str, made: list[str]) -> str:
    """Return the deploy as one script for the BigQuery console, its build reading input_records."""
    return re.sub(rf"(`{re.escape(dataset)}`)\.input\b", r"\1.input_records", ";\n\n".join(made) + ";\n")


def written() -> dict[str, str]:
    """Return each file of WRITTEN as config.toml makes it now, by its path from the repository's root.

    deploy.sql holds the repository's own mapping, never the one NAYOSE_MAPPING names: the files are public.
    """
    c, dataset = method.config(), method.dataset()
    b = c["bigquery"]
    texts = [
        deploy_sql(dataset, [*stubs(dataset), *functions(dataset), *procedures(dataset, method.HERE / "mapping.sql")]),
        run_sql(dataset),
        CHECKS.format(
            made_from=MADE_FROM, dataset=dataset, id=c["input"]["id"], keep_from=float(c["score"]["keep_from"])
        ),
        WORKFLOW_SETTINGS.format(made_from=MADE_FROM, **b),
        json.dumps({"dataset": b["dataset"], "region": b["location"]}, indent=2) + "\n",
    ]
    return dict(zip(WRITTEN, texts, strict=True))


def main(argv: list[str] | None = None, client: typing.Any = None, bigquery: types.ModuleType | None = None) -> int:
    """Make the functions and procedures in the dataset the arguments name, and return the exit code.

    `client` and `bigquery` go to engines.BigQuery: a test's fakes, or None for BigQuery's own.
    """
    p = argparse.ArgumentParser(prog="deploy/deploy.py", description="nayose made in a BigQuery dataset")
    p.add_argument("dataset", nargs="?", help="PROJECT.DATASET, or PROJECT: the run's (else config.toml's)")
    p.add_argument("--mapping", type=Path, help="the deployment's mapping.sql (else NAYOSE_MAPPING's, or nayose's)")
    p.add_argument("--sql", type=Path, metavar="DIR", help="write deploy.sql to DIR, send nothing")
    p.add_argument("--write", action="store_true", help="write each file config.toml decides, send nothing")
    a = p.parse_args(argv)
    if a.write:
        if a.mapping or os.environ.get("NAYOSE_MAPPING") or os.environ.get("NAYOSE_CONFIG"):
            p.error("--write writes public files: give no --mapping, and unset NAYOSE_MAPPING and NAYOSE_CONFIG")
        for path, text in written().items():
            (ROOT / path).write_text(text, encoding="utf-8", newline="\n")
        return 0
    dataset = method.dataset(a.dataset)
    made = [*stubs(dataset), *functions(dataset), *procedures(dataset, a.mapping)]
    if a.sql:
        a.sql.mkdir(parents=True, exist_ok=True)
        (a.sql / "deploy.sql").write_text(deploy_sql(dataset, made), encoding="utf-8", newline="\n")
        return 0
    engine = BigQuery(dataset, client=client, bigquery=bigquery)
    try:
        for sql in made:
            engine.run(sql)
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
