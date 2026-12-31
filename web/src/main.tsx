// The frame round every page, as in Google Cloud's console: a bar with the run and a search, the places to go, and one
// panel or two.
import {
  Alert,
  AlertTitle,
  Badge,
  Button,
  CssBaseline,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  ThemeProvider,
  Tooltip,
} from "@mui/material";
import { QueryClientProvider } from "@tanstack/react-query";
import { type ReactNode, StrictMode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import { client, go, type Here, HereIs, type Kept, Refused, usePlace, useStateOf } from "./api";
import { count, Failed, PartOf, shows, Tool } from "./bricks";
import { Icon } from "./icons";
import { type Job, PAGES, type Problem, type State } from "./made";
import type { Page } from "./model";
import "./style.css";
import { theme } from "./theme";

const pages: readonly Page[] = PAGES;
/** Whether the window is so wide. */
function useRoom(from: number): boolean {
  const asked = matchMedia(`(min-width: ${from}px)`);
  return useSyncExternalStore(
    (tell) => {
      asked.addEventListener("change", tell);
      return () => asked.removeEventListener("change", tell);
    },
    () => asked.matches,
  );
}
/** Whether the places show their names: as a person left it, or else where there is room. Narrow windows have none. */
function useNames(): { names: boolean; turn?: () => void } {
  const [room, wide] = [useRoom(700), useRoom(1280)];
  const [left, leave] = useState(() => remembered.get());
  const names = room && (left ? left === "names" : wide);
  return room ? { names, turn: () => leave(remembered.set(names ? "icons" : "names")) } : { names };
}
/** What stays between two starts: a cookie, as each start has a port of its own, and so a storage of its own. */
const remembered = {
  get: () => {
    try {
      return /\bplaces=(\w+)/.exec(document.cookie)?.[1];
    } catch {
      return undefined;
    }
  }, // a page in a frame may have none
  set: (places: string) => {
    try {
      document.cookie = `places=${places}; max-age=31536000; samesite=strict`;
    } catch {
      /* it holds until the page closes */
    }
    return places;
  },
};
/** Where the outcome of a job is said. */
const SAID: Record<Job["name"], Page["id"]> = { build: "run", update: "run", match: "review", decide: "review" };

function App({ first }: { first: Kept }) {
  const got = useStateOf();
  const { id, params } = usePlace();
  const [kept, keep] = useState<Kept>(first);
  const [problem, fail] = useState<Problem | null>(null);
  const { names, turn } = useNames();
  const two = useRoom(names ? 1112 : 1000); // room for a list and what is open from it
  useEffect(() => fail(null), [id]);
  const state = got.data;
  if (got.error)
    return (
      <main className="one">
        <Panel name="No server">
          <header>
            <h1>No connection</h1>
          </header>
          <div className="inset">
            <Failed problem={(got.error as Refused).problem} />
          </div>
        </Panel>
      </main>
    );
  if (!state) return null;

  const wanted = pages.find((p) => p.id === id) ?? pages[0]!;
  const page = wanted.needs === "run" && state.run !== "ready" ? pages.find((p) => p.id === "run")! : wanted;
  const here: Here = {
    state,
    params,
    kept,
    page: page.id,
    single: !two,
    keep: (more) => keep((before) => ({ ...before, ...more })),
    fail: (e) => fail(e instanceof Refused ? e.problem : { error: String(e), fix: "Load the page again", lines: [] }),
  };
  const beside = page.layout === "beside";
  const draw = (at?: "list" | "open") =>
    page.part
      .filter((p) => p.at === at && shows(p, here))
      .map((p) => <PartOf key={`${page.id} ${page.part.indexOf(p)}`} part={p} />);
  const opened =
    params.place ||
    params.record ||
    (page.id === "find" && kept.typed) ||
    state.page === "listing" ||
    state.page === "applying";
  const back = () => {
    if (page.id === "find") keep({ typed: undefined });
    go(page.under ?? page.id, params.find ? { find: params.find } : {});
  };
  const said = state.job && !state.job.works && SAID[state.job.name] === page.id ? state.job.said : null;
  const head = (
    <header>
      {(page.under || (beside && !two && opened)) && <Tool name="Back" icon="back" onClick={back} />}
      <h1>{page.name}</h1>
      {page.button && Number(state[page.button.count]) > 0 && (
        <Button size="small" onClick={() => go(page.button!.to)}>
          {page.button.name} ({count(Number(state[page.button.count]))})
        </Button>
      )}
    </header>
  );
  const top = (
    <>
      {head}
      <Notices state={state} page={page} problem={problem} />
      {said && (
        <p role="status" className="did inset">
          <Icon name="done" />
          {said}
        </p>
      )}
    </>
  );
  return (
    <HereIs value={here}>
      <Bar state={state} names={names} turn={turn} />
      <Places page={page} state={state} names={names} />
      <main className={beside && two ? `beside ${page.id}` : "one"} key={page.id}>
        {(!beside || two || !opened) && (
          <Panel name={page.name} side={beside ? "list-panel" : ""}>
            {top}
            {draw(beside ? "list" : undefined)}
          </Panel>
        )}
        {beside && (two || opened) && (
          <Panel name={`${page.name}, details`} side="open-panel">
            {!two && top}
            {draw("open")}
          </Panel>
        )}
      </main>
    </HereIs>
  );
}
const Panel = ({ name, side = "", children }: { name: string; side?: string; children: ReactNode }) => (
  <section className={`panel ${side}`} aria-label={name}>
    {children}
  </section>
);

/** The bar over every page: which run this is, and the way to any record of it. */
function Bar({ state, names, turn }: { state: State; names: boolean; turn: (() => void) | undefined }) {
  const field = useRef<HTMLInputElement>(null);
  const [text, write] = useState("");
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.key !== "/" || e.target instanceof HTMLInputElement || e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      field.current?.focus();
    };
    addEventListener("keydown", press);
    return () => removeEventListener("keydown", press);
  }, []);
  const find = (e: React.KeyboardEvent) => {
    if (e.key !== "Enter" || e.nativeEvent.isComposing || !text.trim()) return;
    go("entities", { record: text.trim() });
    write("");
  };
  return (
    <header className="bar">
      {turn && (
        <Tool
          name={names ? "Fold sidebar" : "Unfold sidebar"}
          icon={names ? "fold" : "menu"}
          aria-expanded={names}
          aria-controls="places"
          onClick={turn}
        />
      )}
      <span className="logo">
        <b aria-hidden="true">名</b>nayose
      </span>
      <span className="folder" title={state.folder}>
        <Icon name="folder" />
        <span>{state.folder}</span>
      </span>
      <label className="search">
        <Icon name="lens" />
        <input
          ref={field}
          placeholder="Search a record ID"
          aria-label="Search a record ID"
          disabled={state.run !== "ready"}
          value={text}
          onChange={(e) => write(e.target.value)}
          onKeyDown={find}
        />
        <kbd>/</kbd>
      </label>
    </header>
  );
}
/** The places to go. Folded, they are icons alone, with their names under the cursor. */
function Places({ page, state, names }: { page: Page; state: State; names: boolean }) {
  const waits: Partial<Record<Page["id"], number>> = { review: state.answers, entities: state.conflicts };
  return (
    <nav id="places" className={names ? "places" : "places folded"} aria-label="Places">
      <List dense disablePadding>
        {pages
          .filter((p) => p.icon)
          .map((p) => {
            const open = p.id === (page.under ?? page.id);
            return (
              <Tooltip key={p.id} title={names ? "" : p.name} placement="right">
                <ListItemButton
                  aria-label={p.name}
                  selected={open}
                  aria-current={open ? "page" : undefined}
                  disabled={p.needs === "run" && state.run !== "ready"}
                  onClick={() => go(p.id)}
                >
                  <ListItemIcon>
                    <Badge variant="dot" color="primary" invisible={open || !waits[p.id]}>
                      <Icon name={p.icon!} full={open} />
                    </Badge>
                  </ListItemIcon>
                  <ListItemText primary={p.name} />
                </ListItemButton>
              </Tooltip>
            );
          })}
      </List>
    </nav>
  );
}

/** What went wrong, and what has changed under the page. */
function Notices({ state, page, problem }: { state: State; page: Page; problem: Problem | null }) {
  const failed = problem ?? (state.job?.problem && !state.job.works ? state.job.problem : null);
  const notice = (title: string, text: string) => (
    <div className="inset">
      <Alert severity="warning" icon={<Icon name="warn" />}>
        <AlertTitle>{title}</AlertTitle>
        {text}
      </Alert>
    </div>
  );
  return (
    <>
      {failed && (
        <div className="inset">
          <Failed problem={failed} />
        </div>
      )}
      {state.run === "outdated" &&
        notice(
          "Another version of nayose built this run",
          "Load its records again below, and build it again. The answers that you applied stay.",
        )}
      {page.id === "review" &&
        state.pairs === "stale" &&
        state.page === "idle" &&
        notice("The run has changed", "List the pairs again to see those of now")}
    </>
  );
}

export const start = (first: Kept = {}) =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <ThemeProvider theme={theme}>
          <CssBaseline enableColorScheme />
          <App first={first} />
        </ThemeProvider>
      </QueryClientProvider>
    </StrictMode>,
  );
if (!import.meta.env.VITE_SAMPLE) start();
