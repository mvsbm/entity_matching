"""Deploy nayose into one BigQuery dataset, the run's. It makes, in this order:
- a stub of each job's procedure, which refuses (nayose.procedures.stubs);
- the functions (nayose.procedures.functions): the comparisons, in JavaScript or over BigQuery's own EDIT_DISTANCE;
  EM and the entities, in Python; the hash;
- the method's SQL functions, and one procedure a job, declaring the values config.toml gives
  (nayose.procedures.procedures), in place of the stubs.
Each statement is CREATE OR REPLACE, so a deploy run again makes the same. A deploy stopped partway leaves the stubs,
so every job refuses ("deploy again") rather than run with half of a version.

    python deploy/deploy.py PROJECT.DATASET [--mapping mapping.sql] [--sql DIR]

--mapping: the deployment's own column mapping (its secret, nayose-mapping); without it, NAYOSE_MAPPING's, else
nayose/mapping.sql's.
--sql DIR: send nothing; write the deploy to DIR as deploy.sql, to run in the BigQuery console (docs/console.md). Its
build reads the table input_records, which data/console/run.sql makes, in place of input, which deploy/run.py loads. No
Google account is needed to make it. data/console/deploy.sql is written so:

    python deploy/deploy.py YOUR_PROJECT.cif_dm_masked_data --sql data/console

Runs as nayose-deployer (deploy/Jenkinsfile).
"""

import argparse
import re
import sys
import types
import typing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # this checkout's nayose

from nayose.engines import BigQuery
from nayose.procedures import functions, procedures, stubs


def main(argv: list[str] | None = None, client: typing.Any = None, bigquery: types.ModuleType | None = None) -> int:
    """Make nayose in the dataset the arguments name, and return the exit code.

    `client` and `bigquery` go to engines.BigQuery: a test's fakes, or None for BigQuery's own.
    """
    p = argparse.ArgumentParser(prog="deploy/deploy.py", description="nayose made in a BigQuery dataset")
    p.add_argument("dataset", help="PROJECT.DATASET: the run's")
    p.add_argument("--mapping", type=Path, help="the deployment's mapping.sql (else NAYOSE_MAPPING's, or nayose's)")
    p.add_argument("--sql", type=Path, metavar="DIR", help="write deploy.sql to DIR, send nothing")
    a = p.parse_args(argv)
    made = [*stubs(a.dataset), *functions(a.dataset), *procedures(a.dataset, a.mapping)]
    if a.sql:
        a.sql.mkdir(parents=True, exist_ok=True)
        sql = re.sub(rf"(`{re.escape(a.dataset)}`)\.input\b", r"\1.input_records", ";\n\n".join(made) + ";\n")
        (a.sql / "deploy.sql").write_text(sql, encoding="utf-8", newline="\n")
        return 0
    engine = BigQuery(a.dataset, client=client, bigquery=bigquery)
    try:
        for sql in made:
            engine.run(sql)
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
