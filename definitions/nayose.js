// The run as a Dataform workflow (docs/dataform.md). Nothing is converted or copied: each step sends SQL of data/console
// as it is there, its dataset's name replaced by the one Dataform is set to, and the smoke run's line left out of a full
// run. To change a step, change that SQL.
//
//   check_columns → input_records ┐
//                          deploy ┴→ build → open_pairs → every check of checks.sql, as an assertion
//
// A step that fails stops the steps after it. Each check is named for what must hold, and fails where it does not.

const file = (name) => require(`data/console/${name}.sql`).query;
const sent = (sql) => (ctx) =>
  sql.split(dataform.projectConfig.vars.files_dataset).join(`${ctx.database()}.${ctx.schema()}`);

const run = { smoke: file("run"), full: file("run").replace(/^.*-- the smoke run: .*\n/m, "") }[
  dataform.projectConfig.vars.run
];
if (!run) throw new Error("workflow_settings.yaml: run is full or smoke");

// the run's statements, each from its numbered heading (-- 1. …) to the next
const [, columns, records, build, counts, model, match] = run.split(/^(?=-- \d\. )/m);

operate("deploy", sent(file("deploy")));
operate("check_columns", sent(columns));
operate("input_records", sent(records)).dependencies(["check_columns"]).hasOutput(true);
// one script: counts reads a temporary table of the build's
operate("build", sent(build + counts + model)).dependencies(["deploy", "input_records"]);
operate("open_pairs", sent(match)).dependencies(["build"]).hasOutput(true);

// Each check, from its heading (-- check_<name>: …) to its closing semicolon. Its view goes in the run's own dataset,
// the one it reads: no second dataset to make, or to give rights on.
for (const [check, name] of file("checks").matchAll(/^-- (check_\w+):[^;]*/gm)) {
  assert(name, sent(check)).dependencies(["open_pairs"]).schema(dataform.projectConfig.defaultSchema);
}
