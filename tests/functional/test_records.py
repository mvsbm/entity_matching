"""Stage 1 on customers written by hand (mapping.sql, records.sql, and functions.sql's read_value): what each raw value
is read as, which rows are set aside, and which values too many records hold to say anything."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import nayose
from nayose import method
from nayose.engines import DuckDB
from nayose.procedures import procedures
from scripts import generate
from tests.helpers import check_recorded, customer, digest, fields_of, records_of, write

MAPPING = (method.HERE / "mapping.sql").read_text(encoding="utf-8")

# ---------- a value ----------

TEXT = [
    "ヤマダタロウ",
    "ヤマダ　タロウ",
    " サトウ",
    "サトウ ",
    "ﾔﾏﾀﾞ",
    "Ｓｕｚｕｋｉ",
    "①",
    "😀",
    "plain",
    " plain",
    "ア　",
]
BLANK_OR_BROKEN = [
    "",
    None,
    " ",
    "  ",
    "　",
    "NULL",
    " NULL ",
    "－",
    "�",
    "譁ｰ縺励＞",
    "abc\x01",
    "タ\u200bナカ",
    "a\tb",
    "東京" * 100,
]
NUMBERS = ["１２.０", "12345.0", "1.23457E+11", "100", "3.5"]
LISTS = [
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
]
VALUES = [*TEXT, *BLANK_OR_BROKEN, *NUMBERS, *LISTS]  # every kind of value the intake treats apart


def test_each_value_is_read_as_recorded() -> None:
    engine = DuckDB()
    nayose.stage(engine, "functions")
    given = {"nulls": method.null_regex(method.config()["input"]["nulls"]), "values": VALUES}
    sql = "SELECT read_value(v, @numeric, @nulls) FROM UNNEST(@values) AS v WITH OFFSET AS i ORDER BY i"

    read = {
        column: [[value, x] for value, (x,) in zip(VALUES, engine.rows(sql, given | {"numeric": numeric}), strict=True)]
        for column, numeric in {"text": False, "numbers": True}.items()
    }

    check_recorded("read_value", read)


@pytest.mark.parametrize("written", ["19900102", "1990-01-02", "１９９０／０１／０２", "1990/1/2"])
def test_a_birth_date_is_one_day_however_it_is_written(tmp_path: Path, written: str) -> None:
    engine = records_of(tmp_path, [customer(1, BIRTH_DATE=written)])

    assert fields_of(engine, "birth_date") == {"00001": ("19900102",)}


@pytest.mark.parametrize(("written", "day"), [("1990/1/12", "19900112"), ("1990/11/2", "19901102")])
def test_a_month_or_day_of_one_digit_is_padded(tmp_path: Path, written: str, day: str) -> None:
    engine = records_of(tmp_path, [customer(1, BIRTH_DATE=written)])

    assert fields_of(engine, "birth_date") == {"00001": (day,)}


def test_a_space_that_unicode_s_normal_form_makes_is_stripped_from_a_name(tmp_path: Path) -> None:
    """U+00A0 and U+2000 to U+200A are spaces only once they are normalized."""
    name, converted = "ヤマダ\N{NO-BREAK SPACE}タロウ", "ヤマダ\N{EM SPACE}タロウ"

    engine = records_of(tmp_path, [customer(1, FULL_NAME_KANA=name, NYS_CNV_O_NAME_KANA=converted)])

    ((person, anyone),) = fields_of(engine, "person_name", "any_name").values()
    assert person == "ヤマダタロウ"
    assert " " not in anyone


# ---------- the names of a person, and of an organization ----------


@pytest.mark.parametrize(
    ("columns", "person_name", "company_name"),
    [
        pytest.param(
            dict(FULL_NAME_KANA="ｶﾌﾞｼｷｶﾞｲｼｬﾔﾏﾀﾞｼｮｳｼﾞ", NYS_CNV_O_NAME_KANA="ﾔﾏﾀﾞｼｮｳｼﾞ"),
            *("ヤマダショウジ", None),
            id="one organization, its legal form on one side",
        ),
        pytest.param(
            dict(FULL_NAME_KANA="ヤマダショウジトウキョウシ", NYS_CNV_O_NAME_KANA="ヤマダショウジトウキョウシテン"),
            *("ヤマダショウジトウキョウシテン", None),
            id="one organization, cut short on one side",
        ),
        pytest.param(
            dict(FULL_NAME_KANA="スズキイチロウ", NYS_CNV_O_NAME_KANA="スズキショウテン"),
            *("スズキイチロウ", "スズキショウテン"),
            id="a person and their shop",
        ),
    ],
)
def test_a_name_in_both_columns_counts_once(
    tmp_path: Path, columns: dict[str, str], person_name: str, company_name: str | None
) -> None:
    engine = records_of(tmp_path, [customer(1, **columns)])

    assert fields_of(engine, "person_name", "company_name") == {"00001": (person_name, company_name)}


@pytest.mark.parametrize(
    ("columns", "names"),  # full, person's, given, company's
    [
        pytest.param(
            dict(PERSON_ORG_CODE="1", FULL_NAME_KANA="ヤマダ タロウ", NYS_CNV_O_NAME_KANA="ヤマダ・タロウ"),
            ("ヤマダタロウ", "ヤマダタロウ", None, None),
            id="a person, their name again as a company's",
        ),
        pytest.param(
            dict(PERSON_ORG_CODE="1", FULL_NAME_KANA="ヤマダ タロウ", ORG_NAME_KANA="ヤマダ ハナコ"),
            ("ヤマダタロウ", "ヤマダタロウ", None, None),
            id="a person, someone else's name as a company's",
        ),
        pytest.param(
            dict(PERSON_ORG_CODE="1", NYS_CNV_O_NAME_KANA="ヤマダ タロウ"),
            (None, "ヤマダタロウ", None, None),
            id="a person, named in a company's column alone",
        ),
        pytest.param(
            dict(PERSON_ORG_CODE="2", FULL_NAME_KANA="ｶﾌﾞｼｷｶﾞｲｼｬﾔﾏﾀﾞｼｮｳｼﾞ", GIVEN_NAME_KANA="ﾀﾛｳ"),
            (None, None, None, "カブシキガイシャヤマダショウジ"),
            id="an organization, named in a person's column",
        ),
        pytest.param(
            dict(PERSON_ORG_CODE="2", FULL_NAME_KANA="ｶﾌﾞｼｷｶﾞｲｼｬﾔﾏﾀﾞｼｮｳｼﾞ", NYS_CNV_O_NAME_KANA="ﾔﾏﾀﾞｼｮｳｼﾞ"),
            (None, None, None, "ヤマダショウジ"),
            id="an organization, named in both",
        ),
        pytest.param(
            dict(FULL_NAME_KANA="ヤマダ タロウ", NYS_CNV_O_NAME_KANA="ヤマダ・タロウ"),
            ("ヤマダタロウ", "ヤマダタロウ", None, "ヤマダ・タロウ"),
            id="no code: read by its columns",
        ),
    ],
)
def test_person_org_code_says_whose_name_it_is(
    tmp_path: Path, columns: dict[str, str], names: tuple[str | None, ...]
) -> None:
    """A person's record holds no company's name, and an organization's no person's."""
    engine = records_of(tmp_path, [customer(1, **columns)])

    assert fields_of(engine, "full_name", "person_name", "given_name", "company_name") == {"00001": names}


# ---------- a batch with a bit of everything ----------


@pytest.fixture(scope="module")
def mixed(tmp_path_factory: pytest.TempPathFactory) -> DuckDB:
    """Return the run of a batch written by hand: 270 ordinary customers, 70 of whom share a dummy phone, and one of
    each case the intake puts right or sets aside."""
    rows = [
        customer(
            i,
            FULL_NAME_KANA=f"サトウ{chr(0x30A2 + i % 40)}{i}",
            PHONE_NUM_4="0000" if i < 70 else f"{i:04d}",
            CIF_ID=f"{10_000_000 + i}",
            STD_ADDRESS=f"千代田区丸の内{i % 9 + 1}丁目{i % 7 + 1}番地{i % 5 + 1}号 ビル{i}F",
        )
        for i in range(270)
    ]
    rows += [
        customer(
            300,
            FULL_NAME_KANA="　 ",
            O_PERSON_NAME_KANA="すずき はなこ",
            PHONE_NUM_4="０３-１２３４",
            POST_CD="100-0005",
        ),
        customer(301, LAST_NAME_KANA="ﾀﾅｶ", GIVEN_NAME_KANA="ｲﾁﾛｳ", ORIGINAL_ADDRESS="東京都港区六本木6丁目10番1号"),
        customer(
            302,
            FULL_NAME_KANA="株式会社ヤマダショウジ",
            NYS_CNV_O_NAME_KANA="株式会社ヤマダショウジ",
            PERSON_ORG_CODE="2",
        ),
        customer(303, FULL_NAME_KANA="ヤマダタロウ", NYS_CNV_O_NAME_KANA="ヤマダタロウ", PERSON_ORG_CODE="１ "),
        customer(304, NYS_CNV_O_NAME_KANA="カ)サトウショウテン"),
        customer(305, FULL_NAME_KANA="イトウジロウ", BIRTH_DATE="19900101"),
        customer(305, FULL_NAME_KANA="イトウジロウ", BIRTH_DATE="19900102"),
        customer(306, FULL_NAME_KANA="カトウケン"),
        customer(306, FULL_NAME_KANA="カトウケン"),
        customer(0, FULL_NAME_KANA="ナナシ") | {"CONT_ID": "  "},
    ]
    return records_of(tmp_path_factory.mktemp("mixed"), rows)


def test_every_field_of_the_mixed_batch_is_as_recorded(mixed: DuckDB) -> None:
    """Field by field, with the copies of a name that the keys and the comparisons read."""
    records = mixed.frame(
        "SELECT * EXCEPT (batch, person_name__kana_fold_letters_lo, person_name__kana_fold_letters_hi) "
        "FROM records ORDER BY id"
    )

    check_recorded("handmade_records", digest(records))


@pytest.mark.parametrize(
    ("record", "field", "value"),
    [
        pytest.param("00000", "addresses__address", ["千代田区丸の内1-1-1"], id="an address's numbers joined"),
        pytest.param("00300", "person_name", "スズキハナコ", id="the next column where one is blank, in katakana"),
        pytest.param("00301", "person_name", "タナカイチロウ", id="a name's halves joined, in full width"),
        pytest.param("00302", "company_name", "株式会社ヤマダショウジ", id="an organization's name"),
        pytest.param("00302", "full_name", None, id="an organization's name is no person's"),
        pytest.param("00303", "full_name", "ヤマダタロウ", id="a person's name, the code in full width"),
        pytest.param("00303", "company_name", None, id="a person's name is no company's"),
    ],
)
def test_a_field_of_the_mixed_batch(mixed: DuckDB, record: str, field: str, value: object) -> None:
    assert fields_of(mixed, field)[record] == (value,)


def test_a_value_too_many_records_share_is_a_placeholder_read_as_missing(mixed: DuckDB) -> None:
    phones = fields_of(mixed, "phone")

    assert mixed.rows("SELECT field, value FROM placeholders") == [("phone", "0000")]
    assert {phones[f"{i:05d}"] for i in range(70)} == {(None,)}


def test_rows_without_an_id_or_with_one_id_and_two_contents_are_set_aside(mixed: DuckDB) -> None:
    """As the file gave them, so that people can put them right and add them again. Rows alike are one record."""
    aside = mixed.rows("SELECT CONT_ID, reason FROM set_aside")

    assert sorted(aside) == [
        ("  ", "no ID"),
        ("00305", "the same ID with different content"),
        ("00305", "the same ID with different content"),
    ]
    assert "00306" in fields_of(mixed, "id")


# ---------- the rows of a batch ----------


def test_the_rest_of_a_batch_is_kept_where_a_row_has_no_id(tmp_path: Path) -> None:
    rows = [customer(i, FULL_NAME_KANA="ヤマダタロウ") | {"CONT_ID": x} for i, x in enumerate(["", "  ", "a1", "a2"])]

    engine = records_of(tmp_path, rows)

    assert sorted(fields_of(engine, "id")) == ["a1", "a2"]
    assert engine.rows("SELECT reason, COUNT(*) FROM set_aside GROUP BY reason") == [("no ID", 2)]


def test_rows_of_an_id_that_differ_in_a_column_no_field_reads_are_one_record(tmp_path: Path) -> None:
    rows = pd.DataFrame([customer(1, FULL_NAME_KANA="ヤマダタロウ")] * 2).assign(SOURCE_SYSTEM=["x", "y"])
    rows.astype("string").to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()

    nayose.records(engine, [tmp_path / "in.parquet"])

    assert list(fields_of(engine, "id")) == ["00001"]
    assert engine.rows("SELECT * FROM set_aside") == []
    assert "SOURCE_SYSTEM" in dict(engine.columns("set_aside")), "a row set aside keeps every column of the file"


def test_the_id_is_read_from_the_column_config_toml_names(monkeypatch: pytest.MonkeyPatch) -> None:
    config = method.config()
    monkeypatch.setattr(method, "config", lambda: config | {"input": config["input"] | {"id": "KEY"}})

    sql = "\n".join(method.stage_statements("records"))

    assert "read_value(given_row.`KEY`, TRUE, @nulls)" in sql
    assert "given_row.CONT_ID" not in sql


# ---------- placeholders, from batch to batch ----------


def phones(numbers: range, phone: str | None = None) -> list[dict[str, object]]:
    """Return a customer for each number, all with one phone, or each with their own."""
    return [customer(i, FULL_NAME_KANA=f"サトウ{i}", PHONE_NUM_4=phone or f"{i + 1:04d}") for i in numbers]


def placeholders(engine: DuckDB) -> list[tuple[str, str, int]]:
    """Return each placeholder of a run: its field, its value and how many records hold it."""
    found: list[tuple[str, str, int]] = engine.rows("SELECT field, value, n FROM placeholders ORDER BY field, value")
    return found


FIRST = [*phones(range(300)), *phones(range(300, 3000), "0000")]  # 2,700 records share 0000
BATCH = phones(range(3000, 3100), "1111")  # 100 share 1111: under the bar, which 0000's records raise


def test_an_update_finds_the_placeholders_a_build_of_every_record_finds(tmp_path: Path) -> None:
    updated, whole = records_of(tmp_path, FIRST, BATCH), records_of(tmp_path, FIRST + BATCH)

    assert placeholders(updated) == [("phone", "0000", 2700)]
    assert placeholders(whole) == [("phone", "0000", 2700)]


def test_a_batch_given_twice_changes_nothing(tmp_path: Path) -> None:
    engine = records_of(tmp_path, FIRST + BATCH)
    every_field = "SELECT * EXCEPT (batch) FROM records ORDER BY id"
    records, held = engine.rows(every_field), placeholders(engine)

    nayose.records(engine, [tmp_path / "batch.parquet"])

    assert engine.rows(every_field) == records
    assert placeholders(engine) == held


def test_a_phone_s_records_are_counted_by_customer_id_also_once_the_id_is_blanked(tmp_path: Path) -> None:
    """100 records of the phone 5555 share a customer ID, so they are one customer's, and 5555 is no placeholder. The ID
    is one itself, and is stored as missing: the same batch again must still read the records as one customer's."""
    dummy = [row | {"CIF_ID": "99999999"} for row in [*phones(range(100), "5555"), *phones(range(100, 3000))]]
    rest = [row | {"CIF_ID": f"{i:08d}"} for i, row in enumerate(phones(range(3000, 6000)), start=3000)]
    engine = records_of(tmp_path, dummy + rest)

    assert placeholders(engine) == [("customer_id", "99999999", 3000)]

    nayose.records(engine, [tmp_path / "batch.parquet"])

    assert placeholders(engine) == [("customer_id", "99999999", 3000)]


def test_a_placeholder_stays_one_though_later_batches_raise_the_bar(tmp_path: Path) -> None:
    """The records of 2222 and 3333 raise it past 1111's 150. A build of every record finds no placeholder, and an
    update keeps the one it had: its records were stored without the phone."""
    first = [*phones(range(25)), *phones(range(25, 175), "1111")]
    later = [*phones(range(175, 395), "2222"), *phones(range(395, 594), "3333")]

    assert placeholders(records_of(tmp_path, first + later)) == []
    assert placeholders(records_of(tmp_path, first, later)) == [("phone", "1111", 150)]


def test_a_dummy_phone_is_no_evidence_wherever_a_list_holds_it(tmp_path: Path) -> None:
    """The first batch holds 0000 on 60 records, too few to blank it. The update brings the rest, and blanks both's."""
    own = [f"{i + 1:04d}" for i in range(3000)]
    lists = [[own[i], "0000"] if i % 2 else ["0000", own[i]] for i in range(60, 2760)]
    path = tmp_path / "in.parquet"
    engine = DuckDB()
    for batch in ([["0000", x] for x in own[:60]], lists):
        ids = [f"{len(batch)}-{i}" for i in range(len(batch))]
        names = [f"サトウ{i}" for i in ids]
        pq.write_table(pa.table({"CONT_ID": ids, "FULL_NAME_KANA": names, "PHONE_NUM_4": batch}), path)
        nayose.records(engine, [path])

    assert placeholders(engine) == [("phone", "0000", 2760)]
    assert engine.rows("SELECT ARRAY_LENGTH(phones), COUNT(*) FROM records GROUP BY 1") == [(1, 2760)]
    assert fields_of(engine, "phone", "phones")["60-7"] == ("0008", ["0008"])


def test_a_dummy_company_name_leaves_the_person_s_own(tmp_path: Path) -> None:
    companies = [customer(i, NYS_CNV_O_NAME_KANA=f"カブシキガイシャヤマダ{i}") for i in range(300)]
    people = [customer(i, FULL_NAME_KANA=f"スズキ{i}", NYS_CNV_O_NAME_KANA="ダミーショウジ") for i in range(300, 380)]

    engine = records_of(tmp_path, companies + people)

    assert ("company_name", "ダミーショウジ", 80) in placeholders(engine)
    assert engine.value("SELECT COUNT(any_name) FROM records WHERE id >= '00300'") == len(people)


def test_a_field_with_nothing_to_compare_is_missing_not_a_disagreement(tmp_path: Path) -> None:
    """A company named by its legal form alone, at an address of a prefecture alone, beside a whole record."""
    engine = records_of(
        tmp_path,
        [
            customer(1, NYS_CNV_O_NAME_KANA="株式会社", STD_ADDRESS="東京都", BIRTH_DATE="1990-01-02"),
            customer(
                2,
                NYS_CNV_O_NAME_KANA="トヨタショウジ",
                STD_ADDRESS="東京都千代田区丸の内1-1",
                PHONE_NUM_4="1234",
                BIRTH_DATE="19900102",
            ),
        ],
    )
    for sql in method.stage_statements("match")[:2]:  # the functions that tell a household
        engine.run(sql)

    levels = engine.rows(
        "SELECT gamma_company(x, y), gamma_address(x, y), gamma_birth(x, y), household(x, y) "
        "FROM records AS x, records AS y WHERE x.id = '00001' AND y.id = '00002'"
    )

    assert levels == [(-1, -1, 2, False)]


# ---------- the file itself ----------


@pytest.fixture(scope="module")
def as_prod_writes_it(tmp_path_factory: pytest.TempPathFactory) -> DuckDB:
    """Return the run of a wide file: phones and customer IDs are lists, and most columns are lacking."""
    path = tmp_path_factory.mktemp("lists") / "real.parquet"
    pd.DataFrame(
        {
            "CONT_ID": ["1", "2", "3", "4", "5"],
            "NYS_CNV_P_NAME_KANA": ["ヤマダタロウ", None, None, "株式会社ヤマダショウジ", "スズキイチロ"],
            "FULL_NAME_KANA": [None, None, None, None, "スズキイチロウ"],
            "NYS_CNV_O_NAME_KANA": [None, "ヤマダショウジ", None, None, None],
            "PHONE_NUM": [
                [None, "09012345678"],
                ["0312345678", "0398765432"],
                None,
                None,
                ["03-1234-5678", "0312345678"],  # one number, written two ways
            ],
            "CIF_ID": [[12345678901], None, [None], None, None],  # numbers
            "POST_CD": ["1000005", None, None, None, None],  # a list column given plain
            "BIRTH_DT": ["19900102", None, None, None, None],
        }
    ).to_parquet(path, index=False)
    engine = DuckDB()
    nayose.records(engine, [path])
    return engine


def test_a_record_holds_each_number_of_its_list_once_in_its_order(as_prod_writes_it: DuckDB) -> None:
    assert fields_of(as_prod_writes_it, "phone", "phones") == {
        "1": ("09012345678", ["09012345678"]),
        "2": ("0312345678", ["0312345678", "0398765432"]),
        "3": (None, []),
        "4": (None, []),
        "5": ("0312345678", ["0312345678"]),
    }


def records_in(folder: Path, **columns: Sequence[object]) -> DuckDB:
    """Return the run of a file of these columns."""
    pq.write_table(pa.table(columns), folder / "in.parquet")
    engine = DuckDB()
    nayose.records(engine, [folder / "in.parquet"])
    return engine


def test_an_item_of_each_address_column_is_one_address(tmp_path: Path) -> None:
    """The address as typed stands in for a standard one that the same address lacks, not for another address's."""
    engine = records_in(
        tmp_path,
        CONT_ID=["1"],
        STD_ADDRESS=[[None, "大阪府大阪市北区梅田2-2"]],
        ORIGINAL_ADDRESS=[["東京都港区芝1-1", "梅田2-2"]],
        POST_CD=[["1050014", None]],
    )

    held = fields_of(engine, "addresses", "postal_codes")

    assert held["1"] == (["東京都港区芝1-1", "大阪府大阪市北区梅田2-2"], ["1050014"])


def test_the_last_four_digits_stand_in_only_for_a_record_without_a_whole_number(tmp_path: Path) -> None:
    engine = records_in(
        tmp_path,
        CONT_ID=["1", "2"],
        PHONE_NUM=[["0312345678", None], None],
        PHONE_NUM_4=[["5678", "4321"], ["5678", "4321"]],
    )

    assert fields_of(engine, "phones") == {"1": (["0312345678"],), "2": (["5678", "4321"],)}


@pytest.mark.parametrize("empty", [None, "", "-"])
def test_a_whole_number_counts_wherever_it_stands_in_the_list(tmp_path: Path, empty: str | None) -> None:
    engine = records_in(tmp_path, CONT_ID=["1"], PHONE_NUM=[[empty, "0312345678"]], PHONE_NUM_4=[["4321", "5678"]])

    assert fields_of(engine, "phones") == {"1": (["0312345678"],)}


@pytest.mark.parametrize(
    "written",
    [
        "1990-01-02 00:00:00",
        "1990/1/2 0:00",
        "1990-01-02T00:00:00.000",
        pd.Timestamp("1990-01-02"),
        date(1990, 1, 2),
        19900102,
    ],
)
def test_a_birth_date_is_read_whatever_its_column_s_type_and_without_its_time(tmp_path: Path, written: object) -> None:
    engine = records_in(tmp_path, CONT_ID=["1"], BIRTH_DT=[written])

    assert fields_of(engine, "birth_date") == {"1": ("19900102",)}


def test_an_id_and_a_code_stored_as_numbers_are_read_as_their_digits(tmp_path: Path) -> None:
    """A column that a tool wrote as decimals, for its missing values, gives the same digits."""
    engine = records_in(
        tmp_path,
        CONT_ID=[1000000151, 1000000152],
        PERSON_ORG_CODE=[2.0, None],
        NYS_CNV_P_NAME_KANA=["ヤマダ", "サトウ"],
    )

    assert fields_of(engine, "person_name", "company_name") == {
        "1000000151": (None, "ヤマダ"),
        "1000000152": ("サトウ", None),
    }


def test_two_rows_of_an_id_are_one_record_only_if_their_lists_are_the_same(tmp_path: Path) -> None:
    lists = [["0311111111"], ["0311111111"], ["0322222222"], ["0322222222", "0333333333"], ["0344444444"]]

    engine = records_in(tmp_path, CONT_ID=["1", "1", "2", "2", "3"], PHONE_NUM=lists)

    assert fields_of(engine, "phones") == {"1": (["0311111111"],), "3": (["0344444444"],)}
    assert engine.rows("SELECT CONT_ID, reason FROM set_aside") == [("2", "the same ID with different content")] * 2


def test_a_list_s_number_is_read_as_text_and_a_plain_value_as_a_list_of_one(as_prod_writes_it: DuckDB) -> None:
    fields = fields_of(as_prod_writes_it, "customer_id", "postal_code", "birth_date")

    assert fields["1"] == ("12345678901", "1000005", "19900102")
    assert fields["3"] == (None, None, None)


def test_a_generated_record_holds_its_current_value_among_the_others(tmp_path: Path) -> None:
    """A second draw gives the others, so the current values are those of a population without them."""
    spec = replace(generate.load_spec()[0], entities=300)
    several = generate.generate(spec, *generate.load_reference())

    generate.check(spec, several)

    alone = generate.population(entities=300, more={})
    addresses = several.df[["STD_ADDRESS", "POST_CD"]].dropna()
    assert alone.df.equals(several.current)
    assert several.df["PHONE_NUM_4"].dropna().str.len().max() > 1
    assert addresses["STD_ADDRESS"].str.len().equals(addresses["POST_CD"].str.len())  # item n of each is one address
    several.df.to_parquet(tmp_path / "in.parquet", index=False)
    engine = DuckDB()
    nayose.records(engine, [tmp_path / "in.parquet"])
    assert engine.value("SELECT MAX(ARRAY_LENGTH(phones)) FROM records") > 1


def test_a_name_goes_to_its_own_field_whichever_column_holds_it(as_prod_writes_it: DuckDB) -> None:
    """The column for a person's converted name holds organizations' too, written with their legal form."""
    assert fields_of(as_prod_writes_it, "person_name", "company_name") == {
        "1": ("ヤマダタロウ", None),
        "2": (None, "ヤマダショウジ"),
        "3": (None, None),
        "4": (None, "株式会社ヤマダショウジ"),
        "5": ("スズキイチロウ", None),
    }


def test_each_column_of_a_file_has_a_name_of_its_own(tmp_path: Path) -> None:
    """DuckDB and BigQuery read TEL and tel as one name. A column the file lacks is added, empty."""
    file = pa.table({"id": ["1"], "TEL": ["0311112222"], "tel": ["09033334444"], "": ["c"]})
    pq.write_table(file, tmp_path / "in.parquet")
    engine = DuckDB()

    engine.read_parquet("input", [tmp_path / "in.parquet"], ["CIF_ID"])

    assert [name for name, _ in engine.columns("input")] == ["id", "TEL", "tel_2", "column_4", "CIF_ID"]
    assert engine.rows("SELECT * FROM input") == [("1", "0311112222", "09033334444", "c", None)]


def test_text_that_is_not_utf_8_is_refused(tmp_path: Path) -> None:
    """BigQuery's load refuses it too. Read as something else, a name would be lost without a word."""
    shift_jis = "ヤマダ".encode("cp932")
    offsets = np.array([0, len(shift_jis)], np.int32).tobytes()
    name = pa.Array.from_buffers(pa.string(), 1, [None, pa.py_buffer(offsets), pa.py_buffer(shift_jis)])
    pq.write_table(pa.table({"id": ["a"], "name": name}), tmp_path / "in.parquet")
    engine = DuckDB()
    engine.read_parquet("input", [tmp_path / "in.parquet"])  # it is read where it lies, so not yet

    with pytest.raises(Exception, match=r"(?i)utf-?8"):
        engine.rows("SELECT * FROM input")


# ---------- the mapping ----------


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("CREATE OR REPLACE TABLE mapped AS SELECT 1 AS id;", id="a table that isn't temporary"),
        pytest.param("/* kept */ INSERT INTO records SELECT * FROM mapped;", id="a write"),
        pytest.param(
            "CREATE OR REPLACE TEMP TABLE helper AS SELECT 1 AS x; DELETE FROM decisions WHERE TRUE;",
            id="two statements on a line",
        ),
        pytest.param("WITH gone AS (SELECT 1 AS x)\nDELETE FROM decisions WHERE TRUE;", id="a write after a WITH"),
        pytest.param("CREATE TEMP FUNCTION blank(v STRING) AS (v IS NULL);", id="a function"),
        pytest.param("CREATE OR REPLACE TEMP TABLE Placeholders AS SELECT 'x' AS v;", id="a method's table's name"),
        pytest.param("CREATE OR REPLACE TEMP TABLE given AS SELECT 1 AS v;", id="the name of people's decisions"),
        pytest.param("CREATE OR REPLACE TEMP TABLE helper AS SELECT 1 AS x;  # a note", id="a # comment"),
        pytest.param("SELECT 1 AS x;\n# the end", id="a # comment at the end"),
        pytest.param("/* a note;\n*/\nSELECT 1 AS x;", id="a comment that ends a statement"),
        pytest.param("SELECT [1, 2][1] AS second;", id="an item by a bare number, which BigQuery counts from 0"),
    ],
)
def test_a_mapping_that_does_more_than_map_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, statement: str
) -> None:
    """By the deploy, and by a job, before it reads the file (there is none here) or writes anything."""
    mapping = tmp_path / "mapping.sql"
    mapping.write_text(f"{MAPPING}\n{statement}\n", encoding="utf-8")
    monkeypatch.setenv("NAYOSE_MAPPING", str(mapping))
    engine = DuckDB()

    with pytest.raises(method.InputError, match=r"^mapping\.sql: "):
        procedures("p.run", mapping)
    with pytest.raises(method.InputError, match=r"^mapping\.sql: "):
        nayose.records(engine, [tmp_path / "none.parquet"])

    assert engine.con.execute("SELECT table_name FROM duckdb_tables()").fetchall() == []


@pytest.mark.parametrize(
    "statement",
    [
        pytest.param("SELECT IF(COUNT(*) = 0, ERROR('no records'), 0) FROM mapped;  -- a note", id="a check"),
        pytest.param("/* the customer's ID, see #3 @x */ SELECT 1 AS x;", id="a block comment with a # in it"),
        pytest.param("SELECT [1, 2][SAFE_OFFSET(0)] AS a, [1][ORDINAL(1)] AS b;", id="an item by its place"),
        pytest.param("SELECT PARSE_JSON('{}')['k'] AS d;", id="a JSON value by its name"),
    ],
)
def test_a_mapping_may_hold_checks_of_its_own(tmp_path: Path, statement: str) -> None:
    mapping = tmp_path / "mapping.sql"
    mapping.write_text(f"{MAPPING}\n{statement}\n", encoding="utf-8")

    method.check_mapping(mapping)

    assert len(method.stage_statements("mapping", mapping)) == len(method.statements(MAPPING)) + 1


def test_a_mapping_s_values_are_read_past_an_apostrophe_in_a_comment(tmp_path: Path) -> None:
    mapping = tmp_path / "mapping.sql"
    mapping.write_text(
        MAPPING.replace("TEMP TABLE mapped", "TEMPORARY TABLE mapped")
        + "\n/* the customer's ID */ SELECT read_value(CONT_ID, TRUE, @nulls) AS id, 'a' AS w FROM input;\n",
        encoding="utf-8",
    )

    (build,) = [sql for sql in procedures("p.run", mapping) if "PROCEDURE `p.run`.build(" in sql]

    assert "read_value(CONT_ID, TRUE, v_nulls) AS id, 'a' AS w FROM `p.run`.input" in build
    assert "@nulls" not in build


def test_a_file_s_columns_may_come_in_any_order(tmp_path: Path) -> None:
    path = write(tmp_path / "in.parquet", [customer(1, FULL_NAME_KANA="ヤマダタロウ", PHONE_NUM_4="1234")])
    table = pq.read_table(path)
    pq.write_table(table.select(table.column_names[::-1]), path)
    engine = DuckDB()

    nayose.records(engine, [path])

    assert fields_of(engine, "person_name", "phone") == {"00001": ("ヤマダタロウ", "1234")}
