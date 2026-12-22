"""The functions the SQL calls by name. Each has twins that must answer alike: the comparisons are rapidfuzz on
DuckDB and JavaScript (comparisons.js) on BigQuery, and DuckDB's own where a character is a byte."""

import hashlib
import json
import random
import unicodedata
from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import py_mini_racer
import pytest

from nayose.engines import BUILT_IN, COMPARISONS_JS, FUNCTIONS, DuckDB, duckdb_sql
from nayose.procedures import IN_SQL
from scripts.generate import Generated
from tests.helpers import check_recorded, customer, records_of, short_hash

KANA = "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワヲンガギグゲゴー"
LATIN = "abcdefgh0123"
# a threshold every pair passes, so each score is exact: for a similarity (True), and for a distance
EXACT = {True: "0", False: "99"}


@pytest.fixture(scope="module")
def duckdb() -> Iterator[DuckDB]:
    """Return an engine with no run in it: its functions alone."""
    engine = DuckDB()
    yield engine
    engine.close()


def typed_twice(n: int) -> list[tuple[str, str]]:
    """Return n pairs of words: most are a word and the same with up to three typos, the rest two words apart."""
    draw = random.Random(0)

    def word(letters: str) -> str:
        return "".join(draw.choice(letters) for _ in range(draw.randint(0, 9)))

    pairs = []
    for _ in range(n):
        letters = KANA if draw.random() < 0.7 else LATIN
        first = word(letters)
        again = list(first)
        for _ in range(draw.randint(0, 3)):
            add_a_typo(again, letters, draw)
        pairs.append((first, "".join(again) if draw.random() < 0.8 else word(letters)))
    return pairs


def add_a_typo(word: list[str], letters: str, draw: random.Random) -> None:
    """Change a letter of the word, swap two neighbours, drop one or add one."""
    kind = draw.random()
    if kind < 0.3 and word:
        word[draw.randrange(len(word))] = draw.choice(letters)
    elif kind < 0.5 and len(word) > 1:
        i = draw.randrange(len(word) - 1)
        word[i], word[i + 1] = word[i + 1], word[i]
    elif kind < 0.7 and word:
        del word[draw.randrange(len(word))]
    else:
        word.insert(draw.randrange(len(word) + 1), draw.choice(letters))


def put(engine: DuckDB, table: str, pairs: list[tuple[str, str]]) -> None:
    """Make the pairs a table: i, a and b."""
    engine.con.register(table, pd.DataFrame(pairs, columns=["a", "b"], dtype="string").assign(i=range(len(pairs))))


def test_each_comparison_scores_as_recorded_to_the_last_bit(duckdb: DuckDB) -> None:
    put(duckdb, "typed", typed_twice(5_000))
    scores = {}
    for name, (is_similarity, _) in FUNCTIONS.items():
        for threshold in ("", "0.8", "0.95") if is_similarity else ("", "1", "2"):
            sql = f"SELECT cl_{name}_cut(a, b, {threshold or EXACT[is_similarity]}) FROM typed ORDER BY i"
            scores[f"{name} {threshold}".strip()] = short_hash(repr(duckdb.con.execute(sql).fetchall()))

    check_recorded("comparisons", scores)


@pytest.mark.parametrize("name", IN_SQL)
def test_a_distance_of_one_in_sql_answers_as_the_comparison_does(duckdb: DuckDB, name: str) -> None:
    """BigQuery answers a threshold below 2 in SQL (IN_SQL), with no JavaScript call: the birth date's, the customer
    ID's and the phone's one digit off."""
    pairs = [*typed_twice(20_000), ("", ""), ("", "a"), ("ab", "ba"), ("abc", "acb"), ("1", "12"), ("12", "1")]
    put(duckdb, "typed", pairs)

    in_sql = duckdb_sql(f"SELECT a, b, ({IN_SQL[name]}) <= 1 AS near FROM typed")
    differ = f"SELECT a, b FROM ({in_sql}) WHERE near IS DISTINCT FROM cl_{name}_cut(a, b, 1) <= 1"

    assert duckdb.con.execute(differ).fetchall() == []


def test_javascript_scores_as_rapidfuzz_does(duckdb: DuckDB) -> None:
    """BigQuery's own function (BUILT_IN) needs BigQuery: deploy/compare_engines.py compares it there."""
    pairs = typed_twice(20_000)
    put(duckdb, "typed", pairs)
    v8 = py_mini_racer.MiniRacer()
    v8.eval(COMPARISONS_JS.read_text(encoding="utf-8"))

    for name in FUNCTIONS.keys() - BUILT_IN.keys():
        script = f"JSON.stringify({json.dumps(pairs, ensure_ascii=False)}.map(([a, b]) => {name}(a, b)))"
        javascript = json.loads(str(v8.eval(script)))
        sql = f"SELECT cl_{name}_cut(a, b, {EXACT[FUNCTIONS[name][0]]}) FROM typed ORDER BY i"
        rapidfuzz = [score for (score,) in duckdb.con.execute(sql).fetchall()]

        assert [x for x in zip(pairs, javascript, rapidfuzz, strict=True) if x[1] != x[2]] == [], name


def test_duckdb_s_own_comparisons_answer_as_rapidfuzz_does(duckdb: DuckDB) -> None:
    """They count bytes, so they are called only where both words are a byte a character: records.sql keeps such a copy
    of a kana name, letter for letter."""
    pairs = typed_twice(5_000)
    one_byte = str.maketrans({chr(0x30A0 + i): chr(1 + i) for i in range(96)})
    pairs += [(a.translate(one_byte), b.translate(one_byte)) for a, b in pairs if a and b and set(a + b) <= set(KANA)]
    pairs += [("", ""), ("", "a"), ("abc", "abd"), ("ab", "abc"), ("0312", "0321"), ("1", "12")]
    put(duckdb, "typed", pairs)

    for name, (is_similarity, _) in FUNCTIONS.items():
        exact, passes = EXACT[is_similarity], ">=" if is_similarity else "<="
        for threshold in ("0.75", "0.95") if is_similarity else ("1", "2"):
            differ = f"""SELECT a, b FROM typed
                WHERE cl_{name}_cut(a, b, {exact}) IS DISTINCT FROM twin_{name}_cut(a, b, {exact})
                OR (cl_{name}_cut(a, b, {threshold}) {passes} {threshold})
                IS DISTINCT FROM (twin_{name}_cut(a, b, {threshold}) {passes} {threshold})"""
            assert duckdb.con.execute(differ).fetchall() == [], name

    asked_of_duckdb = "strlen(a) = length(a) AND strlen(b) = length(b) AND a <> '' AND b <> ''"
    ((n,),) = duckdb.con.execute(f"SELECT COUNT(*) FROM typed WHERE {asked_of_duckdb}").fetchall()
    assert n > 1_000, "too few words of a byte a character to say anything"


VALUES = ["サトウ", "", None, "12345", "ｶﾌﾞｼｷｶﾞｲｼｬ", "㈱ヤマダ"]


def test_the_hash_is_the_first_60_bits_of_md5(duckdb: DuckDB) -> None:
    """Every sample, and every order by hash, reads it: it must be the same on both engines."""
    rows = duckdb.con.execute("SELECT er_hash(x) FROM (SELECT unnest(?) AS x)", [VALUES]).fetchall()

    assert [x for (x,) in rows] == [int(hashlib.md5((v or "").encode()).hexdigest()[:15], 16) for v in VALUES]


def test_nfkc_is_unicode_s(duckdb: DuckDB) -> None:
    rows = duckdb.con.execute("SELECT nfkc(x) FROM (SELECT unnest(?) AS x)", [VALUES]).fetchall()

    assert [x for (x,) in rows] == [v and unicodedata.normalize("NFKC", v) for v in VALUES]
    assert [x for (x,) in rows][-2:] == ["カブシキガイシャ", "(株)ヤマダ"]


def test_the_most_a_name_s_letters_allow_is_never_under_its_score(tmp_path: Path, population: Generated) -> None:
    """name_jw_most settles most pairs of names without the costly comparison, so it must never say less than it."""
    names = population.df["FULL_NAME_KANA"].dropna().head(300)
    misspelt = names.str[:-1] + "アア"  # a letter changed, and repeated
    engine = records_of(tmp_path, [customer(i, FULL_NAME_KANA=x) for i, x in enumerate([*names, *misspelt])])

    ((pairs, under, settled),) = engine.rows("""
        SELECT COUNT(*),
          COUNT(CASE WHEN name_jw_most(x, y) < cl_jaro_winkler_cut(x.person_name__kana_fold, y.person_name__kana_fold,
            CAST(0 AS FLOAT64)) - CAST(0.000001 AS FLOAT64) THEN 1 END),
          COUNT(CASE WHEN name_jw_most(x, y) < CAST(0.75 AS FLOAT64) THEN 1 END)
        FROM records AS x JOIN records AS y ON x.id < y.id
        WHERE x.person_name__kana_fold IS NOT NULL AND y.person_name__kana_fold IS NOT NULL""")

    assert pairs > 100_000
    assert under == 0
    assert settled > pairs / 2
