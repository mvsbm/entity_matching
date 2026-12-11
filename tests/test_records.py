"""Stage 1 (nayose/sql/functions.sql, nayose/mapping.sql, nayose/sql/records.sql): each value read as recorded
(tests/fixtures/expected.json), what was fixed counted alike; a hand-made file's records as recorded, field by field,
the copies too (their digest, floats to 9 decimals: BigQuery's SUM has no order)."""

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import nayose
from nayose import method
from nayose.engines import DuckDB
from test_parity import digest

ROOT = Path(__file__).resolve().parents[1]
COLUMNS = method.config()["input"]["columns"]


EXPECTED = json.loads((ROOT / "tests" / "fixtures" / "expected.json").read_text(encoding="utf-8"))


def nayose_records(path: Path) -> tuple[pd.DataFrame, DuckDB]:
    engine = DuckDB()
    nayose.records(engine, [path])
    return engine.con.execute("SELECT * FROM records").df(), engine


def test_the_real_file_s_lists_give_their_first_item_and_its_names_their_own_fields(tmp_path):
    pd.DataFrame(
        {
            "CONT_ID": ["1", "2", "3", "4", "5"],
            # a person's name; an organization's, written with its legal form, in the same column; a person's again,
            # written its own way, where the person's columns hold it
            "NYS_CNV_P_NAME_KANA": ["ヤマダタロウ", None, None, "株式会社ヤマダショウジ", "スズキイチロ"],
            "FULL_NAME_KANA": [None, None, None, None, "スズキイチロウ"],
            "NYS_CNV_O_NAME_KANA": [None, "ヤマダショウジ", None, None, None],  # an organization's
            # the first item not NULL, and the last if it is another number
            "PHONE_NUM_PHONE": [
                [None, "09012345678"],
                ["0312345678", "0398765432"],
                None,
                None,
                ["03-1234-5678", "0312345678"],
            ],
            "CIF_ID_IDENTIFIER": [[12345678901], None, [None], None, None],  # numbers, read as text
            "POST_CD_ADDRESS": [
                "1000005",
                None,
                None,
                None,
                None,
            ],  # a list column given plain: a list of that one item
            "BIRTH_DT": ["19900102", None, None, None, None],
        }
    ).to_parquet(tmp_path / "real.parquet", index=False)  # every other column lacking, STD_ADDRESS_ADDRESS among them
    records, _ = nayose_records(tmp_path / "real.parquet")
    got = records.set_index("id")[
        ["person_name", "company_name", "phone", "other_phone", "customer_id", "postal_code", "birth_date"]
    ]
    got = got.astype(object).where(got.notna(), None)
    assert got.loc["1"].tolist() == ["ヤマダタロウ", None, "09012345678", None, "12345678901", "1000005", "19900102"]
    assert got.loc["2"].tolist() == [None, "ヤマダショウジ", "0312345678", "0398765432", None, None, None]
    assert got.loc["3"].isna().all()
    assert got.loc["4"].tolist()[:2] == [None, "株式会社ヤマダショウジ"]
    assert got.loc["5"].tolist()[:4] == ["スズキイチロウ", None, "0312345678", None]  # one number, written two ways


def test_what_the_reader_fixes_sets_aside_and_reads_as_missing_is_as_recorded(tmp_path):
    row = lambda i, **k: dict.fromkeys(COLUMNS) | {"CONT_ID": f"{i:05d}"} | k
    rows = [  # a dummy phone 70 customers share, the rest each their own: a placeholder, read as missing
        row(
            i,
            FULL_NAME_KANA=f"サトウ{chr(0x30A2 + i % 40)}{i}",
            PHONE_NUM_4="0000" if i < 70 else f"{i:04d}",
            CIF_ID=f"{10_000_000 + i}",
            STD_ADDRESS=f"千代田区丸の内{i % 9 + 1}丁目{i % 7 + 1}番地{i % 5 + 1}号 ビル{i}F",
        )
        for i in range(270)
    ]
    rows += [
        row(
            300,
            FULL_NAME_KANA="　 ",
            O_PERSON_NAME_KANA="すずき はなこ",
            PHONE_NUM_4="０３-１２３４",
            POST_CD="100-0005",
        ),  # blank: the next source wins; hiragana, full width
        row(
            301, LAST_NAME_KANA="ﾀﾅｶ", GIVEN_NAME_KANA="ｲﾁﾛｳ", ORIGINAL_ADDRESS="東京都港区六本木6丁目10番1号"
        ),  # half-width parts, joined
        row(
            302,
            FULL_NAME_KANA="株式会社ヤマダショウジ",
            NYS_CNV_O_NAME_KANA="株式会社ヤマダショウジ",
            PERSON_ORG_CODE="2",
        ),  # an organization's: its name the company's
        row(
            303, FULL_NAME_KANA="ヤマダタロウ", NYS_CNV_O_NAME_KANA="ヤマダタロウ", PERSON_ORG_CODE="１ "
        ),  # a person's, the code full width
        row(304, NYS_CNV_O_NAME_KANA="カ)サトウショウテン"),  # a bank abbreviation first
        row(305, FULL_NAME_KANA="イトウジロウ", BIRTH_DATE="19900101"),
        row(305, FULL_NAME_KANA="イトウジロウ", BIRTH_DATE="19900102"),  # one ID, two contents: both set aside
        row(306, FULL_NAME_KANA="カトウケン"),
        row(306, FULL_NAME_KANA="カトウケン"),  # identical rows: kept once
    ]
    blank_id = row(0, FULL_NAME_KANA="ナナシ")
    blank_id["CONT_ID"] = "  "  # no ID: set aside
    pd.DataFrame([*rows, blank_id], columns=COLUMNS).astype("string").to_parquet(tmp_path / "in.parquet", index=False)
    new, engine = nayose_records(tmp_path / "in.parquet")
    said = digest(
        new.drop(
            columns=["batch", "person_name__kana_fold_letters_lo", "person_name__kana_fold_letters_hi"]
        ).sort_values("id", ignore_index=True)
    )
    if os.environ.get("NAYOSE_PARITY_WRITE"):
        (ROOT / "tests" / "fixtures" / "expected.json").write_text(
            json.dumps({**EXPECTED, "handmade_records": said}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    assert (
        said
        == json.loads((ROOT / "tests" / "fixtures" / "expected.json").read_text(encoding="utf-8"))["handmade_records"]
    )
    assert new["phone"].isna().sum() >= 70 and engine.rows("SELECT field, value FROM placeholders") == [
        ("phone", "0000")
    ]
    assert sorted(
        engine.rows("SELECT CONT_ID, reason FROM set_aside")
    ) == [  # as the file gave them, to be fixed and added again
        ("  ", "no ID"),
        ("00305", "the same ID with different content"),
        ("00305", "the same ID with different content"),
    ]
    by = new.set_index("id")
    assert by.loc["00300", "person_name"] == "スズキハナコ" and by.loc["00301", "person_name"] == "タナカイチロウ"
    assert by.loc["00302", "company_name"] == "株式会社ヤマダショウジ" and pd.isna(
        by.loc["00302", "full_name"]
    )  # the company field keeps it
    assert by.loc["00303", "full_name"] == "ヤマダタロウ" and pd.isna(
        by.loc["00303", "company_name"]
    )  # the person fields keep it
    assert by.loc["00000", "address__address"] == "千代田区丸の内1-1-1"


def test_the_mapping_parses_as_bigquery_and_translates():
    from nayose.engines import duckdb_sql

    for sql in method.statements((method.HERE / "mapping.sql").read_text(encoding="utf-8")):
        duckdb_sql(sql)


@pytest.mark.parametrize(
    "bad",
    [
        "CREATE OR REPLACE TABLE mapped AS SELECT 1 AS id;",
        "/* kept */ INSERT INTO records SELECT * FROM mapped;",
        "CREATE OR REPLACE TEMP TABLE helper AS SELECT 1 AS x; DELETE FROM decisions WHERE TRUE;",
        "WITH gone AS (SELECT 1 AS x)\nDELETE FROM decisions WHERE TRUE;",
        "-- a helper of its own\nCREATE TEMP FUNCTION blank(v STRING) AS (v IS NULL);",
        "CREATE OR REPLACE TEMP TABLE Placeholders AS SELECT 'x' AS v;",
        "CREATE OR REPLACE TEMP TABLE given AS SELECT 1 AS v;  -- decide.sql's, people's decisions",
        "CREATE OR REPLACE TEMP TABLE helper AS SELECT 1 AS x;  # a note",
        "SELECT 1 AS x;\n# the end",
        "/* a note;\n*/\nSELECT 1 AS x;",  # its ';' ends the statement inside the comment
        "SELECT [1, 2][1] AS second;",
    ],
)  # BigQuery's [1] is OFFSET(1)
def test_a_mapping_that_makes_more_than_temporary_tables_of_its_own_is_refused_by_the_deploy_and_by_a_job(
    tmp_path, monkeypatch, bad
):
    from nayose.procedures import procedures

    given = tmp_path / "mapping.sql"
    given.write_text((method.HERE / "mapping.sql").read_text(encoding="utf-8") + "\n" + bad + "\n", encoding="utf-8")
    with pytest.raises(method.InputError, match=r"^mapping\.sql: "):
        procedures("p.run", given)
    monkeypatch.setenv("NAYOSE_MAPPING", str(given))
    engine = DuckDB()
    with pytest.raises(method.InputError, match=r"^mapping\.sql: "):
        nayose.records(engine, [tmp_path / "none.parquet"])  # refused before the file is read, so none is needed
    assert engine.con.execute("SELECT COUNT(*) FROM duckdb_tables()").fetchone()[0] == 0  # nor anything written


def test_a_mapping_in_the_documented_form_is_accepted(tmp_path):
    from nayose.procedures import procedures

    text = (
        (method.HERE / "mapping.sql").read_text(encoding="utf-8").replace("TEMP TABLE mapped", "TEMPORARY TABLE mapped")
    )
    given = tmp_path / "mapping.sql"
    given.write_text(
        text + "\nSELECT IF(COUNT(*) = 0, ERROR('no records'), 0) FROM mapped;  -- a check of its own\n"
        "/* the customer's ID, see #3 @x */ SELECT read_value(CONT_ID, TRUE, @nulls) AS id, 'a' AS w FROM input;\n"
        "SELECT [1, 2][SAFE_OFFSET(0)] AS a, [1][OFFSET(0)] AS b, [1][ORDINAL(1)] AS c, PARSE_JSON('{}')['k'] AS d;\n",
        encoding="utf-8",
    )  # an item taken by its offset or ordinal, a JSON key by its name
    assert len(method.stage_statements("mapping", given)) == len(method.statements(text)) + 3
    build = next(
        s for s in procedures("p.run", given) if "PROCEDURE `p.run`.build(" in s
    )  # past the apostrophe, @nulls declared
    assert "TRUE, v_nulls) AS id, 'a' AS w FROM `p.run`.input" in build and "@nulls" not in build


VALUES = [
    "ヤマダタロウ",
    "ヤマダ　タロウ",
    " サトウ",
    "サトウ ",
    "　",
    "  ",
    "NULL",
    " NULL ",
    "－",
    "譁ｰ縺励＞",
    "abc\x01",
    "タ\u200bナカ",
    "a\tb",
    "ﾔﾏﾀﾞ",
    "�",
    "",
    None,
    "東京" * 100,
    "①",
    "😀",
    "Ｓｕｚｕｋｉ",
    "plain",
    " plain",
    "１２.０",
    " ",
    "ア　",
    '["大分県"]',
    '　["大分県"]　',
    "[1] ",
    "[株]",
    '["a", "b"]',
    "[]",
    "['大分市']",
    "[0708612]",
    ' ["x"] ',
    '["\\u5927", "b"]',
    '[null, "  ", "z"]',
    "['a',]",
    '["a",]',
    "[true]",
    "[[1]]",
    '[1, "a"]',
    "['a', 1]",
    "[12345.0]",
    "[1.5E+11]",
    '["", null]',
    "[{[]}]",
    "12345.0",
    "1.23457E+11",
    "100",
    "3.5",
]  # every kind of value the intake treats apart


def test_each_value_is_read_as_recorded():
    nulls = method.config()["input"]["nulls"]
    engine = DuckDB()
    nayose.stage(engine, "functions")
    for numeric in (False, True):  # a column of text, a column of numbers
        got = [
            r[0]
            for r in engine.rows(
                "SELECT read_value(v, @numeric, @nulls) FROM UNNEST(@values) AS v WITH OFFSET AS i ORDER BY i",
                {"numeric": numeric, "nulls": method.null_regex(nulls), "values": VALUES},
            )
        ]
        want = EXPECTED["read_value"]["numbers" if numeric else "text"]
        assert [(v, g, w) for v, g, w in zip(VALUES, got, want, strict=True) if g != w] == []


def test_the_reader_names_each_column_its_own_and_refuses_text_that_isn_t_utf8(tmp_path):
    pq.write_table(
        pa.table({"id": ["1"], "TEL": ["0311112222"], "tel": ["09033334444"], "": ["c"]}), tmp_path / "names.parquet"
    )
    engine = DuckDB()
    engine.read_parquet("input", [tmp_path / "names.parquet"], ["CIF_ID"])  # a column the file lacks, missing
    assert engine.rows("SELECT * FROM input") == [("1", "0311112222", "09033334444", "c", None)]
    assert [n for n, _ in engine.columns("input")] == ["id", "TEL", "tel_2", "column_4", "CIF_ID"]
    bad = pa.Array.from_buffers(
        pa.string(),
        1,
        [None, pa.py_buffer(np.array([0, 6], np.int32).tobytes()), pa.py_buffer("ヤマダ".encode("cp932"))],
    )
    pq.write_table(pa.table({"id": ["a"], "name": bad}), tmp_path / "x.parquet")
    engine.read_parquet("input", [tmp_path / "x.parquet"])  # read in place: refused where it is read
    with pytest.raises(
        Exception, match=r"(?i)utf-?8"
    ):  # BigQuery's load refuses it too: what it said is gone either way
        engine.rows("SELECT * FROM input")


def test_records_without_an_id_are_set_aside_and_the_rest_of_the_batch_kept(tmp_path):
    rows = pd.DataFrame({c: [""] * 5 for c in COLUMNS})
    rows[method.config()["input"]["id"]] = ["", "  ", "a1", "a2", "a3"]  # two without an ID: both read as missing
    rows["FULL_NAME_KANA"] = ["ヤマダタロウ", "サトウハナコ", "スズキイチロウ", "タナカジロウ", "イトウサブロウ"]
    rows.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.records(engine, [tmp_path / "in.parquet"])
    assert sorted(engine.rows("SELECT id FROM records")) == [("a1",), ("a2",), ("a3",)]
    assert engine.rows("SELECT reason, COUNT(*) FROM set_aside GROUP BY reason") == [("no ID", 2)]


def test_rows_of_an_id_are_compared_as_mapped_and_input_is_read_again_only_for_a_row_set_aside(tmp_path):
    rows = pd.DataFrame({c: [""] * 4 for c in COLUMNS} | {"SOURCE_SYSTEM": ["x", "y", "x", "x"]})  # read by no field
    rows["CONT_ID"] = ["a1", "a1", "a2", "a2"]
    rows["FULL_NAME_KANA"] = ["ヤマダタロウ", "ヤマダタロウ", "サトウハナコ", "サトウハナエ"]
    rows.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.records(engine, [tmp_path / "in.parquet"])
    assert engine.rows("SELECT id FROM records") == [("a1",)]  # its rows differ in SOURCE_SYSTEM alone: one record
    assert sorted(engine.rows("SELECT CONT_ID, FULL_NAME_KANA, reason FROM set_aside")) == [
        ("a2", "サトウハナエ", "the same ID with different content"),
        ("a2", "サトウハナコ", "the same ID with different content"),
    ]
    rows.iloc[:1].to_parquet(tmp_path / "in.parquet", index=False)
    nayose.records(engine := DuckDB(), [tmp_path / "in.parquet"])
    assert engine.rows("SELECT COUNT(*) FROM set_aside") == [(0,)] and "SOURCE_SYSTEM" in dict(
        engine.columns("set_aside")
    )


def test_records_sql_reads_a_row_s_id_from_the_column_config_toml_names(monkeypatch):
    values = method.config() | {"input": method.config()["input"] | {"id": "KEY"}}
    monkeypatch.setattr(method, "config", lambda: values)
    text = "\n".join(method.stage_statements("records"))
    assert "read_value(given_row.`KEY`, TRUE, @nulls)" in text and "given_row.CONT_ID" not in text


def test_a_space_nfkc_makes_is_stripped_from_every_name_copy(tmp_path):  # U+00A0, U+2000-200A: a space only once read
    row = dict.fromkeys(COLUMNS) | {
        "CONT_ID": "00001",
        "FULL_NAME_KANA": "ヤマダ タロウ",
        "NYS_CNV_O_NAME_KANA": "ヤマダ タロウ",
    }
    pd.DataFrame([row], columns=COLUMNS).astype("string").to_parquet(tmp_path / "in.parquet", index=False)
    new, _ = nayose_records(tmp_path / "in.parquet")
    assert " " not in new.loc[0, "person_name"] and " " not in new.loc[0, "any_name"]


def test_an_update_finds_the_placeholders_a_build_of_the_same_records_finds_and_a_batch_given_twice_changes_nothing(
    tmp_path,
):
    row = lambda i, phone: (
        dict.fromkeys(COLUMNS) | {"CONT_ID": f"{i:05d}", "FULL_NAME_KANA": f"サトウ{i}", "PHONE_NUM_4": phone}
    )
    first = [row(i, f"{i + 1:04d}") for i in range(300)] + [
        row(i, "0000") for i in range(300, 3000)
    ]  # 0000: a placeholder
    batch = [
        row(i, "1111") for i in range(3000, 3100)
    ]  # 100 records: under the bar 0000's records raise, as a build counts
    files = {}
    for name, rows in {"first": first, "batch": batch, "all": first + batch}.items():
        files[name] = tmp_path / f"{name}.parquet"
        pd.DataFrame(rows, columns=COLUMNS).astype("string").to_parquet(files[name], index=False)
    found = lambda e: e.rows("SELECT field, value, n FROM placeholders ORDER BY field, value")
    built, updated = DuckDB(), DuckDB()
    nayose.records(built, [files["all"]])
    nayose.records(updated, [files["first"]])
    nayose.records(updated, [files["batch"]])
    assert found(updated) == found(built) == [("phone", "0000", 2700)]
    records = lambda e: e.rows("SELECT * EXCEPT (batch) FROM records ORDER BY id")
    held = records(built)
    nayose.records(built, [files["all"]])  # the same batch again: every record already in the run
    assert found(built) == [("phone", "0000", 2700)] and records(built) == held

    def run_of(*batches, name="x"):  # each batch a list of rows, records() run on each in turn
        engine = DuckDB()
        for i, rows in enumerate(batches):
            pd.DataFrame(rows, columns=COLUMNS).astype("string").to_parquet(
                tmp_path / f"{name}{i}.parquet", index=False
            )
            nayose.records(engine, [tmp_path / f"{name}{i}.parquet"])
        return engine

    cif = lambda i, phone, c: row(i, phone) | {"CIF_ID": c}
    dummy = [cif(i, "5555" if i < 100 else f"{i + 1:04d}", "99999999") for i in range(3000)]  # one dummy customer ID
    dummy += [cif(i, f"9{i:04d}", f"{i:08d}") for i in range(3000, 6000)]
    once = run_of(dummy)  # 5555's 100 records are one customer, as a build reads the ID: no placeholder
    assert found(once) == [("customer_id", "99999999", 3000)]
    nayose.records(once, [tmp_path / "x0.parquet"])  # again, though the ID is now stored blanked: as before
    assert found(once) == [("customer_id", "99999999", 3000)]
    first = [row(i, f"{i + 1:04d}") for i in range(25)] + [
        row(i, "1111") for i in range(25, 175)
    ]  # 1111: a placeholder
    later = [row(i, "2222") for i in range(175, 395)] + [row(i, "3333") for i in range(395, 594)]
    # the bar rises past 1111's 150 records: a build of all finds none, and an update keeps 1111 alone, as it stays
    assert found(run_of(first + later, name="all")) == [] and found(run_of(first, later, name="two")) == [
        ("phone", "1111", 150)
    ]


def test_a_company_placeholder_leaves_a_person_s_name_and_an_empty_value_or_one_format_compares_as_it_should(tmp_path):
    row = lambda i, **k: dict.fromkeys(COLUMNS) | {"CONT_ID": f"{i:05d}"} | k
    rows = [
        row(i, NYS_CNV_O_NAME_KANA=f"カブシキガイシャヤマダ{i}") for i in range(300)
    ]  # companies, each its own name
    rows += [
        row(i, FULL_NAME_KANA=f"スズキ{i}", NYS_CNV_O_NAME_KANA="ダミーショウジ") for i in range(300, 380)
    ]  # one trade name
    rows += [
        row(901, NYS_CNV_O_NAME_KANA="株式会社", STD_ADDRESS="東京都", BIRTH_DATE="1990-01-02"),  # a legal form alone
        row(
            902,
            NYS_CNV_O_NAME_KANA="トヨタショウジ",
            STD_ADDRESS="東京都千代田区丸の内1-1",
            PHONE_NUM_4="1234",
            BIRTH_DATE="19900102",
        ),
        row(903, BIRTH_DATE="１９９０／０１／０２"),
        row(904, BIRTH_DATE="1990/1/2"),
        row(905, BIRTH_DATE="1990/1/12"),
        row(906, BIRTH_DATE="1990/11/2"),
    ]  # one-digit parts, padded
    pd.DataFrame(rows, columns=COLUMNS).astype("string").to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.records(engine, [tmp_path / "in.parquet"])
    assert ("company_name", "ダミーショウジ") in engine.rows("SELECT field, value FROM placeholders")
    assert engine.value("SELECT COUNT(any_name) FROM records WHERE id >= '00300' AND id < '00380'") == 80  # their own
    births = dict(engine.rows("SELECT id, birth_date FROM records WHERE id >= '00901' AND id <= '00906'"))
    assert births == {
        "00901": "19900102",
        "00902": "19900102",
        "00903": "19900102",
        "00904": "19900102",
        "00905": "19900112",
        "00906": "19901102",
    }
    for sql in method.statements((method.SQL / "match.sql").read_text(encoding="utf-8"))[:2]:  # household, its test
        engine.run(sql)
    pair = "FROM records AS x, records AS y WHERE x.id = '00901' AND y.id = '00902'"
    assert engine.rows(
        f"SELECT gamma_company(x, y), gamma_address(x, y), gamma_birth(x, y), household(x, y) {pair}"
    ) == [(-1, -1, 2, False)]  # nothing to compare is missing, not a disagreement; household is never empty


def test_an_organization_s_name_in_the_person_columns_too_counts_once_as_person_name(tmp_path):
    row = lambda i, **k: dict.fromkeys(COLUMNS) | {"CONT_ID": f"{i:05d}"} | k
    rows = [
        row(1, FULL_NAME_KANA="ｶﾌﾞｼｷｶﾞｲｼｬﾔﾏﾀﾞｼｮｳｼﾞ", NYS_CNV_O_NAME_KANA="ﾔﾏﾀﾞｼｮｳｼﾞ"),  # its legal form on one side
        row(
            2, FULL_NAME_KANA="ヤマダショウジトウキョウシ", NYS_CNV_O_NAME_KANA="ヤマダショウジトウキョウシテン"
        ),  # cut short
        row(3, FULL_NAME_KANA="スズキイチロウ", NYS_CNV_O_NAME_KANA="スズキショウテン"),
    ]  # a person and their shop: two
    pd.DataFrame(rows, columns=COLUMNS).astype("string").to_parquet(tmp_path / "in.parquet", index=False)
    new = nayose_records(tmp_path / "in.parquet")[0].set_index("id")
    sides = {
        i: tuple(None if pd.isna(v) else v for v in new.loc[i, ["person_name", "company_name"]]) for i in new.index
    }
    assert sides == {
        "00001": ("ヤマダショウジ", None),
        "00002": ("ヤマダショウジトウキョウシテン", None),
        "00003": ("スズキイチロウ", "スズキショウテン"),
    }


def test_a_person_s_record_holds_no_company_name_and_an_organization_s_no_person_name(tmp_path):
    row = lambda i, **k: dict.fromkeys(COLUMNS) | {"CONT_ID": f"{i:05d}"} | k
    rows = [
        row(1, PERSON_ORG_CODE="1", FULL_NAME_KANA="ヤマダ タロウ", NYS_CNV_O_NAME_KANA="ヤマダ・タロウ"),  # theirs
        row(2, PERSON_ORG_CODE="1", FULL_NAME_KANA="ヤマダ タロウ", ORG_NAME_KANA="ヤマダ ハナコ"),  # someone else's
        row(3, PERSON_ORG_CODE="1", NYS_CNV_O_NAME_KANA="ヤマダ タロウ"),  # their name in no person column
        row(4, PERSON_ORG_CODE="2", FULL_NAME_KANA="ｶﾌﾞｼｷｶﾞｲｼｬﾔﾏﾀﾞｼｮｳｼﾞ", GIVEN_NAME_KANA="ﾀﾛｳ"),
        row(5, PERSON_ORG_CODE="2", FULL_NAME_KANA="ｶﾌﾞｼｷｶﾞｲｼｬﾔﾏﾀﾞｼｮｳｼﾞ", NYS_CNV_O_NAME_KANA="ﾔﾏﾀﾞｼｮｳｼﾞ"),
        row(6, FULL_NAME_KANA="ヤマダ タロウ", NYS_CNV_O_NAME_KANA="ヤマダ・タロウ"),
    ]  # no code: read by its columns
    pd.DataFrame(rows, columns=COLUMNS).astype("string").to_parquet(tmp_path / "in.parquet", index=False)
    new = nayose_records(tmp_path / "in.parquet")[0].set_index("id")
    fields = ["full_name", "person_name", "given_name", "company_name"]
    got = {i: tuple(None if pd.isna(v) else v for v in new.loc[i, fields]) for i in new.index}
    assert got == {
        "00001": ("ヤマダタロウ", "ヤマダタロウ", None, None),
        "00002": ("ヤマダタロウ", "ヤマダタロウ", None, None),
        "00003": (None, "ヤマダタロウ", None, None),
        "00004": (None, None, None, "カブシキガイシャヤマダショウジ"),
        "00005": (None, None, None, "ヤマダショウジ"),
        "00006": ("ヤマダタロウ", "ヤマダタロウ", None, "ヤマダ・タロウ"),
    }
