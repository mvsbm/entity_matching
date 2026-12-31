// What pages.toml may say. Every brick, route, field and state in it is checked against the API's own types (made.ts).
import type { Field, Named, Routes, State } from "./made";

/** Records side by side, field by field: a pair, and an entity. */
export type Beside = { records: Named[]; fields: Field[] };
export type Route = keyof Routes;
export type Gives<R extends Route> = Routes[R]["gives"];
/** What a part can be asked with: from the page's address (record, place, find), or typed here and never kept. */
export type Param = "record" | "place" | "find" | "file" | "typed" | "at_least";
export type Icon = "pairs" | "entities" | "run" | "search" | "check" | "build" | "add" | "again" | "save";
type PageId = "review" | "answers" | "entities" | "find" | "run";

type Key<T> = Extract<keyof T, string>;
type RowOf<T> = T extends { rows: (infer X)[] } ? X : T extends (infer X extends object)[] ? X : never;
type OneOrMore<T> = T | readonly T[];
type Ask<R extends Route> = { readonly [K in keyof Routes[R]["given"]]?: `{${Param}}` };
type Numbers<T> = { [K in Key<T>]: T[K] extends number | null ? K : never }[Key<T>];
type Texts<T> = { [K in Key<T>]: T[K] extends string[] ? K : never }[Key<T>];

/** A column: a field of the row under a name, drawn as a text unless it says otherwise. */
export type Column<K extends string = string> = { name: string; key: K; as?: "points" | "count" | "decision" | "sign" };
/** The lists that the API gives: a route's own, or one inside its answer. `P` is what a part says about its fields. */
type Lists<P extends "columns" | "show"> = {
  [R in Route]:
    | (RowOf<Gives<R>> extends never ? never : { of: R; ask?: Ask<R>; list?: undefined } & Fields<RowOf<Gives<R>>>[P])
    | {
        [L in Key<Gives<R>>]: Gives<R>[L] extends (infer X extends object)[]
          ? { of: R; ask?: Ask<R>; list: L } & Fields<X>[P]
          : never;
      }[Key<Gives<R>>];
}[Route];
type Fields<X> = {
  columns: { columns: readonly Column<Key<X>>[] };
  show: { show: { readonly name: Key<X>; readonly value: Key<X>; readonly note?: Key<X>; readonly start?: Key<X> } };
};

export type When = {
  run?: OneOrMore<State["run"]>;
  page?: OneOrMore<State["page"]>;
  pairs?: OneOrMore<State["pairs"]>;
  answers?: "some";
  conflicts?: "some";
};
export type Button = {
  name: string;
  icon: Icon;
  does: "decide" | "build" | "update" | "save";
  first?: boolean;
  then?: PageId;
  when?: When;
};

type Bricks = {
  /** Things in rows. Pressed, a row opens; `each` is what can be done with one; `find` filters them. */
  table: Lists<"columns"> & {
    opens?: { page: PageId; with: { readonly [P in Param]?: string } };
    find?: string;
    empty?: string;
    each?: readonly ("turn" | "drop")[];
  };
  /** Two records side by side, what their comparison says, and the answer to it. */
  compare: { of: "pair"; ask: Ask<"pair"> };
  /** Records under each other, with what they share. */
  records: { of: "entity"; ask: Ask<"entity"> };
  /** How full each thing is, with an example. */
  bars: Lists<"show"> & { heads: readonly [string, string, string] };
  /** Bars that choose from where on. */
  picker: Lists<"show"> & { does: "match" };
  /** A few numbers that say how it stands. */
  facts: { of: "figures"; show: { readonly [K in Numbers<Gives<"figures">>]?: string } };
  /** What is in order, and what to look at. */
  checks: {
    of: "check";
    ask: Ask<"check">;
    show: { good: Texts<Gives<"check">>; warn: Texts<Gives<"check">>; more: Texts<Gives<"check">> };
  };
  /** What is asked of a person. */
  form: { into: Param; fields: readonly { name: string; key: string; half?: boolean }[] };
  /** A file to read. */
  file: { into: Param };
  /** What a person can do here. */
  buttons: { ask?: { path: `{${Param}}` }; buttons: readonly Button[] };
  /** The job that works, stage by stage. */
  job: object;
  /** A long text, as it was written. */
  text: { of: "report"; show: Key<Gives<"report">> };
  /** What to do where there is nothing yet. */
  says: { text: string };
};
export type Brick = keyof Bricks;
export type Part<B extends Brick = Brick> = {
  [K in B]: {
    brick: K;
    title?: string;
    note?: string;
    at?: "list" | "open";
    hides?: boolean;
    when?: When;
    without?: readonly Param[];
  } & Bricks[K];
}[B];
export type Page = {
  id: PageId;
  name: string;
  icon?: Icon;
  under?: PageId;
  layout: "one" | "beside";
  needs?: "run";
  button?: { name: string; count: Numbers<State>; to: PageId };
  part: readonly Part[];
};
