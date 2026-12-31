// The bricks. Each answers one question, and takes its data by name: which field goes where stands in pages.toml.
import {
  Alert,
  AlertTitle,
  Button,
  CircularProgress,
  IconButton,
  InputAdornment,
  LinearProgress,
  Link,
  Popover,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Tooltip,
} from "@mui/material";
import { type ComponentProps, type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { ask, filled, go, holds, Refused, useAsk, useDo, useHere } from "./api";
import { Icon, type Name } from "./icons";
import type { Answer, Entity, Field, Held, Pair, Problem } from "./made";
import type { Brick, Column, Part } from "./model";

type Row = Record<string, string | number | null>;
type Listed = { total: number; start: number; rows: Row[] };
const PAGED: readonly string[] = ["pairs", "entities"]; // the routes that give a list a page at a time

export const count = (n: number) => n.toLocaleString("en");
const points = (n: number, sign = false) => `${n < 0 ? "−" : sign ? "+" : ""}${Math.abs(n).toFixed(1)}`;
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const entered = (act: () => void) => (e: KeyboardEvent) => {
  if (e.key === "Enter" && !e.nativeEvent.isComposing) act(); // the Enter that ends a kana conversion does nothing
};
/** A text as the records hold it: in Japanese, so that the browser draws Japanese letters. */
const Data = ({ children, className = "" }: { children: ReactNode; className?: string }) => (
  <span lang="ja" className={className}>
    {children}
  </span>
);
export const Tool = ({
  name,
  icon,
  ...more
}: { name: string; icon: Name } & Omit<ComponentProps<typeof IconButton>, "name">) => (
  <Tooltip title={name}>
    <span>
      <IconButton aria-label={name} {...more}>
        <Icon name={icon} />
      </IconButton>
    </span>
  </Tooltip>
);

export function Failed({ problem, children }: { problem: Problem; children?: ReactNode }) {
  return (
    <Alert severity="error" icon={<Icon name="error" />}>
      <AlertTitle>{sentence(problem.error)}</AlertTitle>
      {sentence(problem.fix)}
      {problem.lines.length > 1 && <pre>{problem.lines.join("\n")}</pre>}
      {children}
    </Alert>
  );
}
/** Nothing for a fifth of a second, then a sign that something is read. */
function Waiting({ what }: { what: string }) {
  const [long, wait] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => wait(true), 200);
    return () => clearTimeout(timer);
  }, []);
  return <div className="waiting">{long && <CircularProgress size={24} aria-label={`Loading ${what}`} />}</div>;
}
/** A part's data: while it is read, a place for it, and what went wrong where it doesn't come. */
function Got<T>({
  of,
  what,
  children,
}: {
  of: { data: T | undefined; error: Error | null };
  what: string;
  children: (data: T) => ReactNode;
}) {
  if (of.error)
    return (
      <div className="inset">
        <Failed problem={(of.error as Refused).problem} />
      </div>
    );
  return of.data === undefined ? <Waiting what={what} /> : children(of.data);
}
const Said = ({ of }: { of: unknown }) =>
  of ? (
    <span className={`said ${of}`}>
      <Icon name={of === "match" ? "check" : "close"} />
      {of === "match" ? "Same" : "Different"}
    </span>
  ) : null;

// ---------- tables ----------

function Cell({ column, value }: { column: Column; value: string | number | null }) {
  if (column.as === "points") return points(Number(value));
  if (column.as === "count") return count(Number(value));
  if (column.as === "decision") return <Said of={value} />;
  if (column.as === "sign")
    return value ? (
      <Tooltip title={value === "match" ? "Same" : "Different"}>
        <span className={`said ${value}`}>
          <Icon name={value === "match" ? "check" : "close"} />
        </span>
      </Tooltip>
    ) : null;
  return <Data>{value}</Data>;
}
function Rows({ part }: { part: Part<"table"> }) {
  const here = useHere();
  const { params } = here;
  const { shown } = here.state;
  const [from, turn] = useState(0);
  const paged = PAGED.includes(part.of);
  const byPlace = part.opens?.with.place !== undefined && !params.find;
  const start = byPlace && params.place ? Math.floor((Number(params.place) - 1) / shown) * shown : from;
  const got = useAsk(part.of, { ...filled(part.ask, here), ...(paged ? { start } : {}) } as object);
  const answer = got.data as Listed | Row[] | Record<string, Row[]> | undefined;
  const rows =
    answer &&
    (part.list
      ? (answer as Record<string, Row[]>)[part.list]!
      : Array.isArray(answer)
        ? answer
        : (answer as Listed).rows);
  const columns = part.columns as readonly Column[];
  const [param, key] = Object.entries(part.opens?.with ?? {})[0] ?? [];
  const open = (row: Row) =>
    go(part.opens!.page, { ...(params.find ? { find: params.find } : {}), [param!]: String(row[key!]) });
  const chosen = (row: Row) =>
    part.at === "list" && param !== undefined && String(row[key!]) === params[param as "place"];
  const waits =
    columns.some((c) => c.as === "sign") && !params.place && !here.single
      ? (rows?.find((r) => !r.decision) ?? rows?.[0])
      : undefined;
  useEffect(() => {
    if (waits) open(waits); // beside a list to decide stands the first pair without an answer
  }, [waits]);
  const body = useRef<HTMLTableSectionElement>(null);
  useEffect(() => {
    body.current?.querySelector(".Mui-selected")?.scrollIntoView({ block: "nearest" });
  }, [params.place, params.record, answer]);
  const total = paged && answer ? (answer as Listed).total : (rows?.length ?? 0);
  const step = (by: number) => (byPlace ? go("review", { place: String(start + by + 1) }) : turn(start + by));
  return (
    <>
      {part.find && (
        <Filter
          name={part.find}
          value={params.find ?? ""}
          act={(record) => go(here.page, record ? { find: record } : {})}
        />
      )}
      <Got of={got} what={part.title ?? part.of}>
        {() =>
          rows!.length === 0 ? (
            <p className="inset quiet">{part.empty}</p>
          ) : (
            <div className="scroll">
              <Table stickyHeader aria-label={part.title ?? part.of} className={part.at === "list" ? "list" : ""}>
                <TableHead>
                  <TableRow>
                    {columns.map((c) => (
                      <TableCell key={c.key} className={c.as ?? ""}>
                        {c.as === "sign" ? <span className="hidden">{c.name}</span> : c.name}
                      </TableCell>
                    ))}
                    {part.each && <TableCell />}
                  </TableRow>
                </TableHead>
                <TableBody ref={body}>
                  {rows!.map((row, i) => (
                    <TableRow
                      key={i}
                      hover={!!part.opens}
                      selected={chosen(row)}
                      className={part.opens ? "opens" : ""}
                      onClick={part.opens && (() => open(row))}
                    >
                      {columns.map((c, k) => (
                        <TableCell
                          key={c.key}
                          className={c.as ?? ""}
                          {...(typeof row[c.key] === "string" && !c.as ? { title: String(row[c.key]) } : {})}
                        >
                          {k === 0 && part.opens ? (
                            <Link
                              component="button"
                              underline="always"
                              onClick={(e) => {
                                e.stopPropagation();
                                open(row);
                              }}
                            >
                              <Cell column={c} value={row[c.key]!} />
                            </Link>
                          ) : (
                            <Cell column={c} value={row[c.key]!} />
                          )}
                        </TableCell>
                      ))}
                      {part.each && (
                        <TableCell className="each">
                          <Each kinds={part.each} row={row as unknown as Answer} />
                        </TableCell>
                      )}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )
        }
      </Got>
      {paged && total > 0 && (
        <nav className="pager" aria-label="Pages of the list">
          <span>
            {count(start + 1)}–{count(start + rows!.length)} of {count(total)}
          </span>
          <Tool name={`Previous ${shown}`} icon="before" disabled={start === 0} onClick={() => step(-shown)} />
          <Tool
            name={`Next ${shown}`}
            icon="next"
            disabled={start + rows!.length >= total}
            onClick={() => step(shown)}
          />
        </nav>
      )}
    </>
  );
}
function Filter({ name, value, act }: { name: string; value: string; act: (text: string) => void }) {
  const [text, write] = useState(value);
  return (
    <div className="filter">
      <Icon name="filter" />
      <b>Filter</b>
      <input
        aria-label={name}
        placeholder={name}
        value={text}
        onChange={(e) => write(e.target.value)}
        onKeyDown={entered(() => act(text.trim()))}
      />
      {text && (
        <Tool
          name="Clear the filter"
          icon="close"
          onClick={() => {
            write("");
            act("");
          }}
        />
      )}
    </div>
  );
}
/** What can be done with an answer, or with a decision: turn it round, or take it back. */
function Each({ kinds, row }: { kinds: readonly ("turn" | "drop")[]; row: Answer }) {
  const act = useDo();
  const { fail } = useHere();
  const waits = useAsk("answers").data?.find((x) => x.id_l === row.id_l && x.id_r === row.id_r);
  const other = row.decision === "match" ? "no_match" : "match";
  const say = (decision: Answer["decision"]) =>
    act.mutate({ route: "answer", given: { ...row, decision } }, { onError: fail });
  if (waits && waits.decision !== row.decision) return <span className="quiet">Your change waits</span>;
  return (
    <>
      {kinds.includes("turn") && (
        <Button size="small" onClick={() => say(other)}>
          Change to {other === "match" ? "same" : "different"}
        </Button>
      )}
      {kinds.includes("drop") && <Tool name="Remove this answer" icon="close" onClick={() => say(null)} />}
    </>
  );
}

// ---------- a pair ----------

/** What one record holds in a field, marked where it differs. `tell` says which values other records hold too. */
function Values({ held, tell }: { held: Held | undefined; tell?: boolean }) {
  if (!held?.values.length) return <span className="quiet">–</span>;
  return (
    <>
      {held.values.map((v, i) => (
        <div key={v.text} className={`${i ? "also" : ""} ${v.text.length <= 12 ? "short" : ""}`}>
          <Data>
            {v.pieces.length
              ? v.pieces.map((p, k) => (p.differs ? <mark key={k}>{p.text}</mark> : p.text))
              : v.text || "No number"}
          </Data>
          {v.shared && (tell || i > 0) && (
            <Tooltip title="Other records here hold it too">
              <span className="shared">
                <Icon name="link" />
              </span>
            </Tooltip>
          )}
          {v.under.map((x) => (
            <small key={x}>{x.replace(" – ", "–")}</small>
          ))}
        </div>
      ))}
      {held.more > 0 && <small>and {count(held.more)} more</small>}
    </>
  );
}
type Scale = { low: number; high: number };
/** What a field adds to the points or takes from them, from the zero that all of a pair's bars share. */
function Weight({ of, scale: { low, high } }: { of: number; scale: Scale }) {
  const at = (n: number) => `${(100 * (n - low)) / (high - low)}%`;
  return (
    <div className="weight">
      <div>
        <i
          className={of < 0 ? "other" : "same"}
          style={{ left: at(Math.min(0, of)), right: `calc(100% - ${at(Math.max(0, of))})` }}
        />
      </div>
      <span>{points(of, true)}</span>
    </div>
  );
}
function Compare({ part }: { part: Part<"compare"> }) {
  const got = useAsk(part.of, filled(part.ask, useHere()) as { place: number });
  return (
    <Got of={got} what="the pair">
      {(pair) => <Decide key={pair.place} pair={pair} question={part.title!} />}
    </Got>
  );
}
/** Same or different: the one decision that the page is for. Its keys work wherever they mean nothing else. */
function Decide({ pair, question }: { pair: Pair; question: string }) {
  const here = useHere();
  const { params } = here;
  const [why, write] = useState(pair.why);
  const act = useDo();
  const move = (step: number) =>
    go("review", {
      ...(params.find ? { find: params.find } : {}),
      place: String((step > 0 ? pair.after : pair.before) ?? pair.place),
    });
  const say = (decision: "match" | "no_match") => {
    if (act.isPending) return; // one answer at a time: a held key answers once
    const [l, r] = pair.records as [Pair["records"][0], Pair["records"][0]];
    const given = { id_l: l.id, id_r: r.id, name_l: l.name, name_r: r.name, decision, why };
    act.mutate({ route: "answer", given }, { onSuccess: () => move(1), onError: here.fail });
  };
  const press = (e: globalThis.KeyboardEvent) => {
    const taken = (e.target as Element).closest?.("input, .places, .MuiPopover-root"); // where a key means something else
    if (taken || e.ctrlKey || e.metaKey || e.altKey || (e.repeat && !e.key.startsWith("Arrow"))) return;
    const does = {
      m: () => say("match"),
      n: () => say("no_match"),
      s: () => move(1),
      ArrowDown: () => move(1),
      ArrowUp: () => move(-1),
    }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
    if (!does) return;
    e.preventDefault();
    does();
  };
  useEffect(() => {
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  });
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => pane.current?.focus({ preventScroll: true }), []);
  const all = [pair.rest, ...pair.fields.map((f) => f.points ?? 0)];
  const scale = { low: Math.min(0, ...all), high: Math.max(1, ...all) };
  const tagged = (word: string) => pair.tags.some((t) => t.includes(word));
  return (
    <div className="decide" tabIndex={-1} ref={pane} role="group" aria-label={`Pair ${pair.place}`}>
      <header>
        <h2 className="title">{question}</h2>
        <span className="quiet">
          Pair {count(pair.place)} of {count(pair.total)}
        </span>
        <Tool name="Previous pair" icon="up" onClick={() => move(-1)} />
        <Tool name="Next pair" icon="down" onClick={() => move(1)} />
      </header>
      <div className="body">
        <Facts
          facts={[
            ["Points", points(pair.points)],
            ["Strict rule", tagged("rule") ? "Yes" : "No"],
            ["One household", tagged("household") ? "Maybe" : "No sign of it"],
            ["Your answer", pair.decision ? <Said key="a" of={pair.decision} /> : "None yet"],
          ]}
        />
        <Table className="compare" aria-label="The two records">
          <TableHead>
            <TableRow>
              <TableCell>Field</TableCell>
              {pair.records.map((r) => (
                <TableCell key={r.id}>
                  <Link component="button" underline="always" onClick={() => go("entities", { record: r.id })}>
                    {r.id}
                  </Link>
                </TableCell>
              ))}
              <TableCell className="agrees">What agrees</TableCell>
              <TableCell className="adds">Points</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {pair.fields.map((f) => (
              <Compared key={f.title} field={f} scale={scale} />
            ))}
            <TableRow>
              <TableCell component="th" scope="row">
                Also counted
              </TableCell>
              <TableCell colSpan={2} className="wide">
                Where every pair starts, how rare the name is, and a home that both share
                {pair.absent.length > 0 && `. Neither record has a ${pair.absent.join(" or a ")}.`}
              </TableCell>
              <TableCell className="agrees" />
              <TableCell className="adds">
                <Weight of={pair.rest} scale={scale} />
              </TableCell>
            </TableRow>
          </TableBody>
        </Table>
        <Policies records={pair.records} beside />
      </div>
      <footer>
        <TextField
          placeholder="Reason, if you like"
          value={why}
          onChange={(e) => write(e.target.value)}
          slotProps={{ htmlInput: { "aria-label": "Reason, if you like" } }}
        />
        <Button onClick={() => move(1)} aria-keyshortcuts="S">
          Skip<kbd>S</kbd>
        </Button>
        <Button
          variant={pair.decision === "no_match" ? "contained" : "outlined"}
          startIcon={<Icon name="close" />}
          aria-keyshortcuts="N"
          onClick={() => say("no_match")}
        >
          Different<kbd>N</kbd>
        </Button>
        <Button
          variant={pair.decision === "no_match" ? "outlined" : "contained"}
          startIcon={<Icon name="check" />}
          aria-keyshortcuts="M"
          onClick={() => say("match")}
        >
          Same<kbd>M</kbd>
        </Button>
      </footer>
    </div>
  );
}
function Compared({ field, scale }: { field: Field; scale: Scale }) {
  return (
    <TableRow>
      <TableCell component="th" scope="row">
        {field.title}
      </TableCell>
      {field.held.map((held, i) => (
        <TableCell key={i}>
          <Values held={held} />
        </TableCell>
      ))}
      <TableCell className="agrees">{field.words && sentence(field.words)}</TableCell>
      <TableCell className="adds">
        {field.points !== null && <Weight of={field.points} scale={scale} />}
        {field.words && <small className="words">{sentence(field.words)}</small>}
      </TableCell>
    </TableRow>
  );
}
/** A strip of facts, each under its name. */
const Facts = ({ facts }: { facts: [string, ReactNode][] }) => (
  <dl className="facts">
    {facts.map(([name, value]) => (
      <div key={name}>
        <dt>{name}</dt>
        <dd>{value}</dd>
      </div>
    ))}
  </dl>
);

// ---------- an entity ----------

function Records({ part }: { part: Part<"records"> }) {
  const got = useAsk(part.of, filled(part.ask, useHere()) as { record: string });
  return (
    <Got of={got} what="the entity">
      {(x: Entity) => (
        <>
          <header>
            <h2 className="title">
              <Data>{x.name}</Data>
            </h2>
          </header>
          <Facts
            facts={[
              ["Entity", x.entity],
              ["Records", count(x.records.length)],
              ["Decisions", count(x.decisions.length)],
            ]}
          />
          <div className="scroll">
            <ByRecord records={x.records} fields={x.fields} name="The records of the entity" />
          </div>
          <Policies records={x.records} />
        </>
      )}
    </Got>
  );
}
/** A row for each record, and a column for each field. */
const ByRecord = ({ records, fields, name }: { records: { id: string }[]; fields: Field[]; name: string }) => (
  <Table aria-label={name}>
    <TableHead>
      <TableRow>
        <TableCell>Record</TableCell>
        {fields.map((f) => (
          <TableCell key={f.title}>{f.title}</TableCell>
        ))}
      </TableRow>
    </TableHead>
    <TableBody>
      {records.map((r, i) => (
        <TableRow key={r.id}>
          <TableCell component="th" scope="row">
            {r.id}
          </TableCell>
          {fields.map((f) => (
            <TableCell key={f.title}>
              <Values held={f.held[i]} tell={records.length > 1} />
            </TableCell>
          ))}
        </TableRow>
      ))}
    </TableBody>
  </Table>
);
/** The policies and claims of the records: they are read apart, and the score never uses them. */
function Policies({ records, beside }: { records: { id: string }[]; beside?: boolean }) {
  const got = useAsk("policies", { records: records.map((r) => r.id) });
  const act = useDo();
  const { fail } = useHere();
  const choose = async () => {
    const path = await ask("choose").catch(fail);
    if (path) act.mutate({ route: "source", given: { path } }, { onError: fail });
  };
  return (
    <section aria-label="Policies and claims">
      <h3>
        Policies and claims<span className="quiet">Shown to help you decide, and never part of the points</span>
      </h3>
      {got.error ? (
        <p className="inset">
          {sentence((got.error as Refused).problem.error)}{" "}
          <Button size="small" onClick={choose}>
            Choose file
          </Button>
        </p>
      ) : !got.data ? (
        <Waiting what="policies" />
      ) : got.data.length === 0 ? (
        <p className="inset quiet">The file shows none for these records</p>
      ) : !beside ? (
        <div className="scroll">
          <ByRecord records={records} fields={got.data} name="Policies and claims" />
        </div>
      ) : (
        <Table className="compare" aria-label="Policies and claims">
          <TableBody>
            {got.data.map((f) => (
              <TableRow key={f.title}>
                <TableCell component="th" scope="row">
                  {f.title}
                  <small>{f.note.replace(" – ", "–")}</small>
                </TableCell>
                {f.held.map((h, i) => (
                  <TableCell key={i}>
                    <Values held={h} tell />
                  </TableCell>
                ))}
                <TableCell className="agrees" />
                <TableCell className="adds" />
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  );
}

// ---------- numbers ----------

function useList(part: Part<"bars"> | Part<"picker">) {
  const got = useAsk(part.of, filled(part.ask, useHere()) as object);
  const answer = got.data as Row[] | Record<string, Row[]> | undefined;
  return { ...got, data: answer && (part.list ? (answer as Record<string, Row[]>)[part.list]! : (answer as Row[])) };
}
function Bars({ part }: { part: Part<"bars"> }) {
  const got = useList(part);
  const { name, value, note } = part.show as Record<string, string>;
  return (
    <Got of={got} what="the fields">
      {(rows) => (
        <Table aria-label={part.heads[0]} className="bars">
          <TableHead>
            <TableRow>
              {part.heads.map((h) => (
                <TableCell key={h}>{h}</TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {rows.map((r) => (
              <TableRow key={r[name!]}>
                <TableCell component="th" scope="row">
                  {r[name!]}
                </TableCell>
                <TableCell>
                  <div className="weight">
                    <div>
                      <i className="same" style={{ left: 0, width: `${100 * Number(r[value!])}%` }} />
                    </div>
                    <span>{Math.round(100 * Number(r[value!]))}%</span>
                  </div>
                </TableCell>
                <TableCell className="quiet">{r[note!] ? <Data>{r[note!]}</Data> : "No value"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Got>
  );
}
/** From how many points to list pairs: a filter with its counts. It stands open while nothing is listed. */
function Picker({ part }: { part: Part<"picker"> }) {
  const { state, fail } = useHere();
  const got = useList(part);
  const act = useDo();
  const [near, open] = useState<HTMLElement | null>(null);
  const [from, set] = useState(String(state.listed ?? state.keep_from));
  const [sample, take] = useState(state.sample ? String(state.sample) : "");
  const { value, start } = part.show as Record<string, string>;
  const list = () =>
    act.mutate(
      { route: part.does, given: { threshold: Number(from), sample: Number(sample) || 0 } },
      {
        onError: fail,
        onSuccess: () => {
          open(null);
          go("review");
        },
      },
    );
  const inside = (
    <Got of={got} what="the points">
      {(rows) => {
        const most = Math.max(1, ...rows.map((r) => Number(r[value!])));
        return (
          <div className="picker" onKeyDown={entered(list)}>
            <h2>From how many points?</h2>
            <div role="radiogroup" aria-label="From how many points">
              {[...rows].reverse().map((r) => (
                <button
                  key={r[start!]}
                  type="button"
                  role="radio"
                  aria-checked={String(r[start!]) === from}
                  data-in={Number(r[start!]) >= Number(from)}
                  onClick={() => set(String(r[start!]))}
                >
                  <span>{r.name}</span>
                  <i>
                    <b style={{ width: `${(100 * Number(r[value!])) / most}%` }} />
                  </i>
                  <span>{count(Number(r[value!]))}</span>
                </button>
              ))}
            </div>
            <p className="quiet">
              The more two records agree, the more points they have. The run keeps pairs from {state.keep_from} points.
              A sample takes some pairs of every height, and none is taken while its size is empty.
            </p>
            <div className="pair">
              <TextField
                label="From points"
                value={from}
                onChange={(e) => set(e.target.value)}
                slotProps={{ htmlInput: { inputMode: "decimal" } }}
              />
              <TextField
                label="Sample size"
                value={sample}
                onChange={(e) => take(e.target.value)}
                slotProps={{ htmlInput: { inputMode: "numeric" } }}
              />
            </div>
            <Button
              variant="contained"
              disabled={state.page !== "idle" || !Number.isFinite(Number(from))}
              onClick={list}
            >
              List pairs
            </Button>
          </div>
        );
      }}
    </Got>
  );
  if (state.pairs === "none") return inside;
  return (
    <div className="chips">
      <Button
        variant="outlined"
        size="small"
        endIcon={<Icon name="down" />}
        aria-haspopup="dialog"
        onClick={(e) => open(e.currentTarget)}
      >
        From {state.listed} points{state.sample ? `, a sample of ${count(state.sample)}` : ""}
      </Button>
      <Popover
        open={near !== null}
        anchorEl={near}
        onClose={() => open(null)}
        anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
        slotProps={{ paper: { sx: { width: 360, mt: 0.5 } } }}
      >
        {inside}
      </Popover>
    </div>
  );
}
const Figures = ({ part }: { part: Part<"facts"> }) => (
  <Got of={useAsk(part.of)} what="the run">
    {(x) => <Facts facts={Object.entries(part.show).map(([key, name]) => [name, count(x[key as "records"])])} />}
  </Got>
);

// ---------- what a person gives ----------

function Form({ part }: { part: Part<"form"> }) {
  const { state, kept, keep } = useHere();
  const [values, fill] = useState<Record<string, string>>(kept.typed ?? {});
  const [least, set] = useState(String(kept.at_least ?? state.at_least));
  const [more, show] = useState(false);
  const others = state.columns.filter((c) => !part.fields.some((f) => f.key === c));
  const given = Object.fromEntries(Object.entries(values).filter(([, v]) => v.trim()));
  const none = !Object.keys(given).length;
  const look = () => !none && keep({ typed: given, at_least: least });
  const field = (name: string, key: string, half = false) => (
    <TextField
      key={key}
      className={half ? "half" : ""}
      label={name}
      value={values[key] ?? ""}
      onChange={(e) => fill({ ...values, [key]: e.target.value })}
    />
  );
  return (
    <form className="form" aria-label="A customer" onSubmit={(e) => e.preventDefault()} onKeyDown={entered(look)}>
      {part.fields.filter((f) => state.columns.includes(f.key)).map((f) => field(f.name, f.key, f.half))}
      {more && others.map((c) => field(c, c))}
      {others.length > 0 && (
        <Button className="wide" onClick={() => show(!more)}>
          {more ? "Fewer" : "More"} columns
        </Button>
      )}
      <TextField
        className="half"
        label="From points"
        value={least}
        onChange={(e) => set(e.target.value)}
        slotProps={{ htmlInput: { inputMode: "decimal" } }}
      />
      <Button variant="contained" disabled={none} onClick={look} startIcon={<Icon name="search" />}>
        Find
      </Button>
    </form>
  );
}
function File({ part }: { part: Part<"file"> }) {
  const { state, kept, keep, fail } = useHere();
  const [path, write] = useState(kept[part.into as "file"] ?? "");
  const check = (to: string) => {
    write(to);
    keep({ file: to.trim() });
  };
  const choose = async () => {
    const chosen = await ask("choose").catch(fail);
    if (chosen) check(chosen);
  };
  const held = state.sources.map((x) => x.split(/[\\/]/).pop()).join(", ");
  return (
    <div className="file" onKeyDown={entered(() => check(path))}>
      <Button variant="outlined" startIcon={<Icon name="folder" />} onClick={choose}>
        Choose file
      </Button>
      <TextField
        label="or the path of a file or folder"
        value={path}
        onChange={(e) => write(e.target.value)}
        slotProps={{
          input: {
            endAdornment: path && (
              <InputAdornment position="end">
                <Tool name="Clear the path" icon="close" onClick={() => check("")} />
              </InputAdornment>
            ),
          },
        }}
      />
      {path.trim() && path.trim() !== kept.file && <Button onClick={() => check(path)}>Check it</Button>}
      {held && !kept.file && <span className="quiet">This run holds {held}</span>}
    </div>
  );
}
function Checks({ part }: { part: Part<"checks"> }) {
  const got = useAsk(part.of, filled(part.ask, useHere()) as { path: string });
  return (
    <Got of={got} what="the file">
      {(x) => (
        <>
          <Facts
            facts={[
              ["File", x.name],
              ["Records", count(x.records)],
              [
                "Columns not read",
                <Tooltip key="c" title={x[part.show.more].join(", ")}>
                  <span className="hint">{count(x[part.show.more].length)}</span>
                </Tooltip>,
              ],
            ]}
          />
          <ul className="checks">
            {x[part.show.warn].map((t) => (
              <li key={t} className="warn">
                <Icon name="warn" />
                {t}
              </li>
            ))}
            {x[part.show.good].map((t) => (
              <li key={t}>
                <Icon name="done" />
                {t}
              </li>
            ))}
          </ul>
        </>
      )}
    </Got>
  );
}
function Buttons({ part }: { part: Part<"buttons"> }) {
  const { state, page, params, kept, keep, fail } = useHere();
  const act = useDo();
  const [did, say] = useState("");
  const given = filled(part.ask, { params, kept }) as { path?: string };
  const checked = useAsk("check", given.path ? { path: given.path } : null);
  const press = (b: (typeof part.buttons)[number]) =>
    act.mutate(
      { route: b.does, given },
      {
        onError: fail,
        onSuccess: (x) => {
          if ("said" in (x as object)) say((x as { said: string }).said);
          if (given.path) keep({ file: "" });
          if (given.path || b.then) go(b.then ?? page); // a job says on its own page what it came to
        },
      },
    );
  if (given.path && !checked.data) return null;
  return (
    <div className="buttons">
      {part.buttons
        .filter((b) => holds(b.when, state))
        .map((b) => (
          <Button
            key={b.name}
            variant={b.first ? "contained" : "outlined"}
            startIcon={<Icon name={b.icon} />}
            disabled={act.isPending || checked.data?.usable === false}
            onClick={() => press(b)}
          >
            {b.name}
          </Button>
        ))}
      {did && (
        <span role="status" className="did">
          <Icon name="done" />
          {did}
        </span>
      )}
    </div>
  );
}

// ---------- what goes on ----------

function Job() {
  const job = useHere().state.job;
  if (!job) return null;
  const now = job.stages.findIndex((x) => x.seconds === null);
  return (
    <>
      <header>
        <h2 className="title">{job.title}</h2>
        <span role="timer">{clock(job.seconds)}</span>
      </header>
      <div className="job">
        <LinearProgress aria-label={job.title} />
        {job.stages.length > 0 && (
          <ol>
            {job.stages.map((x, i) => (
              <li
                key={x.title}
                aria-current={i === now ? "step" : undefined}
                className={x.seconds !== null ? "done" : ""}
              >
                <Icon name={x.seconds !== null ? "done" : i === now ? "pending" : "circle"} />
                {x.title}
                {x.seconds !== null && <span>{clock(x.seconds)}</span>}
              </li>
            ))}
          </ol>
        )}
        <p className="quiet">
          {job.last !== null && `It took ${clock(job.last)} last time. `}You can close this page, and the job goes on.
          To stop it, press Ctrl+C in the terminal. The run then stays as it was.
        </p>
      </div>
    </>
  );
}
const Text = ({ part }: { part: Part<"text"> }) => (
  <Got of={useAsk(part.of)} what="the report">
    {(x) => (
      <pre tabIndex={0} aria-label={part.title}>
        {x[part.show] || "This run has no report"}
      </pre>
    )}
  </Got>
);
const Says = ({ part }: { part: Part<"says"> }) => <p className="says">{part.text}</p>;

const BRICKS: { [B in Brick]: (props: { part: Part<B> }) => ReactNode } = {
  table: Rows,
  compare: Compare,
  records: Records,
  bars: Bars,
  picker: Picker,
  facts: Figures,
  checks: Checks,
  form: Form,
  file: File,
  buttons: Buttons,
  job: Job,
  text: Text,
  says: Says,
};
const HEADED: readonly Brick[] = ["compare"]; // these say their title themselves

/** Whether a part shows now: in its states, and while what it asks for is known. */
export function shows(part: Part, here: Pick<ReturnType<typeof useHere>, "state" | "params" | "kept">): boolean {
  const known = { ...here.kept, ...here.params };
  const asked = "ask" in part ? filled(part.ask as Record<string, string>, here) : {};
  return holds(part.when, here.state) && asked !== null && !part.without?.some((p) => known[p]);
}
/** A part of a page, under its title. */
export function PartOf({ part }: { part: Part }) {
  const here = useHere();
  const asked = "ask" in part ? filled(part.ask as Record<string, string>, here) : {};
  const hidden = useAsk("of" in part && part.hides ? part.of : "state", part.hides ? (asked as object) : null);
  const list =
    part.hides && "list" in part && part.list
      ? (hidden.data as unknown as Record<string, unknown[]>)?.[part.list]
      : null;
  // it stands beside another part with the same answer, and that one says what is wrong
  if (part.hides && (hidden.error || !list?.length)) return null;
  const Is = BRICKS[part.brick] as (props: { part: Part }) => ReactNode;
  return (
    <section className={`part ${part.brick}-part`} aria-label={part.title}>
      {part.title && !HEADED.includes(part.brick) && (
        <h2>
          {part.title}
          {part.note && <span className="quiet">{part.note}</span>}
        </h2>
      )}
      {!part.title && part.note && <p className="inset quiet">{part.note}</p>}
      <Is key={JSON.stringify(asked)} part={part} />
    </section>
  );
}
