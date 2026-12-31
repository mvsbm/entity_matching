[← README](../README.md) · [Guide](guide.md) · [Data](data.md)

# The domain: the words, the objects and their states

This reference is for everyone who works with nayose. It defines the words that the page, the reports, the SQL and the
Python share, so a word here has the same name everywhere. The [guide](guide.md) explains why each step is needed.

## The objects

What does nayose work with, and how do the objects belong together? A **run** holds everything, and only its jobs
change it. The diagram shows the objects of a run, and * stands for
any number of them.

```mermaid
---
title: "Class diagram: the objects of a run"
config:
  class:
    hideEmptyMembersBox: true
---
classDiagram
  direction LR
  class Run {
    records, model, pairs
    decisions, entities
  }
  class Record {
    ID
    batch
  }
  class Fact {
    field
    value
  }
  class Block {
    kind of key
    key
  }
  class Pair {
    points
    strict rule, if one finds it
  }
  class Agreement {
    a level in each comparison
  }
  class Level {
    words
    bits
  }
  class Decision {
    match or no_match
    why
  }
  class Entity {
    its smallest record ID
  }
  Run "1" *-- "*" Record : holds
  Record "1" *-- "*" Fact : states
  Block "*" o-- "*" Record : gathers by a shared key
  Pair "*" --> "2" Record : compares
  Pair "1" *-- "1" Agreement : has
  Agreement "*" --> "6" Level : is made of
  Decision "*" --> "1" Pair : settles
  Entity "1" o-- "*" Record : joins
```

| Word | Meaning | In the code |
|---|---|---|
| record | one row of the customer data, with its own ID | `records` |
| fact | one field of a record with its value, in one form. A record can have several facts of one field, such as two phones | `facts` in `records.sql` |
| dummy value | a value that so many records hold that it says nothing, such as the phone 0000 | `dummy_values` |
| batch | the records that one job adds. The build brings batch 0 | `this_batch`, `batch_records` |
| key, kind of key | what two records must share to be compared, such as `phone` or `given_name + postal_code` | `blocking_keys`, `key_kinds()` |
| block | the records that share a key | `blocks` in `pairs.sql` |
| candidate | a pair of records that a block lists | `candidates` |
| comparison | one question about a pair: name, company, address, phone, customer number or birth date | `comparisons()` |
| level | how closely a pair agrees in one comparison, such as "one digit apart" | `levels()`, `model` |
| agreement | a pair's level in each of the six comparisons, as one value | `agreement` |
| bits, points | what a level is worth, learned from the records, and a pair's sum | `model`, `scored_pairs` |
| strict rule | what keeps a pair whatever its points, such as `customer_number ~ name`: the same number and a close name | `strict_rules()` |
| evidence | a pair's agreement in words, with the points of each level | `open_pairs` |
| open pair | a kept pair that nobody has called no_match, and whose records are not one entity yet | `open_pairs` |
| decision | what a person says of a pair: match or no_match, and why | `decisions` |
| entity | the person or company behind one record or more | `entities` |

`nayose/sql/definitions.sql` holds the lists of this table in one place: the comparisons, their levels, the kinds of key
and the strict rules. It also holds the test that each level stands for.

**Policies and claims** are outside this domain. The page shows them beside a record, and no key, level or rule reads
them. A test in `tests/standards/test_code.py` holds the SQL to that.

## The states of a run

Which jobs does a run take? It depends on its state. A run is **outdated** if the definitions, the SQL or the numbers of
`config.toml` have changed since its build. Its old points and new ones would then mean different things, so it takes
only a new build. `ALLOWED` in `nayose/run.py` holds the same states, and a test compares it with this diagram.

```mermaid
---
title: "State diagram: a run"
---
stateDiagram-v2
  direction LR
  [*] --> none
  none --> ready: build
  ready --> ready: build over it, update, decide, match, lookup
  ready --> outdated: the method changes
  outdated --> ready: build over it
```

## The states of a pair

What happens to a pair? nayose finds and scores it, and only a person's decision joins its records. The latest decision
counts.

```mermaid
---
title: "State diagram: a pair of records"
---
stateDiagram-v2
  direction LR
  [*] --> candidate: the records share a key
  candidate --> dropped: too few points
  candidate --> kept: enough points, or a strict rule
  kept --> joined: a person says match
  kept --> apart: a person says no_match
  joined --> apart: a person says no_match
  apart --> joined: a person says match
```

Two records can also be one entity through other records: if A matches B, and B matches C, the three are one entity.
The pair of A and C then needs no decision, so it is not open.

## The states of the page

What does the page on a PC take while a job works? It takes one job at a time. People can answer pairs while a build or
a match works, but not while their answers are applied.

```mermaid
---
title: "State diagram: the page on a PC"
---
stateDiagram-v2
  direction LR
  [*] --> idle
  idle --> working: a job starts
  working --> idle: the job ends
  state working {
    building
    listing
    applying
  }
```

`ALLOWED` in `nayose/session.py` holds the same states, and a test compares it with this table.

| State | The job that works | What the page takes |
|---|---|---|
| idle | none | build, update, match, decide, answer, read the pairs |
| building | build, update | answer, read the pairs |
| listing | match | answer |
| applying | decide | nothing |

## To change what nayose compares

Where does a change go? Each part of the method has one place:

| To change | Edit |
|---|---|
| a number, such as the points from which a pair is kept | `nayose/config.toml` |
| a comparison, its levels or their words | `comparisons()`, `levels()` and the comparison's function, in `definitions.sql` |
| a kind of key | `key_kinds()` in `definitions.sql`. A new part of a key also needs a line in `pairs.sql` |
| a strict rule | `strict_rules()` in `definitions.sql`. A new close test also needs a line in `is_close` |
| which column of the source is which field | `nayose/mapping.sql` |

After any such change, a run is outdated, and it needs a new build.
