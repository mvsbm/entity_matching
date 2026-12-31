// Makes src/made.ts from the two things that describe the page: nayose/gui.py, what the server gives, and pages.toml,
// what each page shows of it. TypeScript then refuses a page that asks for what isn't there. PYTHON names another Python
// than .venv's.
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse } from "smol-toml";

type Schema = {
  $ref?: string;
  type?: string;
  enum?: string[];
  const?: string;
  anyOf?: Schema[];
  items?: Schema;
  properties?: Record<string, Schema>;
  additionalProperties?: Schema | boolean;
  description?: string;
};
type Content = { content?: { "application/json": { schema: Schema } } };
type Route = {
  operationId: string;
  parameters?: { name: string; schema: Schema }[];
  requestBody?: Content;
  responses: Record<string, Content>;
};

const read = (file: string) => readFileSync(new URL(file, import.meta.url), "utf8");
const root = fileURLToPath(new URL("..", import.meta.url));
const say = `
import json, sys
from nayose.gui import described
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(described()))`;
const python = process.env.PYTHON ?? (process.platform === "win32" ? ".venv/Scripts/python" : ".venv/bin/python");
const api = JSON.parse(execFileSync(python, ["-c", say], { cwd: root, encoding: "utf8" })) as {
  paths: Record<string, Record<string, Route>>;
  components: { schemas: Record<string, Schema> };
};
const named = (ref: string) =>
  ref
    .split("/")
    .pop()!
    .replace(/_(\w+)_$/, "Of$1"); // Listed[PairRow] is ListedOfPairRow

function type(s: Schema): string {
  if (s.$ref) return named(s.$ref);
  if (s.anyOf) return s.anyOf.map(type).join(" | ");
  if (s.const) return JSON.stringify(s.const);
  if (s.enum) return s.enum.map((x) => JSON.stringify(x)).join(" | ");
  if (s.type === "array") return `(${type(s.items!)})[]`;
  if (s.properties)
    return `{ ${Object.entries(s.properties)
      .map(([k, v]) => `${k}: ${type(v)}`)
      .join("; ")} }`;
  if (s.type === "object")
    return `Record<string, ${typeof s.additionalProperties === "object" ? type(s.additionalProperties) : "unknown"}>`;
  return (
    { string: "string", integer: "number", number: "number", boolean: "boolean", null: "null" }[s.type ?? ""] ??
    "unknown"
  );
}
const body = (r?: Content) => (r?.content ? type(r.content["application/json"].schema) : "null");
const given = (r: Route) =>
  r.requestBody
    ? body(r.requestBody)
    : `{ ${(r.parameters ?? []).map((p) => `${p.name}: ${type(p.schema)}`).join("; ")} }`;

const routes = Object.entries(api.paths).flatMap(([path, ways]) =>
  Object.entries(ways).map(([way, r]) => ({ path, way, r })),
);
const lines = [
  "// Written by make.ts from nayose/gui.py and pages.toml: change it there.",
  'import type { Page } from "./model";',
  ...Object.entries(api.components.schemas)
    .filter(([name]) => !/ValidationError/.test(name))
    .map(
      ([name, s]) => `/** ${s.description?.replace(/\s+/g, " ") ?? name} */\nexport type ${named(name)} = ${type(s)};`,
    ),
  "/** Each route by its name: what it is given, and what it gives. */",
  "export type Routes = {",
  ...routes.map(({ r }) => `  ${r.operationId}: { given: ${given(r)}; gives: ${body(r.responses["200"])} };`),
  "};",
  "export const ROUTES = {",
  ...routes.map(({ path, way, r }) => `  ${r.operationId}: ["${way.toUpperCase()}", "${path}"],`),
  "} as const;",
  `export const PAGES = ${JSON.stringify(parse(read("pages.toml")).page, null, 1)} as const satisfies readonly Page[];`,
];
writeFileSync(new URL("src/made.ts", import.meta.url), `${lines.join("\n")}\n`);
