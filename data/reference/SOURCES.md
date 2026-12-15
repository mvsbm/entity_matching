[← README](../../README.md) · [Data](../../docs/data.md)

# Reference data: sources, transformations, licences

This reference is for developers who use or replace the reference data. It says where each file comes from, how it was
made and under which licence. `scripts/generate.py` reads the three files (`load_reference`) to make generated records
for the benchmark and the tests.

The three files are **frozen snapshots**, each built once from public sources on 2026-10-28: `individual.parquet`,
`companies.parquet` and `addresses.parquet`. The downloads and the build environments were deleted afterwards, so the
steps below record how each file was made. Each file is a Parquet table with one row per record.

## individual.parquet: 60,000 persons

- **Source:** NVIDIA **Nemotron-Personas-Japan**, `data/train-00000-of-00008.parquet` (shard 1 of 8).
  https://huggingface.co/datasets/nvidia/Nemotron-Personas-Japan
- **Licence: CC BY 4.0.** Attribution: "Nemotron-Personas-Japan, NVIDIA, licensed under CC BY 4.0." NVIDIA generated
  the names from name lists sourced from Myoji-Yurai.net. They are synthetic personas, not real people.
- **Transformation:**
  1. The dataset has no name field. Names are parsed from the start of the `persona` text with the regex
     `^([^\s、。,]{1,5})[ 　]([^\s、。,]{1,5}?)は`, for example `野本 花代子は…`. 122,257 of about 125,000 rows matched.
  2. The kana readings come from **SudachiPy 0.7.0** with **sudachidict-core 20261015** (Apache-2.0), split mode C.
     Each part of a name is read separately.
  3. A row is kept only if both readings are pure katakana. The first 60,000 such rows are kept, with `sex`, `age` and
     `prefecture` from the dataset.
- **Fields:** `surname, given, surname_kana, given_kana, sex, age, prefecture`.
- **Caveat:** a machine reading of a given name can differ from the intended reading. Each kanji spelling always gets
  the same reading.

## companies.parquet: 31,596 companies

- **Source:** **Wikidata** SPARQL (https://query.wikidata.org). **Licence: CC0 1.0**, with no attribution required.
- **Query,** run once for each of 23 direct company types, which give 35,711 distinct items:

  ```
  ?c wdt:P31 wd:<type> ; wdt:P17 wd:Q17 ; rdfs:label ?label (lang "ja") ; OPTIONAL wdt:P1814 ?kana

  Q4830453 business             Q783794 company                Q891723 public company
  Q1480166 kabushiki gaisha     Q6881511 enterprise            Q85907346 rail company (Japan)
  Q10438042 bus company         Q2085381 publishing house      Q210167 video game developer
  Q5354754 talent agency        Q1616075 television station    Q1064063 private railway
  Q11086540 third-sector railway                               Q96888669 academic publisher
  Q1589009  Q167037  Q18388277  Q1331793  Q22687  Q740752  Q1762059  Q1631129  Q936518
  ```

  The query uses direct types on purpose. The transitive class tree (`wdt:P31/wdt:P279* wd:Q783794`) is dominated by
  Japanese municipalities: 13,766 "dissolved municipalities of Japan", and cities, towns and villages.
- **Transformation:**
  1. Legal forms are stripped from the start and the end of the label: 株式会社, 有限会社, 合同会社, 合資会社,
     合名会社, (株), ㈱ and (有). Their kana equivalents are stripped from the reading. The generator adds legal forms
     itself.
  2. Organisations that are not companies are dropped: labels that contain 組合, 局, 通り, 商店街, 協会, 連合会, 公社,
     機構, 事業団, 財団, 学校, 大学 or 病院.
  3. The kana is the official kana name (P1814) when there is one (1,177), converted from hiragana to katakana.
     Otherwise it is the Sudachi reading of the label (30,419). `kana_source` records which one.
  4. A record is kept only if its kana is pure katakana and at least 2 characters long. Records are de-duplicated on
     the kana.
- **Fields:** `name, name_kana, kana_source, wikidata_id`.

## addresses.parquet: 46,364 towns in all 47 prefectures

- **Towns:**
  - **Source:** **geolonia/japanese-addresses**, `latest.csv` (https://github.com/geolonia/japanese-addresses). Its
    data was frozen in 2023-11. The project continues as japanese-addresses-v2, which has no kana.
  - **Licence: CC BY 4.0.** Attribution: "Japanese Addresses by Geolonia, CC BY 4.0". It is derived from MLIT
    位置参照情報, Japan Post and other open data.
  - **Content:** the names of prefectures, cities and towns with their kana, and the 5-digit municipality code.
- **Postal codes:**
  - **Source:** **yubinbango/yubinbango-data** (https://github.com/yubinbango/yubinbango-data, branch `gh-pages`,
    updated 2026-10). It maps each postal code to a prefecture code, a city and a town, and it is derived from Japan
    Post's postal code data.
  - **Licence:** the repository declares no licence on GitHub. Japan Post states that its postal code data may be used
    freely.
- **Transformation:**
  1. Town names are split into 大字 and 丁目, for example `旭ケ丘一丁目` into the town `旭ケ丘` and chome 1. Kanji
     numerals become integers, and the trailing digits are dropped from the town's kana.
  2. Postal codes are joined on the prefecture code, the city, and the town with any `（…）` removed. The first postal
     code wins. yubinbango writes prefecture codes without a leading zero (`1`), so they are padded to geolonia's `01`.
  3. Towns without a match at the level of the town are dropped: 233,679 of 277,630 had one.
  4. At most 1,000 towns are sampled per prefecture, with seed 0.
- **Fields:** `pref, pref_kana, city, city_kana, city_code, town, town_kana, chome, postal`. The file stores `chome` as
  a floating-point number or null, and `load_reference` reads it as a whole number.
