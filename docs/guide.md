[← README](../README.md) · [Architecture](architecture.md) · [Data](data.md)

# How nayose matches records

This explanation is for anyone who wants to know how nayose decides which records match, and why each step is needed.
It assumes no background, and it takes the steps in the order in which a build applies them. The numbers come from
generated records, whose true answers are known, with one value per field (`more = {}` in `config/generator.toml`).
Unless another file is named, they come from its train split of 31,226 records.

## The task

Are these two customer records one person?

| | Name | Address | Phone (last 4) | Customer number (CIF) |
|---|---|---|---|---|
| A | マエハアサ | 石川県加賀市新保町1-10 | 6048 | 1387772200127 |
| B | マエハラアサ | 加賀市新保町１－１０ | 6041 | 3334921677490 |

Probably. The names differ by one character, the address is one address written two ways, and the phones differ by one
digit. A computer sees four fields that don't match.

nayose makes that call for every record of a file. It is hard for five reasons:

- **One fact is written many ways.** A name loses its voicing marks (ガ becomes カ) or is typed in half-width katakana,
  and an address can be written in many forms.
- **Fields are empty, and identifiers are weak.** A record can hold no customer number or several, and the records of
  one customer can hold different phones.
- **Different people look alike.** In the train split, 49,342 pairs of different customers share the last four phone
  digits, and 2,359 pairs of the same customer do.
- **There are too many pairs.** 31,226 records make 488 million pairs, and a million records make 500 billion.
- **Nobody knows the true answers.** Real records have no labels to learn from.

nayose never joins records by itself. It scores the pairs, people decide the pairs at or above a threshold that they
set, and their decisions form the entities.

## 1. Clean the values

`mapping.sql` reads each field from the input's columns, and `records.sql` writes every value in one form, so that equal
facts compare equal:

- **Width and spaces:** half-width and full-width characters are made the same (NFKC), hiragana becomes katakana, and
  spaces go.
- **Names:** a copy is folded to large, unvoiced kana: ガ is カ, ッ is ツ, and ー is ウ. Another copy writes a long
  vowel one way, so サトウ and サトオ read the same. A company's legal form (株式会社, カ)) is cut off.
- **Addresses:** the prefecture at the start is cut off, and block and house numbers are written alike. Records A and B
  both read 加賀市新保町1-10.
- **Dummy values:** a value held by far too many customers to be one customer's, such as a dummy phone, is read as
  missing ([data](data.md#dummy-values)).

The values as given are kept beside the copies.

## 2. Say how close two values are

A comparison gives each pair a **level**: the first that holds, from the top. Fields that say one thing share one
comparison, such as an address, its code and its postal code. So one agreement isn't counted three times.

A record can hold several phones, addresses and customer numbers. nayose then compares every value of one record with
every value of the other, and the pair gets the best level that any two of them reach. It counts once, however many
values the records share, because the phones of one customer aren't independent evidence.

| Comparison | Levels, the strongest first |
|---|---|
| name | the same · the same but for voiced or small kana · the same but for long vowels · nearly the same (0.95) · the same given name · similar (0.75) · different |
| company | the same but for the legal form · similar (0.8) · different |
| address | the same, building aside, or the same address code · one or two characters apart · the same postal code · different |
| phone | a number in common · one digit apart · different |
| customer number | the same · one digit apart · different |
| birth date | the same · one digit apart · different |

The similarity of two names, or of two companies, is Jaro–Winkler, from 0 to 1. It counts the characters that the
two share in about the same place, and it favours a common start. The other comparisons count edits. All of them count
characters, never bytes, because a katakana character is three bytes. A field that one side lacks is **missing**, and
it counts for nothing either way.

## 3. Find the pairs worth comparing

Comparing 500 billion pairs is out of reach, so nayose compares only records that share a **key**: a value made from
their fields. Records with the same key form a **block**, and the pairs inside blocks are the candidates.

- **There are 49 kinds of key** (`key_kinds()` in `definitions.sql`). A key is made of one or two **parts**,
  such as the phone number, or the given name and the postal code. A record has a key for each of its phones, addresses
  and customer numbers, so two records that share any of them share a key.
- **Some parts forgive a typo.** They are the value with each character left out in turn. For example, マエハラアサ
  without ラ is マエハアサ. So the names of records A and B share a part, though they differ.
- **Each build chooses its own keys.** The **key plan** takes every combination of levels that can reach the floor (4
  points) with this file's weights, among the fields that its records hold together. Then it counts how many pairs each
  kind of key would list, and keeps the cheapest set of kinds that lists every combination. On the train split it
  keeps 22. A few combinations have no key, such as two slightly similar names at two close addresses: report.txt names
  them, under KEY PLAN.
- **A name alone is a key only if few records hold it.** A common name can't reach the floor without another field, so
  its pairs are listed by that other field.
- **Big blocks are checked first.** A block of 64 records or more is listed only if a sample of its pairs holds a pair
  worth keeping. A block of more than 2,000 records is never listed.

On the train split, this leaves 564,398 candidates of 488 million pairs. They hold 88% of the true pairs. Most of
the others share no field, and their names don't look alike.

## 4. Recognize the near-certain pairs

Twelve **strict rules** keep a pair on strong evidence alone (`strict_rules()` in `definitions.sql`). A rule's name says
what two records share, and after `~` which field must also be close:

| Rule | What two records share |
|---|---|
| `customer_number + name`, `… + company`, `… + phone` | the customer number, and the name, the company or a phone |
| `name + address_code + phone`, `company + …`, `given_name + …` | the address code and a phone, and the name, the company or the given name |
| `customer_number ~ name` | the customer number, and a close name |
| `address_code + phone ~ name`, `… ~ company` | the address code and a phone, and a close name or a close company |
| `phone + address_start ~ name ~ address` | a phone, a close name and a close address |
| `name + address_code ~ phone` | the name and the address code, and a phone at most one digit apart |
| `phone + postal_code ~ company` | a phone and the postal code, and a close company |

A rule leaves out a key that 64 records or more share. The narrower rules then still find the pairs of theirs. A rule
doesn't merge either: it names the reason among the open
pairs, and keeps the pair whatever its points.

## 5. Weigh the evidence

Most true pairs, such as A and B, meet no rule. The **Fellegi–Sunter** model adds up what each field says. For each
level it asks two questions:

- **m:** if the two records are one customer, how often does this level occur?
- **u:** if they are two customers, how often does it occur by chance?

The level's weight is log₂(m / u), in **bits**, and each bit doubles the odds. What the model learned for the phone:

| Level | m: one customer | u: two customers | Bits |
|---|---|---|---|
| a number in common | 0.349 | 1 in 9,428 | +11.69 |
| one digit apart | 0.061 | 1 in 277 | +4.08 |
| different | 0.638 | 0.996 | −0.64 |

Both can be checked by hand: two random four-digit numbers agree once in 10,000 times, and differ in one digit 36 times
in 10,000. A pair's **points** are the sum, from a start that says how rare a match is at all. For records A and B:

| Evidence | Level | Bits |
|---|---|---|
| before looking | one pair in 44,341 is a match | −15.44 |
| name | nearly the same | +12.58 |
| address | the same, building aside | +14.18 |
| phone | one digit apart | +4.08 |
| customer number | different | −0.04 |
| company, birth date | missing | 0 |
| **points** | | **+15.36** |

As a probability, 2^points / (1 + 2^points) is 99.998%: 0 points is even odds, and 6 points is 98.5%.

**A phone and an address can count once.** Two people of one home share both, so the two are one piece of evidence if
the names differ or are only similar. The one with more bits then counts, and the other gets 0 bits.

A different customer number costs almost nothing, as one customer's records rarely share it. And **a rare name weighs
more**. In a file of 1.27 million records, the same name gives 19.9 bits if only two records hold it, and 13.3 if a
hundred do.

This model needs no labels, and it explains each score field by field, in bits. Splink, the record-linkage library of
the UK Ministry of Justice, fits the same model, and `model.sql` learns the weights as Splink 5.0 does.

## 6. Learn the weights without labels

`model.sql` counts, and `fit_model.py` learns from the counts:

- **u:** almost every random pair is two different customers, so u is how often random pairs reach each level. It is
  counted from how many records hold each value where that gives it exactly, and measured on about 10 million random
  pairs elsewhere. It is taken on the whole file, as two records agree by chance less often in a bigger one.
- **The start (λ):** two customers rarely share both a name and a birth date, or a name and a phone. The pairs that do,
  less those chance would give, say how many matches the file holds.
- **m**, by expectation–maximization (EM): take the pairs that share a phone, a mix of matches and strangers. Guess each
  one's probability with the weights so far, count the levels again by those probabilities, and repeat until nothing
  moves. The same is done on the pairs that share an address, a birth date and a name. Each time teaches the other
  fields.
- **Which pairs teach m:** people of one home share a phone and an address, so the pairs that share one field also teach
  that a customer's records often differ in their names. Hardly two people share a name and a birth date, a name and a
  phone, or a phone and a birth date. So where these surer pairs reach a level, m is the median of what they teach. The
  pairs that share one field teach only the other levels.

m is learned on a sample of 125,000 records, so the learning of m doesn't grow with the file. The exact counts of u
still read every record. Three limits keep a rare level from getting an extreme weight. Each m counts one more match,
shared among the levels. A level that no random pair reached gets the upper bound of its u. A level never seen in
training gets 0 bits.

## 7. Let people decide

A run keeps every pair of 4 points or more, and each rule's pairs. `match` lists those at the threshold people set, the
highest first, with both records side by side and each field's bits. The threshold trades the pairs to read against the
customers found. The table below shows this trade on the test split of 10,393 records. It assumes that people accept
every true pair that a list holds, and no other pair.

| Listed from | Pairs to read | True | One household | Wrong | Recall |
|---|---|---|---|---|---|
| 4 points | 1,151 | 1,129 | 18 | 4 | 50% |
| 6 points | 1,089 | 1,076 | 9 | 4 | 48% |
| 10 points | 841 | 832 | 9 | 0 | 37% |

**Recall** is the share of all true pairs that end up together. [The benchmark](../reports/benchmark.md) has every
threshold and other populations. Two people of one household share a family name, an address and often a
phone. So they can score like a duplicate, and the column `maybe_household` marks them.

On a real file, the threshold is a choice to measure, not to guess. On a PC, `match --sample N` lists at most N pairs,
as many from each band of points. Once people decide them, the section REVIEWED of report.txt shows how many pairs of
each band are matches.

## 8. Make the entities

If A and B match, and B and C match, the three are one entity, even where A and C look nothing alike. `decide` joins the
pairs people called a match this way (connected components), and the table `entities` gives each record its entity. A
pair called `no_match` later comes apart again.

## Where the generated data comes from

`scripts/generate.py` writes 41,578 entities with 52,115 records. Their names, companies and towns come from public
data ([sources](../data/reference/SOURCES.md)). `config/generator.toml` sets how the records go wrong: typos, customers
who move and change phones, empty fields, and households that look alike. The data is hard on purpose: 1.1% of the true
pairs meet the plainest rules, and 11.3% share nothing ([data](data.md#generated-data)). The entities are split
60/20/20 by household into train, val and test, and the benchmark reports on test.

## Words

The [domain page](domain.md) defines every word and draws how the objects belong together. This page uses these:

| Word | Meaning |
|---|---|
| record | a row of the input |
| entity | the person or company behind one or more records |
| true pair | two records of one entity, known only on generated data |
| level | where a pair lands in a comparison, such as "one digit apart" |
| kind of key, key, block | one way of making keys; a value it makes of a record; the records that share it |
| candidate | a pair that a key lists |
| rule | a condition that pairs two records on strong evidence alone |
| m, u, λ | how often a level occurs for one customer; by chance; how likely two random records are one customer |
| bits, points | a level's weight, log₂(m / u); a pair's total |
| build, update | a run's first batch of records; a batch added to it later |
| recall | the share of true pairs found |

## Read more

- R. Linacre, [An interactive introduction to record linkage](https://robinl.github.io/intro_to_probabilistic_linkage/):
  the model, explained by Splink's author.
- O. Binette and R. C. Steorts, [(Almost) all of entity resolution](https://arxiv.org/abs/2008.04443), 2022: a review of
  the field.
- I. P. Fellegi and A. B. Sunter, "A theory for record linkage", *Journal of the American Statistical Association*,
  1969.
