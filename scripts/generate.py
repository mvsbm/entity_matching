"""Write synthetic records, and the entity each one belongs to: entities from real reference names, companies and towns
(data/reference/), each appearing under one or more records, with realistic typos, notations, moves, new phones and
correlated missing values. The spec is config/generator.toml.

    .venv/bin/python scripts/generate.py
    .venv/bin/python scripts/generate.py --entities 20000 --seed 3 --out data/artifacts/s3

The first writes the spec's population, split by entity into its [split]'s datasets: the records as they arrive in
data/medallion/bronze/<dataset>.parquet, their entities in data/labels/<dataset>.parquet. The second writes another
population, unsplit. Both print how hard it is (profile): what an entity's records still share.

generate() is the whole of it, in order: it draws each entity (its phones, addresses and names), writes the entity's
records (record_rows), each with its own noise (Draws), then blanks cells until each column is filled as the spec says
(blanked). Last, it gives records the other phones, addresses and customer IDs that they hold, as lists (listed). One
seed gives one population: the draws come from one generator, in one order.
"""

import argparse
import itertools
import tomllib
import unicodedata
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, NamedTuple

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from rapidfuzz.distance import JaroWinkler

ROOT = Path(__file__).resolve().parents[1]
BRONZE = ROOT / "data" / "medallion" / "bronze"  # records as they arrive
LABELS = ROOT / "data" / "labels"  # their entities

Kind = Literal["person", "company"]
Noise = Literal["name", "phone", "address", "cif", "birth"]  # what a record may hold wrong
# the columns that are lists where a record holds several values, by kind; item n of each address column is one address
LISTS = {
    "phone": ("PHONE_NUM_4",),
    "cif": ("CIF_ID",),
    "address": (
        "POST_CD",
        "POST_CD_KANA",
        "SOURCE_ADDR_CD",
        "ORIGINAL_ADDRESS",
        "ADDRESS_FIVE",
        "ADDRESS_FIVE_KANA",
        "ADDR_CD_KANA",
        "ADDR_CD",
        "STD_ADDRESS",
        "ADDRESS_ONE",
        "ADDRESS_TWO",
        "ADDRESS_THREE",
    ),
}
Others = dict[str, tuple[int, list[dict[str, str]]]]  # by kind: the current value's place, and the others' columns

# ---------- the spec: config/generator.toml ----------


@dataclass(frozen=True, kw_only=True)
class Column:
    """A column of the population, and how it is filled."""

    name: str
    dtype: str = "string"  # pandas dtype; codes stay string to keep leading zeros
    nullable: bool = True  # nullable columns share the rate_start → rate_end ramp, in column order
    group: str | None = None  # columns in one group share missingness (Spec.nesting), in column order
    kind: Kind | None = None  # filled only on rows of this kind; None = every row
    digits: int | None = None  # exact digit count, checked after generation
    rate: float | None = None  # its own fill rate instead of the ramp: missing independently of every other column
    # built from these columns as they arrive: the filled ones joined, missing only if all are
    parts: tuple[str, ...] = ()


@dataclass(frozen=True)
class AddressFormat:
    """One way a record writes its address."""

    template: str  # fields: pref city town chome_jp ban go five building room
    fullwidth: bool = False  # convert ASCII digits and hyphens to full width


@dataclass(frozen=True, kw_only=True)
class Spec:
    """A population: how many entities, what each holds, and how its records go wrong."""

    seed: int
    entities: int
    company_share: float
    dup_lambda: float  # extra records per entity, Poisson
    # per attribute (phone, address, name): extra values per entity, Poisson
    multi_lambda: Mapping[str, Mapping[Kind, float]]
    cif_keep: float  # chance a duplicate record reuses the entity's customer ID
    cif_typo_rate: float  # per reused customer ID: one wrong digit
    birth_typo_rate: float  # per record: one wrong digit of the birth date
    rate_start: float
    rate_end: float
    phone_prefixes: tuple[str, ...]
    phone_digits: int
    ban_max: int
    go_max: int
    address_pool_ratio: float  # pool size / addresses held, per prefecture; < 1 makes unrelated entities share
    full_name_sep: str
    original_name_sep: str
    legal_forms_written: tuple[tuple[str, float], ...]  # how a record writes it, with its weight; "" = left out
    legal_prefix_share: float  # 株式会社〇〇 vs 〇〇株式会社, per company name
    branch_rate: float  # per company record: a branch written after the name
    branches: tuple[str, ...]
    space_rate: float  # per person record: a space between surname and given name in the full name
    halfwidth_rate: float  # per record: every name column in half-width katakana
    name_typo_rate: float  # per record and name part (surname, given name, company name)
    kana_confusions: tuple[tuple[str, str], ...]  # swapped both ways; a dropped character when none applies
    kanji_variants: tuple[tuple[str, str], ...] = ()  # a character and its variant (斎 / 齋), swapped both ways
    kanji_variant_rate: float = 0.0  # per record and kanji name part: one character written as its variant
    # share: per person entity, a household member, its own entity with their family name and addresses, born another
    # year; siblings: of them, the share that are siblings (else a spouse or a parent); alike: of the siblings, the
    # share whose given name starts as theirs; phone: of them all, the share that share the phones
    households: Mapping[str, float] = field(default_factory=dict)
    # per record and kind of LISTS: the values it holds beside its current one, Poisson; none: the columns are plain
    more: Mapping[str, float] = field(default_factory=dict)
    phone_typo_rate: float  # per record: one wrong digit of the phone
    address_typo_rate: float  # per record: one wrong digit (else a dropped character) in the original address
    nesting: Mapping[str, float]  # per group: 1 = fully nested missingness, 0 = independent
    buildings: tuple[str, ...]
    original_address_formats: tuple[AddressFormat, ...]
    columns: tuple[Column, ...]

    def __post_init__(self) -> None:
        names = [c.name for c in self.columns]
        own_rate = [c.name for c in self.columns if c.parts and c.rate is not None]
        assert len(set(names)) == len(names), "duplicate column names"
        assert 0 < self.rate_end <= self.rate_start <= 1
        for g in self.groups:
            assert len({c.kind for c in g}) == 1, f"group mixes kinds: {[c.name for c in g]}"
        assert set(self.nesting) <= {c.group for c in self.columns}, "nesting names an unknown group"
        assert all(0 <= rho <= 1 for rho in self.nesting.values())
        assert set(self.multi_lambda) == {"phone", "address", "name"}, "multi_lambda: phone, address and name"
        assert all(set(c.parts) <= set(names) for c in self.columns), "parts: other columns"
        assert not own_rate, f"columns made of parts have no rate of their own: {own_rate}"
        assert set(self.households) <= {"share", "siblings", "alike", "phone"}, "households: an unknown share"
        assert set(self.more) <= set(LISTS), "more: an unknown kind"

    @property
    def rates(self) -> dict[str, float]:
        """Return each nullable column's fill rate: its own, else its place on the rate_start → rate_end ramp."""
        ramp = [c.name for c in self.columns if c.nullable and c.rate is None and not c.parts]
        on_ramp = np.linspace(self.rate_start, self.rate_end, len(ramp)).tolist()
        return dict(zip(ramp, on_ramp, strict=True)) | {c.name: c.rate for c in self.columns if c.rate is not None}

    @property
    def groups(self) -> list[list[Column]]:
        """Return the nullable columns by group; an ungrouped one stands alone."""
        out: dict[str, list[Column]] = {}
        for c in self.columns:
            if c.nullable and not c.parts:
                out.setdefault(c.group or c.name, []).append(c)
        return list(out.values())


@dataclass(frozen=True, kw_only=True)
class Split:
    """How a population is split into datasets."""

    shares: Mapping[str, float]  # by entity, so a duplicate group never spans two splits
    seed: int

    def __post_init__(self) -> None:
        assert abs(sum(self.shares.values()) - 1) < 1e-9, "split shares must sum to 1"


def load_spec() -> tuple[Spec, Split]:
    """Return config/generator.toml as the population's spec and the split."""
    cfg = tomllib.loads((ROOT / "config" / "generator.toml").read_text(encoding="utf-8"))
    p = cfg["population"]
    pairs = {k: tuple(map(tuple, p.get(k, ()))) for k in ("legal_forms_written", "kana_confusions", "kanji_variants")}
    tuples = {k: tuple(p[k]) for k in ("phone_prefixes", "branches", "buildings")}
    formats = tuple(AddressFormat(**f) for f in p["original_address_formats"])
    columns = tuple(Column(**{**c, "parts": tuple(c.get("parts", ()))}) for c in p["columns"])
    spec = Spec(**{**p, **pairs, **tuples, "original_address_formats": formats, "columns": columns})
    return spec, Split(shares=dict(cfg["split"]["shares"]), seed=cfg["split"]["seed"])


def load_reference() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return the real people's names, companies and towns the entities are drawn from (data/reference/)."""
    persons, companies, towns = (
        pq.read_table(ROOT / "data" / "reference" / f"{name}.parquet").to_pandas()
        for name in ("individual", "companies", "addresses")
    )
    chome = [None if pd.isna(c) else int(c) for c in towns["chome"]]  # None: a town without 丁目
    towns["chome"] = pd.Series(chome, dtype=object)
    # geolonia repeats some towns per 小字
    towns = towns.drop_duplicates(["city_code", "town", "chome"], ignore_index=True)
    towns["town_seq"] = towns.groupby("city_code")["town"].transform(lambda t: pd.factorize(t, sort=True)[0] + 1)
    assert towns["town_seq"].max() < 1000, "town sequence must fit 3 digits of ADDR_CD"
    return persons, companies, towns


# ---------- the population ----------


@dataclass(frozen=True)
class Address:
    """One address of a prefecture's pool."""

    town: dict[str, Any]  # the town's row of the reference
    ban: int
    go: int
    code: str  # the address code

    @property
    def five(self) -> str:
        """Return 丁目-番-号, or 番-号 where the town has no 丁目."""
        chome = self.town["chome"]
        return f"{self.ban}-{self.go}" if chome is None else f"{chome}-{self.ban}-{self.go}"


class Name(NamedTuple):
    """A surname, a given name, or a company's name without its legal form."""

    kana: str
    kanji: str
    legal_first: bool = False  # a company's: 株式会社〇〇, not 〇〇株式会社


@dataclass(frozen=True, kw_only=True)
class Entity:
    """One person or company, with the values its records are drawn from."""

    id: str
    kind: Kind
    phones: list[str]
    addresses: list[Address]
    cif: str
    names: list[Name]  # a person's surnames, or a company's names
    given: Name | None = None  # a person's
    birth: str = ""  # YYYYMMDD; a person's


@dataclass
class Generated:
    """A population: its records, and the truth about them."""

    df: pd.DataFrame  # pipeline columns, with missing cells, and lists where a record holds several values
    current: pd.DataFrame  # df with each record's current value alone
    clean: pd.DataFrame  # pipeline columns before blanking
    with_truth: pd.DataFrame  # clean, with each record's entity and kind
    truth: pd.DataFrame
    applies: dict[str, pd.Series]
    typos: dict[str, int]


def population(**changes: Any) -> Generated:
    """Return config/generator.toml's population, with these of the spec's values changed (entities=400)."""
    return generate(replace(load_spec()[0], **changes), *load_reference())


def generate(spec: Spec, persons: pd.DataFrame, companies: pd.DataFrame, towns: pd.DataFrame) -> Generated:
    """Return the spec's population, drawn from the reference data (load_reference)."""
    assert spec.entities <= len(persons), f"{spec.entities:,} entities, more than the {len(persons):,} personas"
    draws = Draws(spec)
    rng = draws.rng
    kinds: list[Kind] = np.where(rng.random(spec.entities) < spec.company_share, "company", "person").tolist()
    n_phones, n_addresses, n_names = (
        1 + rng.poisson(np.array([spec.multi_lambda[a][k] for k in kinds])) for a in ("phone", "address", "name")
    )
    n_records = 1 + rng.poisson(spec.dup_lambda, spec.entities)
    # without replacement: two entities drawn from one persona would be clones (same name and prefecture), which no
    # matcher can tell apart. Companies use it only for a population-weighted prefecture.
    personas = persons.iloc[rng.choice(len(persons), size=spec.entities, replace=False)].to_dict("records")
    prefectures = np.array([persona["prefecture"] for persona in personas])
    pools = address_pools(draws, towns, pd.Series(n_addresses).groupby(prefectures).sum())
    # at least `entities` left over: household members' come from them
    cifs = iter(draws.distinct_numbers(spec.entities + n_records.sum(), "CIF_ID"))
    hosts = draws.hosts(np.flatnonzero(np.array(kinds) == "person"))

    rows: list[dict[str, Any]] = []
    households = []  # the entities with a household member
    for e, (kind, persona) in enumerate(zip(kinds, personas, strict=True)):
        phones = [draws.phone() for _ in range(n_phones[e])]
        pool = pools[persona["prefecture"]]
        held = rng.choice(len(pool), min(n_addresses[e], len(pool)), replace=False)
        if kind == "person":
            names, given = surnames(rng, persona, persons, n_names[e]), Name(persona["given_kana"], persona["given"])
        else:
            names, given = company_names(draws, companies, n_names[e]), None
        birth = str(np.datetime64("1930-01-01") + rng.integers(75 * 365)).replace("-", "")
        entity = Entity(
            id=f"E{e:06d}",
            kind=kind,
            phones=phones,
            addresses=[pool[i] for i in held],
            cif=next(cifs),
            names=names,
            given=given,
            birth=birth,
        )
        rows += record_rows(draws, entity, n_records[e], cifs)
        if e in hosts:
            households.append(entity)

    givens = persons[["given_kana", "given"]].drop_duplicates("given_kana")
    for host in households:
        if member := household_member(draws, host, givens, cifs):
            rows += record_rows(draws, member, 1 + int(draws.household_rng.poisson(spec.dup_lambda)), cifs)

    with_truth = pd.DataFrame(rows).sample(frac=1, random_state=rng, ignore_index=True)  # duplicates not adjacent
    with_truth.insert(0, "CONT_ID", [f"{i:0{draws.digits['CONT_ID']}d}" for i in range(1, len(with_truth) + 1)])
    clean = with_truth.reindex(columns=[c.name for c in spec.columns]).astype({c.name: c.dtype for c in spec.columns})
    others = with_truth.pop("OTHERS")
    with_truth["HOUSEHOLD_ID"] = with_truth["ENTITY_ID"].str.removesuffix("H")  # a member's household is its entity's
    truth = with_truth[["CONT_ID", "ENTITY_ID", "KIND", "HOUSEHOLD_ID"]].astype("string")
    everywhere = pd.Series(True, index=with_truth.index)
    applies = {c.name: with_truth["KIND"].eq(c.kind) if c.kind else everywhere for c in spec.columns}
    current = blanked(draws, clean, applies)
    return Generated(listed(spec, current, others), current, clean, with_truth, truth, applies, draws.typos)


def address_pools(draws: "Draws", towns: pd.DataFrame, needed: pd.Series) -> dict[str, list[Address]]:
    """Return each prefecture's pool of addresses, smaller than what its entities hold (`needed`), so that unrelated
    entities sometimes share one."""
    spec, rows = draws.spec, towns.to_dict("records")
    towns_in = {pref: town.index.to_numpy() for pref, town in towns.groupby("pref")}
    assert set(needed.index) <= set(towns_in), f"prefectures without towns: {set(needed.index) - set(towns_in)}"
    codes = iter(draws.distinct_numbers(int(needed.sum()), "SOURCE_ADDR_CD"))
    pools = {}
    for pref, held in needed.items():
        shape = (len(towns_in[pref]), spec.ban_max, spec.go_max)
        size = min(max(1, int(held * spec.address_pool_ratio)), int(np.prod(shape)))
        picked = np.unravel_index(draws.rng.choice(np.prod(shape), size, replace=False), shape)
        pools[pref] = [
            Address(rows[towns_in[pref][town]], int(ban) + 1, int(go) + 1, next(codes))
            for town, ban, go in zip(*picked, strict=True)
        ]
    return pools


def surnames(rng: np.random.Generator, persona: dict[str, Any], persons: pd.DataFrame, n: int) -> list[Name]:
    """Return a person's `n` surnames: the persona's, then others (maiden, married) from the reference."""
    names = {persona["surname_kana"]: persona["surname"]}
    while len(names) < n:
        other = persons.iloc[rng.integers(len(persons))]
        names.setdefault(other["surname_kana"], other["surname"])
    return [Name(kana, kanji) for kana, kanji in names.items()]


def company_names(draws: "Draws", companies: pd.DataFrame, n: int) -> list[Name]:
    """Return a company's `n` names from the reference, each with its legal form before or after it."""
    chosen = companies.iloc[draws.rng.choice(len(companies), n, replace=False)]
    kanji = dict(zip(chosen["name_kana"], chosen["name"], strict=True))
    first = [draws.rng.random() < draws.spec.legal_prefix_share for _ in range(n)]
    return [Name(kana, kanji[kana], before) for kana, before in zip(chosen["name_kana"], first, strict=True)]


def household_member(draws: "Draws", host: Entity, givens: pd.DataFrame, cifs: Iterator[str]) -> Entity | None:
    """Return a member of the host's household, an entity of its own: their surname and addresses, sometimes their
    phones, another given name and another year of birth. None where no given name is left to give."""
    shares, rng = draws.spec.households, draws.household_rng
    assert host.given is not None
    sibling = rng.random() < shares.get("siblings", 0)
    if sibling and rng.random() < shares.get("alike", 0):  # a given name that starts as theirs: ユウキ, ユウタ
        givens = givens[givens["given_kana"].str[:2] == host.given.kana[:2]]
    givens = givens[givens["given_kana"] != host.given.kana]
    if givens.empty:
        return None
    given = givens.iloc[int(rng.integers(len(givens)))]
    # a sibling's years, or a spouse's or parent's
    apart = int(rng.integers(365, (15 if sibling else 35) * 365)) * int(rng.choice([-1, 1]))
    born = np.datetime64(f"{host.birth[:4]}-{host.birth[4:6]}-{host.birth[6:]}") + apart
    phones = host.phones
    if rng.random() >= shares.get("phone", 0):
        phones = [draws.phone() for _ in range(1 + int(rng.poisson(draws.spec.multi_lambda["phone"]["person"])))]
    return replace(
        host,
        id=f"{host.id}H",
        phones=phones,
        cif=next(cifs),
        names=host.names[:1],
        given=Name(given["given_kana"], given["given"]),
        birth=str(born).replace("-", ""),
    )


# ---------- an entity's records ----------

FULLWIDTH = str.maketrans("0123456789-", "０１２３４５６７８９－")
HALFWIDTH = {unicodedata.normalize("NFKC", chr(c)): chr(c) for c in range(0xFF66, 0xFF9E)}  # each katakana's half width
HALFWIDTH |= {"\u3099": "ﾞ", "\u309a": "ﾟ"}  # the voicing marks, written after the half-width letter
KANA_NAMES = ("FULL_NAME_KANA", "O_PERSON_NAME_KANA", "LAST_NAME_KANA", "GIVEN_NAME_KANA", "NYS_CNV_O_NAME_KANA")


def record_rows(draws: "Draws", entity: Entity, n: int, cifs: Iterator[str]) -> Iterator[dict[str, Any]]:
    """Yield an entity's `n` records, each with its own address, phone, name and noise."""
    spec, rng = draws.spec, draws.rng
    for r in range(n):
        address = draws.pick(entity.addresses)
        cif = entity.cif
        if r:  # a duplicate: the same customer ID, perhaps mistyped, or a new one
            cif = draws.noisy(entity.cif, "cif") if rng.random() < spec.cif_keep else next(cifs)
        phone = draws.pick(entity.phones)
        row: dict[str, Any] = dict(
            ENTITY_ID=entity.id,
            KIND=entity.kind,
            OTHERS=draws.others(entity, phone, address),
            PHONE_NUM_4=draws.noisy(phone[-draws.digits["PHONE_NUM_4"] :], "phone"),
            CIF_ID=cif,
            ORIGINAL_ADDRESS=original_address(draws, address),
            **address_columns(address),
        )
        row |= person_columns(draws, entity) if entity.kind == "person" else company_columns(draws, entity)
        if rng.random() < spec.halfwidth_rate:  # the system that took this record stores half-width katakana
            row |= {c: halfwidth(row[c]) for c in KANA_NAMES if c in row}
        yield row


def address_columns(address: Address) -> dict[str, str]:
    """Return the cleaned address columns of a record."""
    town = address.town
    addr_cd = (
        f"{town['city_code']}{town['town_seq']:03d}{town['chome'] or 0:03d}"  # 住所コード: municipality, town, chome
    )
    return dict(
        POST_CD=town["postal"],
        POST_CD_KANA=town["postal"],
        SOURCE_ADDR_CD=address.code,
        ADDRESS_FIVE=address.five,
        ADDRESS_FIVE_KANA=address.five,
        ADDR_CD_KANA=addr_cd,
        ADDR_CD=addr_cd,
        STD_ADDRESS=f"{town['pref']}{town['city']}{town['town']}{address.five}",
        ADDRESS_ONE=town["pref"],
        ADDRESS_TWO=town["city"],
        ADDRESS_THREE=town["town"],
    )


def original_address(draws: "Draws", address: Address) -> str:
    """Return the address uncleaned, the way it was typed in."""
    town, rng = address.town, draws.rng
    building, room = draws.pick(draws.spec.buildings), f"{rng.integers(1, 10)}0{rng.integers(1, 10)}"
    written = draws.pick(draws.spec.original_address_formats)
    text = written.template.format(
        pref=town["pref"],
        city=town["city"],
        town=town["town"],
        ban=address.ban,
        go=address.go,
        five=address.five,
        chome_jp=f"{town['chome']}丁目" if town["chome"] is not None else "",
        building=building,
        room=room,
    )
    return draws.noisy(text.translate(FULLWIDTH) if written.fullwidth else text, "address")


def person_columns(draws: "Draws", entity: Entity) -> dict[str, str]:
    """Return a person's name and birth columns of a record: typos go into the parts, so every name column agrees."""
    spec = draws.spec
    assert entity.given is not None
    surname = draws.pick(entity.names)
    last, first = draws.noisy(surname.kana, "name"), draws.noisy(entity.given.kana, "name")
    sep = "　" if draws.rng.random() < spec.space_rate else spec.full_name_sep
    last_kanji, first_kanji = draws.variant(surname.kanji), draws.variant(entity.given.kanji)
    sep_kanji = "　" if draws.kanji_rng.random() < spec.space_rate else ""
    return dict(
        FULL_NAME_KANA=f"{last}{sep}{first}",
        O_PERSON_NAME_KANA=f"{last}{spec.original_name_sep}{first}",
        LAST_NAME_KANA=last,
        GIVEN_NAME_KANA=first,
        BIRTH_DATE=draws.noisy(entity.birth, "birth"),
        FULL_NAME_KANJI=f"{last_kanji}{sep_kanji}{first_kanji}",
        LAST_NAME_KANJI=last_kanji,
        GIVEN_NAME_KANJI=first_kanji,
    )


def company_columns(draws: "Draws", entity: Entity) -> dict[str, str]:
    """Return a company's name columns of a record: its legal form written one of several ways, or left out, and
    sometimes a branch after it."""
    spec, rng = draws.spec, draws.rng
    name = draws.pick(entity.names)
    kana, kanji = draws.noisy(name.kana, "name"), draws.variant(name.kanji)
    forms, weights = zip(*spec.legal_forms_written, strict=True)
    legal = forms[rng.choice(len(forms), p=np.array(weights) / sum(weights))]
    legal_kanji = "株式会社" if legal else ""
    branch = f"　{draws.pick(spec.branches)}" if rng.random() < spec.branch_rate else ""
    return dict(
        NYS_CNV_O_NAME_KANA=(legal + kana if name.legal_first else kana + legal) + branch,
        COMPANY_NAME_KANJI=legal_kanji + kanji if name.legal_first else kanji + legal_kanji,
    )


def halfwidth(text: str) -> str:
    """Return katakana in half width, as many systems store it (ガ → ｶﾞ); NFKC turns it back."""
    letters = unicodedata.normalize("NFD", text)  # a voiced letter as its letter, then its mark
    return "".join(HALFWIDTH.get(ch, ch) for ch in letters)


# ---------- the draws ----------


def both_ways(pairs: tuple[tuple[str, str], ...]) -> list[tuple[str, str]]:
    """Return each pair and its reverse."""
    return [(a, b) for x, y in pairs for a, b in ((x, y), (y, x))]


class Draws:
    """The population's random draws, and the noise they put in a record.

    `rng` draws everything but three things, which have draws of their own so that adding them changed no other column:
    the kanji columns (`kanji_rng`), who has a household member (`household_rng`), and the other values that a record
    holds (`others_rng`). `typos` counts the noise.
    """

    def __init__(self, spec: Spec) -> None:
        self.spec = spec
        self.rng = np.random.default_rng(spec.seed)
        self.kanji_rng = np.random.default_rng([spec.seed, 1])
        self.household_rng = np.random.default_rng([spec.seed, 2])
        self.others_rng = np.random.default_rng([spec.seed, 3])
        self.digits = {c.name: c.digits for c in spec.columns if c.digits}
        self.confusions = both_ways(spec.kana_confusions)
        self.variants = both_ways(spec.kanji_variants)
        self.rates: dict[Noise, float] = {
            "name": spec.name_typo_rate,
            "phone": spec.phone_typo_rate,
            "address": spec.address_typo_rate,
            "cif": spec.cif_typo_rate,
            "birth": spec.birth_typo_rate,
        }
        self.typos: dict[str, int] = dict.fromkeys(self.rates, 0)

    def pick[T](self, xs: Sequence[T]) -> T:
        """Return one of `xs`."""
        return xs[int(self.rng.integers(len(xs)))]

    def distinct_numbers(self, n: int, column: str) -> list[str]:
        """Return `n` distinct numbers of the column's digits."""
        least = 10 ** (self.digits[column] - 1)
        return [str(x) for x in least + self.rng.choice(9 * least, n, replace=False)]

    def phone(self) -> str:
        """Return a phone number."""
        prefix = self.pick(self.spec.phone_prefixes)
        rest = self.spec.phone_digits - len(prefix)
        return f"{prefix}{self.rng.integers(10**rest):0{rest}d}"

    def hosts(self, people: np.ndarray) -> set[int]:
        """Return which of `people` have a household member."""
        share = self.spec.households.get("share", 0)
        return set(self.household_rng.choice(people, round(share * len(people)), replace=False)) if share else set()

    def others(self, entity: Entity, phone: str, address: Address) -> Others:
        """Return what a record holds beside its current phone, address and customer ID: the entity's other phones and
        addresses, and customer IDs of its own. A system adds a value where it learns one, so the current one has any
        place among them."""
        rng, held = self.others_rng, dict[str, list[dict[str, str]]]()
        n = {kind: int(rng.poisson(self.spec.more.get(kind, 0.0))) for kind in LISTS}
        phones = [x for x in entity.phones if x != phone]
        addresses = [x for x in entity.addresses if x != address]
        held["phone"] = [
            {"PHONE_NUM_4": phones[i][-self.digits["PHONE_NUM_4"] :]}
            for i in rng.permutation(len(phones))[: n["phone"]]
        ]
        held["address"] = [address_columns(addresses[i]) for i in rng.permutation(len(addresses))[: n["address"]]]
        least = 10 ** (self.digits["CIF_ID"] - 1)
        held["cif"] = [{"CIF_ID": str(least + int(rng.integers(9 * least)))} for _ in range(n["cif"])]
        return {kind: (int(rng.integers(len(xs) + 1)), xs) for kind, xs in held.items()}

    def noisy(self, text: str, kind: Noise) -> str:
        """Return the text, at its kind's rate with one error in it."""
        if self.rng.random() >= self.rates[kind]:
            return text
        self.typos[kind] += 1
        return self.kana_typo(text) if kind == "name" else self.digit_typo(text)

    def kana_typo(self, text: str) -> str:
        """Return the text with one realistic kana error: a confusable swap, else a dropped character."""
        spots = [(i, b) for i, ch in enumerate(text) for a, b in self.confusions if ch == a]
        if not spots:
            return self.drop_one(text)
        i, b = self.pick(spots)
        return text[:i] + b + text[i + 1 :]

    def digit_typo(self, text: str) -> str:
        """Return the text with one wrong digit, its width kept; else with a dropped character."""
        spots = [i for i, ch in enumerate(text) if ch.isdigit()]
        if not spots:
            return self.drop_one(text)
        i = self.pick(spots)
        digit = (unicodedata.digit(text[i]) + int(self.rng.integers(1, 10))) % 10
        return text[:i] + (chr(0xFF10 + digit) if ord(text[i]) >= 0xFF10 else str(digit)) + text[i + 1 :]

    def drop_one(self, text: str) -> str:
        """Return the text without one character past its first; one of a single character (the surname イ) whole."""
        if len(text) < 2:
            return text
        i = int(self.rng.integers(1, len(text)))
        return text[:i] + text[i + 1 :]

    def variant(self, text: str) -> str:
        """Return a kanji name part, sometimes with one character written as its variant."""
        spots = [(i, b) for i, ch in enumerate(text) for a, b in self.variants if ch == a]
        if not spots or self.kanji_rng.random() >= self.spec.kanji_variant_rate:
            return text
        i, b = spots[int(self.kanji_rng.integers(len(spots)))]
        return text[:i] + b + text[i + 1 :]


# ---------- the blanks, and what a population must hold ----------


def blanked(draws: Draws, clean: pd.DataFrame, applies: dict[str, pd.Series]) -> pd.DataFrame:
    """Return the records with cells blanked until each column is filled at its rate.

    A cell stays filled iff its score ranks below round(rate · n), so every rate is exact.
    score = ρ · (per-row group draw) + (1 − ρ) · (per-cell draw): ρ = 1 nests the group fully.
    """
    spec, rates, df = draws.spec, draws.spec.rates, clean.copy()
    for group in spec.groups:
        rows = df.index[applies[group[0].name]]
        rho = spec.nesting.get(group[0].group or "", 1.0)
        shared = draws.rng.random(len(rows))
        for c in group:
            score = rho * shared + (1 - rho) * draws.rng.random(len(rows))
            rank = pd.Series(score.argsort().argsort(), index=rows)
            df.loc[rank.index[rank >= round(rates[c.name] * len(rows))], c.name] = None
    for c in (c for c in spec.columns if c.parts):
        df[c.name] = df[list(c.parts)].fillna("").agg("".join, axis=1).replace("", pd.NA).astype(c.dtype)
    return df


def listed(spec: Spec, current: pd.DataFrame, others: "pd.Series[Any]") -> pd.DataFrame:
    """Return the records with each column of LISTS as a list, of the current value and the others in their order.

    A column that is blank for the current value is blank for them all, as the system that took the record lacks it.
    Without `more`, the columns stay plain.
    """
    if not spec.more:
        return current
    df = current.copy()
    for kind, columns in LISTS.items():
        for column in columns:
            values = zip(current[column], others, written_from(spec, current, column), strict=True)
            df[column] = pd.Series(
                [cell(x, held[kind], keys) for x, held, keys in values], index=df.index, dtype=object
            )
    return df


def written_from(spec: Spec, current: pd.DataFrame, column: str) -> Iterable[list[str]]:
    """Return, for each record, the address columns that another value of `column` is joined from: its parts that the
    record's system holds, or the column itself. An address typed in earlier is written the standard way."""
    parts = next(c.parts for c in spec.columns if c.name == column)
    if not parts:
        return itertools.repeat(["STD_ADDRESS" if column == "ORIGINAL_ADDRESS" else column], len(current))
    filled = current[list(parts)].notna().to_numpy()
    return [list(itertools.compress(parts, row)) for row in filled]


def cell(value: Any, held: tuple[int, list[dict[str, str]]], keys: list[str]) -> list[str] | None:
    """Return a record's list: its current value at its place among the others, or None where that is missing."""
    if pd.isna(value):
        return None
    place, others = held
    items = ["".join(x[key] for key in keys) for x in others]
    return [*items[:place], str(value), *items[place:]]


def check(spec: Spec, g: Generated) -> None:
    """Stop unless the population holds what the spec says."""
    for c in spec.columns:
        check_column(c, g, spec.rates.get(c.name, 1.0))
    for group in spec.groups:
        if spec.nesting.get(group[0].group or "", 1.0) == 1:
            for before, c in itertools.pairwise(group):
                assert not (g.current[c.name].notna() & g.current[before.name].isna()).any(), (before.name, c.name)
    assert g.df["CONT_ID"].is_unique  # the key a user's input is joined back by
    if spec.more:
        check_lists(g)
    assert g.with_truth.groupby("CIF_ID")["ENTITY_ID"].nunique().max() == 1  # no customer ID shared by two entities
    assert g.with_truth.groupby("SOURCE_ADDR_CD")["STD_ADDRESS"].nunique().max() == 1
    assert g.with_truth.groupby("STD_ADDRESS")["SOURCE_ADDR_CD"].nunique().max() == 1


def check_lists(g: Generated) -> None:
    """Stop unless each list holds the record's current value, and is missing where that is."""
    for column in itertools.chain.from_iterable(LISTS.values()):
        pairs = zip(g.current[column], g.df[column], strict=True)
        assert all(xs is None if pd.isna(x) else x in xs for x, xs in pairs), column


def check_column(c: Column, g: Generated, rate: float) -> None:
    """Stop unless the column is of its type and digits, and filled as it should be."""
    values, applies = g.current[c.name], g.applies[c.name]
    assert values.dtype == c.dtype, c.name
    assert g.clean[c.name].notna().equals(applies), f"{c.name}: clean data must be filled exactly where it applies"
    if c.digits:
        assert values.dropna().str.fullmatch(rf"\d{{{c.digits}}}").all(), c.name
    if c.parts:
        assert values.isna().equals(g.current[list(c.parts)].isna().all(axis=1)), c.name
    else:
        assert values.notna().sum() == round(rate * applies.sum()), c.name


def profile(g: Generated) -> pd.Series:
    """How hard the population is, by each record's current values: the share of true pairs (two records of one entity)
    that share each field exactly;
    the direct share (the same customer ID and name, or the same name, address code and phone), what exact rules settle;
    and the share with nothing in common: no field equal and names not even close (Jaro–Winkler under 0.75 after
    NFKC, spaces dropped), the pairs no method can find. O(pairs)."""
    d = g.current.merge(g.truth[["CONT_ID", "ENTITY_ID"]], on="CONT_ID")
    p = d.merge(d, on="ENTITY_ID", suffixes=("_l", "_r"))
    p = p[p["CONT_ID_l"] < p["CONT_ID_r"]]

    def same(c: str) -> np.ndarray:
        both: np.ndarray = ((p[f"{c}_l"] == p[f"{c}_r"]) & p[f"{c}_l"].notna()).fillna(False).to_numpy(bool)
        return both

    def plain(s: object) -> str | None:
        return unicodedata.normalize("NFKC", s).replace(" ", "").replace("　", "") if isinstance(s, str) else None

    name_l, name_r = (p[f"FULL_NAME_KANA_{s}"].fillna(p[f"NYS_CNV_O_NAME_KANA_{s}"]) for s in "lr")
    name = ((name_l == name_r) & name_l.notna()).fillna(False).to_numpy(bool)
    close = np.array(
        [
            a is not None and b is not None and JaroWinkler.similarity(a, b) >= 0.75
            for a, b in zip(name_l.map(plain), name_r.map(plain), strict=True)
        ],
        dtype=bool,
    )
    cif, phone, code = same("CIF_ID"), same("PHONE_NUM_4"), same("SOURCE_ADDR_CD")
    shared = (
        cif
        | name
        | phone
        | code
        | same("STD_ADDRESS")
        | same("POST_CD")
        | same("GIVEN_NAME_KANA")
        | same("LAST_NAME_KANA")
    )
    return pd.Series(
        {
            "true pairs": len(p),
            "same customer ID": cif.mean(),
            "same exact name": name.mean(),
            "same phone": phone.mean(),
            "same address code": code.mean(),
            "same standard address": same("STD_ADDRESS").mean(),
            "same birth date": same("BIRTH_DATE").mean(),
            "direct (exact rules)": ((cif & name) | (name & code & phone)).mean(),
            "nothing in common": (~shared & ~close).mean(),
        }
    )


def split_by_entity(truth: pd.DataFrame, split: Split) -> pd.Series:
    """Each record's split name: households (an entity and its household member, E…H) shuffled with split.seed and cut
    by split.shares, so neither a duplicate group nor a household spans two splits."""
    household = truth["HOUSEHOLD_ID"]
    units = np.random.default_rng(split.seed).permutation(household.unique())
    cuts = np.round(np.cumsum(list(split.shares.values())) * len(units)).astype(int)[:-1]
    of = {e: name for name, part in zip(split.shares, np.split(units, cuts), strict=True) for e in part}
    out = household.map(of).rename("split")
    assert out.notna().all()
    assert truth.assign(split=out).groupby("ENTITY_ID")["split"].nunique().max() == 1
    for name, share in split.shares.items():
        assert abs(truth.loc[out == name, "ENTITY_ID"].nunique() / truth["ENTITY_ID"].nunique() - share) <= 0.01, name
    return out


# ---------- the command ----------


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--entities", type=int, help="entities to generate (default: the spec's)")
    parser.add_argument("--seed", type=int, help="random seed (default: the spec's)")
    parser.add_argument("--out", type=Path, help="write one unsplit records.parquet and labels.parquet here instead")
    args = parser.parse_args()

    spec, split = load_spec()
    spec = replace(spec, **{k: v for k, v in (("entities", args.entities), ("seed", args.seed)) if v is not None})
    g = generate(spec, *load_reference())
    check(spec, g)
    entities = g.truth.groupby("ENTITY_ID").size()
    print(
        f"{len(g.df):,} records · {len(entities):,} entities · {(entities > 1).mean():.1%} duplicated · typos {g.typos}"
    )
    hard = profile(g)
    print(
        f"how hard: of {int(hard['true pairs']):,} true pairs, "
        + " · ".join(f"{k} {v:.1%}" for k, v in hard.drop("true pairs").items())
    )

    if spec.more:
        several = {kind: (g.df[columns[0]].str.len() > 1).mean() for kind, columns in LISTS.items()}
        print("records with several values: " + " · ".join(f"{kind} {share:.1%}" for kind, share in several.items()))

    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        g.df.to_parquet(args.out / "records.parquet", index=False)
        g.truth.to_parquet(args.out / "labels.parquet", index=False)
        print(f"wrote {args.out}/records.parquet and labels.parquet")
        return
    of = split_by_entity(g.truth, split)
    BRONZE.mkdir(parents=True, exist_ok=True)
    LABELS.mkdir(parents=True, exist_ok=True)
    for name in split.shares:
        g.df[of == name].to_parquet(BRONZE / f"{name}.parquet", index=False)
        g.truth[of == name].to_parquet(LABELS / f"{name}.parquet", index=False)
    print(
        pd.DataFrame({"records": of.value_counts(), "entities": g.truth.groupby(of)["ENTITY_ID"].nunique()}).reindex(
            list(split.shares)
        )
    )


if __name__ == "__main__":
    main()
