// nayose as a Dataform workflow (docs/dataform.md). Nothing is converted or copied: each step sends SQL of data/console
// as it is there, its dataset's name alone replaced by the one Dataform is set to. To change a step, change that SQL.
//
//   check_columns → input_records ┐
//                          deploy ┴→ build → matched → every check of checks.sql, as an assertion
//
// A step that fails stops the steps after it. Each check is named for what must hold, and fails where it does not.

const file = (name) => require(`data/console/${name}.sql`).query;
const sent = (sql) => (ctx) =>
  sql.split("YOUR_PROJECT.cif_dm_masked_data").join(`${ctx.database()}.${ctx.schema()}`);

// the run's statements, each from its numbered heading (-- 1. …) to the next
const [, columns, records, build, counts, model, match] =
  file(`${dataform.projectConfig.vars.run}_run`).split(/^(?=-- \d\. )/m);

operate("deploy", sent(file("deploy")));
operate("check_columns", sent(columns));
operate("input_records", sent(records)).dependencies(["check_columns"]).hasOutput(true);
// one script: counts reads a temporary table of the build's
operate("build", sent(build + counts + model)).dependencies(["deploy", "input_records"]);
operate("matched", sent(match)).dependencies(["build"]).hasOutput(true);

// Each check, from its heading (-- check_<name>: …) to its closing semicolon. Its view goes in the run's own dataset,
// the one it reads: no second dataset to make, or to give rights on.
for (const [check, name] of file("checks").matchAll(/^-- (check_\w+):[^;]*/gm)) {
  assert(name, sent(check)).dependencies(["matched"]).schema(dataform.projectConfig.defaultSchema);
}
