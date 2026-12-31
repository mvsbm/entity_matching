"""Find the customer records that are one person or one company: BigQuery SQL, run by a little Python.

Where to start. docs/domain.md explains the words and draws how they belong together. Then sql/definitions.sql says in
one file what nayose compares, which pairs it looks at, and when two values agree. The other files use it by name:

    mapping.sql          the input's columns, read as the fields of a record
    sql/records.sql      stage 1, records: each fact in one form, and one row per record
    sql/model.sql        stage 2, model: what each level of agreement is worth, learned without labels (fit_model.py)
    sql/pairs.sql        stage 3, pairs: the pairs worth comparing (plan_keys.py chooses the keys), and their points
    sql/entities.sql     stage 4, entities: people's decisions, and the entities they make
    sql/review.sql       the open pairs, for people to decide
    sql/lookup.sql       the entities that one record would join
    sql/report.sql       the run's numbers, as counts alone
    config.toml          every number and list that the SQL reads as @name

The Python, from the top down. Each module imports only those below it:

    gui.py (gui.html)    the page in the browser and its API. web/ holds the page's source, and builds gui.html
    session.py           a person's work on a run: the job that works, the list of pairs, the answers that wait
    __main__.py          the commands on a PC: python -m nayose JOB
    progress.py          the line that says how far a job is
    run_folder.py        the folder of a run on a PC: opened, copied and replaced here alone
    policies.py          the policies and claims that the page shows beside a record. No key, score or rule reads them
    lookup.py            one record looked up
    reporting.py         report.txt
    run.py               a run: its states, its jobs and their stages. Everything changes a run through it
    procedures.py        the same stages as BigQuery's procedures: data/console/deploy.sql
    engines.py           DuckDB and BigQuery, and the translation of the SQL for DuckDB
    method.py            the SQL files and config.toml, read

For BigQuery alone, skip engines.py's translation and everything above run.py.
"""
