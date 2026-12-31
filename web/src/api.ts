// The one way to the server: a route by its name, with what it is given, and its typed answer. And where the page is.
import { QueryClient, useMutation, useQuery } from "@tanstack/react-query";
import { createContext, use, useSyncExternalStore } from "react";
import { type Problem, ROUTES, type Routes, type State } from "./made";
import type { Gives, Param, Route, When } from "./model";

// ---------- the server ----------

const TOKEN = new URLSearchParams(location.search).get("token") ?? "";
export class Refused extends Error {
  constructor(public problem: Problem) {
    super(problem.error);
  }
}
const LOST: Problem = {
  error: "The page lost its server.",
  fix: "Start it again with python -m nayose.gui, and open the link that it prints.",
  lines: [],
};
type Server = (way: string, path: string, given: object) => Promise<{ ok: boolean; answer: unknown }>;
const http: Server = async (way, path, given) => {
  const words = Object.entries(given).flatMap(([k, v]) => [v].flat().map((x) => [k, String(x)]));
  const asked = way === "GET" ? `?${new URLSearchParams(words)}` : "";
  const r = await fetch(path + asked, {
    method: way,
    headers: { "X-Token": TOKEN, "Content-Type": "application/json" },
    body: way === "GET" ? null : JSON.stringify(given),
  });
  return { ok: r.ok, answer: await r.json() };
};
let server = http;
/** A stand-in for the server: the sample that runs without one. */
export const stand_in = (other: Server) => (server = other);

export async function ask<R extends Route>(route: R, given: Partial<Routes[R]["given"]> = {}): Promise<Gives<R>> {
  const [way, path] = ROUTES[route];
  const got = await server(way, path, given).catch(() => ({ ok: false, answer: LOST }));
  if (!got.ok) throw new Refused(got.answer as Problem);
  return got.answer as Gives<R>;
}

export const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } });
export const useAsk = <R extends Route>(route: R, given: Partial<Routes[R]["given"]> | null = {}) =>
  useQuery({
    queryKey: [route, given],
    queryFn: () => ask(route, given!),
    enabled: given !== null,
    placeholderData: (before) => before,
  });

/** The state, looked at each second while a job works. When the job ends, everything is read again. */
export const useStateOf = () =>
  useQuery({
    queryKey: ["state"],
    queryFn: async () => {
      const before = client.getQueryData<State>(["state"]);
      const now = await ask("state");
      if (before?.job?.works && !now.job?.works)
        void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "state" });
      return now;
    },
    refetchInterval: (q) => (q.state.data?.job?.works ? 1000 : false),
    refetchOnWindowFocus: "always",
    staleTime: 0,
  });

/** Something that is done. The state that it answers shows at once, and the rest is read again behind it. */
export const useDo = () =>
  useMutation({
    mutationFn: async ({ route, given }: { route: Route; given?: object }) => {
      const got = await ask(route, given as never);
      const state = typeof got === "object" && "folder" in got;
      if (state) client.setQueryData(["state"], got);
      const old = (name: unknown) => name !== "check" && !(state && name === "state");
      void client.invalidateQueries({ predicate: (q) => old(q.queryKey[0]) });
      return got;
    },
  });

// ---------- where the page is ----------

export type Params = Partial<Record<Param, string>>;
const place = () => location.hash;
const moved = (tell: () => void) => {
  addEventListener("hashchange", tell);
  return () => removeEventListener("hashchange", tell);
};
export function usePlace(): { id: string; params: Params } {
  const [id = "", query] = useSyncExternalStore(moved, place).slice(1).split("?");
  return { id, params: Object.fromEntries(new URLSearchParams(query)) };
}
export function go(page: string, params: Params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
  location.hash = query ? `${page}?${query}` : page;
}

/** What is typed here and stands in no address: a file's path, and a customer described by hand. */
export type Kept = {
  file?: string | undefined;
  typed?: Record<string, string> | undefined;
  at_least?: string | undefined;
};
export type Here = {
  state: State;
  page: string;
  single: boolean;
  params: Params;
  kept: Kept;
  keep: (more: Kept) => void;
  fail: (e: unknown) => void;
};
export const HereIs = createContext<Here>(null!);
export const useHere = () => use(HereIs);

/** What a part asks with, its {words} filled in: null while one of them is missing. `at_least` and `find` may be. */
export function filled(
  asked: Readonly<Record<string, string | undefined>> | undefined,
  { params, kept }: Pick<Here, "params" | "kept">,
): object | null {
  const given: Record<string, unknown> = {};
  for (const [key, word] of Object.entries(asked ?? {})) {
    const name = word!.slice(1, -1) as Param;
    const value = params[name] ?? kept[name as keyof Kept];
    if (value) given[key] = value;
    else if (name !== "at_least" && name !== "find") return null;
  }
  return given;
}

export function holds(when: When | undefined, s: State): boolean {
  const { answers, conflicts, ...states } = when ?? {};
  if ((answers && !s.answers) || (conflicts && !s.conflicts)) return false;
  return Object.entries(states).every(([k, v]) => ([] as string[]).concat(v as string).includes(s[k as "run"]));
}
