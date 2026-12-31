// The page without a server: answers that a real one gave about generated records (sample.json), and jobs acted out. The
// checker of the rules (m3.ts) opens each scene of it, and it shows the page to whoever has no run. npm run sample
// builds it, and tests/functional/test_gui.py records the answers and holds them to the API.
import { stand_in } from "./api";
import { start } from "./main";
import type { Answer, Checked, Entity, EntityRow, Field, Figures, Job, Match, Pair, PairRow, State } from "./made";
import held from "../sample.json";

const all = held as unknown as {
  state: State;
  figures: Figures;
  report: object;
  check: Checked;
  pairs: PairRow[];
  pair: Pair[];
  entities: EntityRow[];
  entity: Record<string, Entity>;
  matches: Record<string, Match[]>;
  policies: Record<string, Field[]>;
  typed: Record<string, string>;
  found: Match[];
};
const scene = new URLSearchParams(location.search).get("scene") ?? "listed"; // an empty name is a run without a list
const answers = new Map<string, Answer>();
const state: State = {
  ...all.state,
  folder: "Sample with generated records",
  answers: 0,
  pairs: "none",
  listed: null,
  sources: ["customers.parquet"],
  job: null,
};
let began = 0;
let job: { name: Job["name"]; stages: [string, number][]; seconds: number; end: () => string } | null = null;
let open = all.pairs;

const STAGES: [string, number][] = [
  ["Put the records in one form", 1.2],
  ["Learn what each agreement is worth", 3],
  ["Find and score the pairs", 2.2],
  ["Join the entities", 0.4],
];
const TITLES = {
  build: "Building the run",
  update: "Adding the records",
  match: "Listing the pairs",
  decide: "Applying your answers",
};
const PLACES = { build: "building", update: "building", match: "listing", decide: "applying" } as const;
function begin(name: Job["name"], seconds: number, end: () => string) {
  began = performance.now();
  job = {
    name,
    stages: name === "build" ? STAGES : name === "update" ? STAGES.filter((_, i) => i !== 1) : [],
    seconds,
    end,
  };
  state.page = PLACES[name];
}
function look(): State {
  if (!job) return { ...state, answers: answers.size };
  const seconds = (performance.now() - began) / 1000;
  const works = seconds < job.seconds;
  if (!works && state.page !== "idle") {
    state.page = "idle";
    state.job = { ...drawn(seconds), works: false, said: job.end() };
    job = null;
    return { ...state, answers: answers.size };
  }
  return { ...state, answers: answers.size, job: drawn(seconds) };
}
function drawn(seconds: number): Job {
  let at = 0;
  const stages = job!.stages.map(([title, took]) => ({ title, seconds: seconds >= (at += took) ? took : null }));
  return {
    name: job!.name,
    title: TITLES[job!.name],
    seconds,
    last: job!.seconds > 1e5 ? 245 : job!.seconds,
    stages,
    works: true,
    said: null,
    problem: null,
  };
}
const key = (l: string, r: string) => `${l} ${r}`;
const with_answer = (p: Pair): Pair => {
  const said = answers.get(key(p.records[0]!.id, p.records[1]!.id));
  return { ...p, decision: said?.decision ?? null, why: said?.why ?? "" };
};
const list = (threshold: number, sample = 0) => {
  const kept = all.pairs.filter((p) => p.points >= threshold);
  open = kept
    .filter((_, i) => !sample || i % Math.max(1, Math.floor(kept.length / sample)) === 0)
    .slice(0, sample || undefined)
    .map((p, i) => ({ ...p, place: i + 1, was: p.place }));
  Object.assign(state, { pairs: "ready", listed: threshold, sample });
  return `${open.length} pairs to review`;
};
const was = (place: number) => all.pair[((open[place - 1] as unknown as { was?: number }).was ?? place) - 1]!;
const page = <T>(rows: T[], start = 0) => ({
  total: rows.length,
  start,
  rows: rows.slice(start, start + 100),
});

type Given = Record<string, string & number & Record<string, string>>;
const ROUTES: Record<string, (g: Given) => unknown> = {
  state: look,
  figures: () => all.figures,
  report: () => all.report,
  check: () => all.check,
  choose: () => "new_customers.parquet",
  source: () => ({ said: "Noted" }),
  pairs: ({ start, record }) => {
    const rows = open.map((p) => ({ ...p, decision: with_answer(was(p.place)).decision }));
    return page(
      record ? rows.filter((p) => was(p.place).records.some((r) => r.id === record)) : rows,
      Number(start ?? 0),
    );
  },
  pair: ({ place, record }) => {
    const at = open.filter((p) => !record || was(p.place).records.some((r) => r.id === record)).map((p) => p.place);
    const [before, after] = [at.filter((x) => x < Number(place)).at(-1), at.find((x) => x > Number(place))];
    const beside = { before: before ?? null, after: after ?? null, total: open.length };
    return { ...with_answer(was(Number(place))), place: Number(place), ...beside };
  },
  policies: ({ records }) => all.policies[String(records)] ?? [],
  answers: () => [...answers.values()].reverse(),
  answer: (g) => {
    const x = g as unknown as Answer;
    if (x.decision) answers.set(key(x.id_l, x.id_r), x);
    else answers.delete(key(x.id_l, x.id_r));
    return look();
  },
  entities: ({ start }) => page(all.entities, Number(start ?? 0)),
  entity: ({ record }) =>
    all.entity[record!] ?? refuse(`${record}: the sample doesn't hold this record`, "choose one of the list"),
  matches: ({ record, typed }) =>
    typed
      ? JSON.stringify(typed) === JSON.stringify(all.typed)
        ? all.found
        : refuse("The sample knows one customer only", "load the page again for that customer")
      : (all.matches[record!] ?? []),
  build: () => (
    begin("build", 7, () => {
      state.run = "ready";
      return "The run is built, in 0:07. Now review its pairs.";
    }),
    look()
  ),
  update: () => (
    begin("update", 4, () => {
      state.pairs = state.pairs === "none" ? "none" : "stale";
      return `${all.check.records} records added. List the pairs again to see new ones.`;
    }),
    look()
  ),
  match: ({ threshold, sample }) => (begin("match", 1.5, () => list(Number(threshold), Number(sample ?? 0))), look()),
  decide: () => (
    begin("decide", 1.5, () => {
      const n = answers.size;
      answers.clear();
      return `${n} answers applied`;
    }),
    look()
  ),
  save: () => ({ said: `The entity of each of ${all.figures.records} records is saved in entities.parquet` }),
};
const refuse = (error: string, fix: string) => {
  throw { error, fix, lines: [] };
};

// the scenes: each a state that a page can be in
const SCENES: Record<string, () => void> = {
  listed: () => list(4),
  answered: () => {
    list(4);
    for (const [i, p] of all.pair.slice(0, 3).entries()) {
      const [l, r] = p.records as [Pair["records"][0], Pair["records"][0]];
      answers.set(key(l.id, r.id), {
        id_l: l.id,
        id_r: r.id,
        name_l: l.name,
        name_r: r.name,
        decision: i === 1 ? "no_match" : "match",
        why: i === 1 ? "Two companies at one address" : "",
      });
    }
  },
  none: () => Object.assign(state, { run: "none", sources: [] }),
  building: () => begin("build", 1e6, () => ""),
  listing: () => begin("match", 1e6, () => ""),
  outdated: () => Object.assign(state, { run: "outdated" }),
  stale: () => {
    list(4);
    state.pairs = "stale";
  },
  conflict: () => {
    state.conflicts = 1;
    const { record, name } = all.entities[0]!;
    all.figures.conflicts = [{ record, name, about: all.entity[record]!.records.map((r) => r.id).join(" and ") }];
  },
  failed: () => {
    begin("update", 0, () => "");
    state.job = {
      ...drawn(1),
      works: false,
      last: null,
      problem: { error: "the file can't be read: it is no Parquet file", fix: "give a Parquet file", lines: [] },
    };
    job = null;
    state.page = "idle";
  },
  slow: () => list(4),
  file: () => {},
  lost: () => {},
};
SCENES[scene]?.();

stand_in(async (_, path, given) => {
  if (scene === "slow" && !path.endsWith("state")) await new Promise((r) => setTimeout(r, 1500));
  if (scene === "lost") throw new Error("no server");
  try {
    return { ok: true, answer: structuredClone(ROUTES[path.replace("/api/", "")]!(given as Given)) };
  } catch (problem) {
    return { ok: false, answer: problem };
  }
});
// Find opens with the customer that the sample knows
start(scene === "file" ? { file: "new_customers.parquet" } : { typed: all.typed });
