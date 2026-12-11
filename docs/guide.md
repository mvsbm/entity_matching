[← README](../README.md) · [Architecture](architecture.md) · [Data](data.md)

# How nayose matches records

This page explains the method in the order a run applies it, with the reason for each step. It assumes no background.
The numbers come from generated data, whose true answers are known: its train split of 31,226 records, unless another
file is named.

## The task

Are these two customer records one person?

| | Name | Address | Phone (last 4) | Customer ID (CIF) |
|---|---|---|---|---|
| A | マエハアサ | 石川県加賀市新保町1-10 | 6048 | 1387772200127 |
| B | マエハラアサ | 加賀市新保町１－１０ | 6041 | 3334921677490 |

Probably. The names differ by one character, the address is one address written two ways, and the phones differ by one
digit. A computer sees four fields that don't match.

nayose makes that call for every record of a file. It is hard for five reasons:

- **One fact is written many ways.** A name loses its voicing marks (ガ becomes カ) or is typed in half-width katakana,
  and an address has a dozen formats.
- **Fields are empty, and identifiers are weak.** One customer often has several customer IDs and phones.
- **Different people look alike.** In the train split, 49,342 pairs of different customers share the last four phone
  digits, and 2,359 pairs of the same customer do.
- **There are too many pairs.** 31,226 records make 488 million pairs, and a million records make 500 billion.
- **Nobody knows the true answers.** Real records have no labels to learn from.

Missing a duplicate costs little. Joining two customers costs a lot: one gets the other's letters. So nayose never
merges by itself. It scores the pairs, people decide those above a threshold they set, and their decisions make the
entities.

## 1. Clean the values

`mapping.sql` reads each field from the input's columns, and `records.sql` writes every value in one form, so that equal
facts compare equal:

- **Width and spaces:** half-width and full-width characters are made the same (NFKC), hiragana becomes katakana, and
  spaces go.
- **Names:** a copy is folded to large, unvoiced kana: ガ is カ, ッ is ツ, and ー is ウ. Another copy writes a long
  vowel one way, so サトウ and サトオ read the same. A company's legal form (株式会社, カ)) is cut off.
- **Addresses:** the prefecture at the start is cut off, and block and house numbers are written alike. Records A and B
  both read 加賀市新保町1-10.
- **Placeholders:** a value held by far too many customers to be one customer's, such as a dummy phone, is read as
  missing ([data](data.md#placeholders)).

The values as given are kept beside the copies.

## 2. Say how close two values are

A comparison gives each pair a **level**: the first that holds, from the top. Fields that say one thing, such as an
address, its code and its postal code, share one comparison, so that one agreement isn't counted three times.

| Comparison | Levels, the strongest first |
|---|---|
| name | exact · equal once folded · same reading · very similar once folded (0.95) · same given name · similar (0.75) · else |
| company | exact · similar (0.8) · else |
| address | same address or address code · within two characters · same postal code · else |
| phone | exact · another number of the two phone lists · one digit off · else |
| cif (the customer ID) | exact · one digit off · else |
| birth (the birth date) | exact · one digit off · else |

The similarity of two names, or of two companies, is Jaro–Winkler, from 0 to 1: it counts the characters they share in
about the same place, and favours a common start. The other comparisons count edits. All of them count characters, never
bytes, as a katakana character is three bytes. A field that one side lacks is **missing**, and counts for nothing either
way.

## 3. Find the pairs worth comparing

Comparing 500 billion pairs is out of reach, so nayose compares only records that share a **key**: a value made from
their fields. Records with the same key form a **block**, and the pairs inside blocks are the candidates.

- **30 generators** each make one kind of key: the customer ID, the phone and the postal area, the name, the given name
  and the postal code, and so on (`generators` in `score.sql`).
- **Six of them forgive a typo.** They make a key from the value with each character left out in turn. マエハラアサ without ラ
  is マエハアサ, so records A and B share a key though their names differ.
- **The key plan uses only the keys that are needed.** It lists every combination of levels that could reach the floor
  (−7 points), and keeps the cheapest generator that lists each. On the train split it uses 25 of the 30. A few
  combinations have no key, such as two records that share an address and nothing else: report.txt names them, under
  COVERAGE.
- **Big blocks are checked first.** A block of 64 records or more is listed only if a sample of its pairs holds one
  worth keeping, and a block of more than 2,000 never is.

On the train split this leaves 5.5 million candidates of 488 million pairs. They hold 84% of the true pairs. Most of the
others share no field at all, so no method can find them.

## 4. Recognize the near-certain pairs

Twelve **rules** pair two records on strong evidence alone. Six are exact (X), and six allow a small difference in the
fields marked `~` (F):

| Rules | What two records share |
|---|---|
| X1, X2, X3 | the customer ID, and the full name, the company name or the phone |
| X4, X5, X6 | the address code and the phone, and the full name, the company name or the given name |
| F1, F2 | a close name, the phone, and the address code or a close address |
| F3 | the customer ID and a close name |
| F4 | the name, the address code and a phone one digit off |
| F5, F6 | a close company name, the phone, and the postal code or the address code |

A rule ignores a value that 64 records or more hold. On the train split the rules name 754 pairs: 736 are true, and 18
are two people of one household. They find about a tenth of the true pairs. A rule doesn't merge either: it names the
reason in the match table, and keeps the pair whatever its points.

## 5. Weigh the evidence

Most true pairs, such as A and B, meet no rule. The **Fellegi–Sunter** model adds up what each field says. For each
level it asks two questions:

- **m:** if the two records are one customer, how often does this level occur?
- **u:** if they are two customers, how often does it occur by chance?

The level's weight is log₂(m / u), in **bits**, and each bit doubles the odds. What the model learned for the phone
(a generated record holds one phone, so another number of a list never occurs):

| Level | m: one customer | u: two customers | Bits |
|---|---|---|---|
| exact | 0.347 | 1 in 9,428 | +11.68 |
| one digit off | 0.061 | 1 in 277 | +4.07 |
| else | 0.584 | 0.996 | −0.77 |

Both can be checked by hand: two random four-digit numbers agree once in 10,000 times, and differ in one digit 36 times
in 10,000. A pair's **points** are the sum, from a start that says how rare a match is at all. For records A and B:

| Evidence | Level | Bits |
|---|---|---|
| before looking | one pair in 48,238 is a match | −15.56 |
| name | very similar once folded | +13.75 |
| address | same address | +13.79 |
| phone | one digit off | +4.07 |
| customer ID | else | −0.04 |
| company, birth date | missing | 0 |
| **points** | | **+16.01** |

As a probability, 2^points / (1 + 2^points) is 99.998%: 0 points is even odds, and 6 points is 98.5%.

A different customer ID costs almost nothing, as one customer's records rarely share it. And **a rare name weighs
more**. In a file of 1.27 million records, the same name gives 19.9 bits if only two records hold it, and 13.3 if a
hundred do.

Why this model: it needs no labels, it explains each decision in plain numbers, and it is the standard for linking
records of people (the UK Ministry of Justice's Splink computes it the same way). A neural network needs labelled
pairs, and can't say why.

## 6. Learn the weights without labels

`fit.sql` counts, and `fit_model.py` learns from the counts:

- **u:** almost every random pair is two different customers, so u is how often random pairs reach each level. It is
  counted from how many records hold each value where that gives it exactly, and measured on about 10 million random
  pairs elsewhere. It is taken on the whole file, as two records agree by chance less often in a bigger one.
- **The start (λ):** two customers rarely share both a name and a birth date, or a name and a phone. The pairs that do,
  less those chance would give, say how many matches the file holds.
- **m**, by expectation–maximization (EM): take the pairs that share a phone, a mix of matches and strangers. Guess each
  one's probability with the weights so far, count the levels again by those probabilities, and repeat until nothing
  moves. The same is done on the pairs that share an address, a birth date and a name. Each time teaches the other
  fields, and m is the median of what they teach.

m is learned on a sample of 125,000 records, so a bigger file doesn't cost more. Limits keep a rare level from getting
an extreme weight: each m counts one more match, shared among the levels; a level that no random pair reached gets
its u's upper bound; and a level never seen in training gets 0 bits.

## 7. Let people decide

A run keeps every pair of −7 points or more, and each rule's pairs. `match` lists those at the threshold people set, the
highest first, with both records side by side and each field's bits. The threshold trades the pairs to read against the
customers found. On the test split of 10,393 records:

| Listed from | Pairs to read | True | One household | Wrong | Recall |
|---|---|---|---|---|---|
| 0 points | 1,560 | 1,330 | 129 | 101 | 59% |
| 4 points | 1,314 | 1,204 | 99 | 11 | 53% |
| 6 points | 1,168 | 1,131 | 33 | 4 | 50% |
| 10 points | 762 | 746 | 16 | 0 | 33% |

**Recall** is the share of all true pairs that end up together. [The benchmark](../reports/benchmark.md) has every
threshold, other populations and the cost. Two people of one household share a family name, an address and often a
phone, so they can score like a duplicate: the column `household` marks them.

On a real file, the threshold is a choice to measure, not to guess: `match --sample N` lists N pairs of every band of
points, and once people decide them, report.txt's REVIEWED shows how many of each band are matches.

## 8. Make the entities

If A and B match, and B and C match, the three are one entity, even where A and C look nothing alike. `decide` joins the
pairs people called a match this way (connected components), and the table `gold` gives each record its entity. A pair
called `no_match` later comes apart again.

## Where the generated data comes from

`scripts/generate.py` writes 40,000 customers with 52,115 records. Their names, companies and towns are public data
([sources](../data/reference/SOURCES.md)), and how they go wrong is set in `config/generator.toml`: typos, customers who
move and change phones, empty fields, and households that look alike. It is hard on purpose: 1.1% of the true pairs meet
the plainest rules, and 11.3% share nothing ([data](data.md#generated-data)). The customers are split 60/20/20 into
train, val and test, and test serves only to report.

## Words

| Word | Meaning |
|---|---|
| record | a row of the input |
| entity | the person or company behind one or more records |
| true pair | two records of one entity, known only on generated data |
| level | where a pair lands in a comparison, such as "one digit off" |
| generator, key, block | one way of making keys; a value it makes of a record; the records that share it |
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
