// Holds the pages to the rules of m3.toml. It opens each scene of the sample in Chrome at Material's five window
// sizes, by day and by night, and measures what stands there.
//
//   npm run rules                      every rule; exit code 1 if one is broken
//   npm run rules -- --quotes FOLDER   first finds each rule's words in the pages of the documentation, saved as text
//   npm run rules -- --page FILE       another build of the page
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "smol-toml";

type Rule = {
  id: string;
  says: string;
  quote?: string;
  instead?: string;
  console?: string;
  from: string;
  check: string;
  at?: string[];
  scene?: string;
  [key: string]: unknown;
};
type Fault = { rule: string; where: string; what: string };
const here = (file: string) => fileURLToPath(new URL(file, import.meta.url));
const option = (name: string) =>
  process.argv.includes(name) ? process.argv[process.argv.indexOf(name) + 1] : undefined;
const read = parse(readFileSync(here("m3.toml"), "utf8")) as unknown as {
  rule: Rule[];
  console: Rule[];
  judged: Rule[];
};
// the console's rules are measured as the others are
const book = { rule: [...read.rule, ...read.console], judged: read.judged };
const page = option("--page") ?? here("dist/sample/index.html");
const css = readFileSync(option("--css") ?? here("src/style.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

const SIZES = {
  compact: [412, 915],
  medium: [700, 900],
  expanded: [1000, 800],
  large: [1440, 900],
  "extra-large": [1720, 1000],
} as const;
const held = JSON.parse(readFileSync(here("sample.json"), "utf8")) as {
  pair: { records: { id: string }[] }[];
  entities: { record: string }[];
};
const [twice, joined] = [held.pair[4]!.records[1]!.id, held.entities[0]!.record];
const SCENES: Record<string, string> = {
  // a name, and the address that shows it. In one that ends in "turned", the sidebar is folded, or unfolded
  pair: "?scene=listed#review?place=4",
  list: "?scene=listed#review",
  found: `?scene=listed#review?find=${twice}`,
  unlisted: "?scene=#review",
  answered: "?scene=answered#review?place=2",
  stale: "?scene=stale#review",
  listing: "?scene=listing#review",
  answers: "?scene=answered#answers",
  waits: "?scene=answered#run",
  entities: "#entities",
  entity: `#entities?record=${joined}`,
  conflict: "?scene=conflict#entities",
  find: "?scene=file#find",
  found_one: "#find",
  run: "#run",
  file: "?scene=file#run",
  building: "?scene=building#run",
  outdated: "?scene=outdated#run",
  none: "?scene=none#run",
  failed: "?scene=failed#run",
  slow: "?scene=slow#review?place=2",
  lost: "?scene=lost",
  pair_turned: "?scene=listed#review?place=4",
  entity_turned: `#entities?record=${joined}`,
  run_turned: "?scene=file#run",
};
const faults: Fault[] = [];
const measured = new Map<string, number>(book.rule.map((r) => [r.id, 0]));
const count = (id: string, n = 1) => measured.set(id, measured.get(id)! + n);

// ---------- what needs no browser: the words of the documentation, and the style sheet ----------

const plain = (text: string) => text.replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, " ");
const folder = option("--quotes");
if (folder)
  for (const r of [...book.rule, ...book.judged]) {
    const text = plain(readFileSync(join(folder, `${r.from.replaceAll("/", "_")}.md`), "utf8"));
    if (!text.toLowerCase().includes(plain(r.quote ?? r.says ?? r.instead).toLowerCase()))
      faults.push({ rule: r.id ?? "judged", where: r.from, what: `the page doesn't say: ${r.says ?? r.instead}` });
  }
const lines = css
  .split(/[;{}]/)
  .map((x) => x.trim())
  .filter(Boolean);
const STATIC: Record<string, (r: Rule) => string[]> = {
  css_never: (r) => lines.filter((l) => new RegExp(r.of as string).test(l)),
  css_line: (r) => lines.filter((l) => new RegExp(r.of as string).test(l) && !l.includes(r.in as string)),
  steps: (r) =>
    lines
      .filter((l) => new RegExp(`^(${r.of})\\s*:`).test(l))
      .filter((l) =>
        [...l.slice(l.indexOf(":")).matchAll(/-?(\d+(?:\.\d+)?)px/g)].some(
          (m) => !(r.in as number[]).includes(Number(m[1])),
        ),
      ),
};
for (const r of book.rule.filter((x) => STATIC[x.check])) {
  count(r.id, lines.length);
  for (const what of STATIC[r.check]!(r)) faults.push({ rule: r.id, where: "style.css", what });
}

// ---------- what stands on a page: this function runs inside it ----------

function measure(rules: Rule[], size: string): { faults: [string, string][]; measured: [string, number][] } {
  const found: [string, string][] = [];
  const seen: [string, number][] = [];
  const above = function* (n: Node | null) {
    for (; n; n = n.parentNode) if (n instanceof Element) yield n;
  };
  const visible = (e: Element) => {
    const b = e.getBoundingClientRect();
    return b.width > 0 && b.height > 0 && e.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  };
  const all = (of: string, root: ParentNode = document) => [...root.querySelectorAll(of)].filter(visible);
  const name = (e: Element) => {
    const { innerText, placeholder } = e as HTMLInputElement;
    const said = innerText || e.getAttribute("aria-label") || placeholder || "";
    return `<${[e.tagName.toLowerCase(), ...e.classList].join(".")}> ${said.replace(/\s+/g, " ").slice(0, 50)}`;
  };
  const box = (e: Element) => e.getBoundingClientRect();
  const near = (a: number, b: number, by = 1) => Math.abs(a - b) <= by;
  const pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
  const known = new Map<string, number[]>();
  const rgba = (color: string) => {
    if (!known.has(color)) {
      pen.clearRect(0, 0, 1, 1);
      pen.fillStyle = "#000";
      pen.fillStyle = color;
      pen.fillRect(0, 0, 1, 1);
      const d = pen.getImageData(0, 0, 1, 1).data;
      known.set(color, [d[0]!, d[1]!, d[2]!, d[3]! / 255]);
    }
    return known.get(color)!;
  };
  const over = (a: number[], b: number[]) => [0, 1, 2].map((i) => a[i]! * a[3]! + b[i]! * (1 - a[3]!)).concat(1);
  /** The color behind a node: every fill above it in the tree, down to the first that lets nothing through. */
  const behind = (n: Node | null) => {
    const fills: number[][] = [];
    for (const e of above(n)) {
      const c = rgba(getComputedStyle(e).backgroundColor);
      if (c[3]! > 0.01) fills.push(c);
      if (c[3]! > 0.99) break;
    }
    return fills.reverse().reduce((under, c) => over(c, under), [255, 255, 255, 1]);
  };
  const light = (c: number[]) => {
    const [r, g, b] = c.slice(0, 3).map((v) => ((v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)) as [
      number,
      number,
      number,
    ];
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a: number[], b: number[]) => {
    const [x, y] = [light(a), light(b)].sort((p, q) => q - p) as [number, number];
    return (x + 0.05) / (y + 0.05);
  };
  const off = (n: Node) => [...above(n)].some((e) => e.matches("[disabled], :disabled, [aria-disabled=true]"));
  const texts = (root: Node = document.body): Text[] => {
    const out: Text[] = [];
    const walk = (n: Node) => {
      if (n instanceof Text) {
        if (n.data.trim() && n.parentElement && visible(n.parentElement)) {
          const r = document.createRange();
          r.selectNodeContents(n);
          if (r.getBoundingClientRect().width > 0) out.push(n);
        }
        return;
      }
      if (n instanceof Element && (/^(STYLE|SCRIPT|SVG)$/i.test(n.tagName) || n.matches(".hidden, [role=tooltip]")))
        return;
      n.childNodes.forEach(walk);
    };
    walk(root);
    return out;
  };
  const style = (n: Text) => getComputedStyle(n.parentElement!);
  const root = getComputedStyle(document.documentElement);
  const primary = rgba(root.getPropertyValue("--mui-palette-primary-main").trim()).join();
  const PRESSED =
    ".MuiButton-root, .MuiIconButton-root, .MuiListItemButton-root, tr.opens, [role=radio], " +
    ".MuiTextField-root, .search, .filter";
  const said = (e: Element, unless?: string) =>
    texts(e)
      .filter((t) => !t.parentElement!.closest(`kbd, [lang=ja], pre, .quiet:not(p)${unless ? `, ${unless}` : ""}`))
      .map((t, i, l) => (i && l[i - 1]!.parentElement !== t.parentElement ? " " : "") + t.data)
      .join("")
      .replace(/\s+/g, " ")
      .trim();
  const limits = (r: Rule, n: number) =>
    r.is !== undefined
      ? near(n, r.is === "window" ? innerWidth : (r.is as number))
      : n >= ((r.min as number) ?? -1e9) - 0.5 && n <= ((r.max as number) ?? 1e9) + 0.5;
  const each = (r: Rule, items: Element[], bad: (e: Element) => string | false | null | undefined) => {
    seen.push([r.id, items.length]);
    for (const e of items) {
      const what = bad(e);
      if (what) found.push([r.id, `${name(e)}: ${what}`]);
    }
  };
  const all_texts = texts();
  const WEIGHTS: Record<string, [number, number[]]> = {
    57: [64, [400, 500]],
    45: [52, [400, 500]],
    36: [44, [400, 500]],
    32: [40, [400, 500]],
    28: [36, [400, 500]],
    24: [32, [400, 500]],
    22: [28, [400, 500]],
    16: [24, [400, 500, 700]],
    14: [20, [400, 500, 700]],
    12: [16, [400, 500, 700]],
    11: [16, [500, 700]],
  };
  const JA = /[぀-ヿ一-鿿]/;

  const CHECKS: Record<string, (r: Rule) => void> = {
    gap: (r) => {
      const [a, b] = (r.of as string[]).map((q) => all(q)[0]);
      if (a && b) {
        seen.push([r.id, 1]);
        const d = box(b).left - box(a).right;
        if (!near(d, r.is as number)) found.push([r.id, `${d}px between the panes`]);
      }
    },
    number: (r) => {
      const n = all(r.of as string).length;
      seen.push([r.id, 1]);
      if (n < ((r.min as number) ?? 0) || n > ((r.max as number) ?? 1e9)) found.push([r.id, `${n} of ${r.of}`]);
    },
    each_number: (r) =>
      each(r, all(r.of as string), (e) => {
        const n = all(r.inner as string, e).length;
        return (n < ((r.min as number) ?? 0) || n > ((r.max as number) ?? 1e9)) && `${n} of ${r.inner}`;
      }),
    each_attribute: (r) =>
      each(r, all(r.of as string), (e) => {
        const v =
          e.getAttribute(r.attribute as string) ??
          String((e as unknown as Record<string, unknown>)[r.attribute as string] ?? "");
        return (r.like ? !new RegExp(r.like as string).test(v) : v !== r.is) && `${r.attribute} is ${v || "missing"}`;
      }),
    same_attributes: (r) =>
      each(r, all(r.of as string), (e) => {
        const [a, b] = (r.attributes as string[]).map((k) => e.getAttribute(k));
        return a !== b && `${a} and ${b}`;
      }),
    one_kind: (r) => {
      const kinds = new Set(
        all(".MuiInputBase-root").map(
          (e) => ["Outlined", "Filled", "Standard"].find((k) => e.matches(`.Mui${k}Input-root`)) ?? "bare",
        ),
      );
      seen.push([r.id, kinds.size]);
      if (kinds.size > 1) found.push([r.id, [...kinds].join(", ")]);
    },
    inside: (r) => {
      const lost = all_texts.filter(
        (t) => t.parentElement!.closest("main") && !t.parentElement!.closest(r.in as string),
      );
      seen.push([r.id, all_texts.length]);
      if (lost[0]) found.push([r.id, `outside: ${lost[0].data.slice(0, 40)}`]);
    },
    size: (r) =>
      each(r, all(r.of as string), (e) => {
        const v = box(e)[r.side as "width"];
        return !limits(r, v) && `${r.side} ${v.toFixed(0)}`;
      }),
    edge: (r) =>
      each(r, all(r.of as string), (e) => {
        const b = box(e);
        const v = r.side === "left" ? b.left : r.side === "bottom" ? innerHeight - b.bottom : innerWidth - b.right;
        return !limits(r, v) && `${v}px from the ${r.side}`;
      }),
    full: (r) =>
      each(
        r,
        all(r.of as string),
        (e) => !(e as HTMLElement).innerText.trim() && !e.querySelector("[role=progressbar], .waiting") && "empty",
      ),
    fixed: (r) =>
      each(r, all(r.of as string), (e) => {
        const at = box(e).top;
        const panes = all(".panel, .scroll, .body");
        panes.forEach((p) => (p.scrollTop = 200));
        scrollTo(0, 200);
        const now = box(e).top;
        panes.forEach((p) => (p.scrollTop = 0));
        scrollTo(0, 0);
        return !near(at, now) && "moves";
      }),
    inert: (r) =>
      each(
        r,
        all(r.of as string),
        (e) => ((e as HTMLElement).tabIndex >= 0 || getComputedStyle(e).cursor === "pointer") && "looks like a button",
      ),
    chosen: (r) => {
      const n = all("table.list tr.opens").length ? all("table.list tr.Mui-selected").length : -1;
      if (n < 0) return;
      seen.push([r.id, 1]);
      const two = all(".panel").length > 1;
      const open = /place=|record=/.test(location.hash);
      if (two && open && n !== 1 && !document.querySelector(".open-panel .MuiAlert-root, .open-panel .waiting"))
        found.push([r.id, `${n} chosen beside what is open`]);
      if (!two && n) found.push([r.id, "chosen in a single pane"]);
    },
    nested: (r) =>
      each(
        r,
        all("main *").filter(
          (e) =>
            parseFloat(getComputedStyle(e).borderTopLeftRadius) >= 4 &&
            rgba(getComputedStyle(e).backgroundColor)[3]! > 0,
        ),
        (e) => {
          const mine = parseFloat(getComputedStyle(e).borderTopLeftRadius);
          const outer = [...above(e.parentNode)].find(
            (x) =>
              parseFloat(getComputedStyle(x).borderTopLeftRadius) >= 4 &&
              rgba(getComputedStyle(x).backgroundColor)[3]! > 0,
          );
          return (
            outer &&
            mine < 100 &&
            parseFloat(getComputedStyle(outer).borderTopLeftRadius) === mine &&
            box(outer).height > box(e).height + 1 &&
            `${mine}px in ${name(outer)}`
          );
        },
      ),
    layers: (r) =>
      each(
        r,
        all("main *").filter(
          (e) =>
            parseFloat(getComputedStyle(e).borderTopLeftRadius) > 0 &&
            rgba(getComputedStyle(e).backgroundColor)[3]! > 0.99,
        ),
        (e) =>
          behind(e).map(Math.round).join() === behind(e.parentNode).map(Math.round).join() &&
          "has the color of what it lies on",
      ),
    type_scale: (r) => {
      seen.push([r.id, all_texts.length]);
      for (const t of all_texts) {
        const s = style(t);
        if (t.parentElement!.closest("pre")) continue;
        const line = WEIGHTS[parseFloat(s.fontSize)];
        const high = parseFloat(s.lineHeight);
        if (
          !line ||
          !line[1].includes(Number(s.fontWeight)) ||
          !(near(high, line[0], 0.6) || near(high, line[0] * 1.07, 0.6) || near(high, 25.68, 0.6))
        )
          found.push([r.id, `${s.fontWeight} ${s.fontSize}/${s.lineHeight}: ${t.data.trim().slice(0, 30)}`]);
      }
    },
    japanese: (r) => {
      for (const t of all_texts.filter((x) => JA.test(x.data) && !x.parentElement!.closest(".logo"))) {
        seen.push([r.id, 1]);
        const s = style(t);
        const line = WEIGHTS[parseFloat(s.fontSize)]?.[0] ?? 0;
        if (parseFloat(s.lineHeight) < line * (r.is as number) - 0.6)
          found.push([r.id, `${s.fontSize}/${s.lineHeight}: ${t.data.trim().slice(0, 20)}`]);
      }
    },
    style: (r) =>
      each(r, all(r.of as string), (e) => {
        const v = getComputedStyle(e).getPropertyValue(r.property as string);
        return !(r.in as string[]).includes(v) && v;
      }),
    line_length: (r) =>
      each(r, all("p, li"), (e) => {
        const s = (e as HTMLElement).innerText.trim();
        const range = document.createRange();
        range.selectNodeContents(e);
        const rows =
          new Set([...range.getClientRects()].filter((b) => b.width > 20).map((b) => Math.round(b.top / 8))).size || 1;
        return (
          s.length > (r.max as number) &&
          s.length / rows > (r.max as number) &&
          `${Math.round(s.length / rows)} characters in a line`
        );
      }),
    cut_off: (r) => {
      const cut = [
        ...new Set(
          all_texts.map((t) =>
            [...above(t.parentElement)]
              .slice(0, 4)
              .find(
                (e) => ["hidden", "clip"].includes(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth + 1,
              ),
          ),
        ),
      ].filter(Boolean) as Element[];
      seen.push([r.id, all_texts.length]);
      for (const e of cut)
        if (!e.closest("[title]") && ![...above(e)].some((x) => x.matches("[title]"))) found.push([r.id, name(e)]);
    },
    contrast: (r) => {
      seen.push([r.id, all_texts.length]);
      for (const t of all_texts.filter((x) => !off(x))) {
        const s = style(t);
        const big = parseFloat(s.fontSize) >= 24 || (parseFloat(s.fontSize) >= 18.6 && Number(s.fontWeight) >= 700);
        const ground = behind(t.parentElement);
        const c = contrast(over(rgba(s.color), ground), ground);
        if (c < (big ? (r.large as number) : (r.small as number)) - 0.01)
          found.push([r.id, `${c.toFixed(2)}: ${t.data.trim().slice(0, 40)}`]);
      }
    },
    links: (r) =>
      each(r, all(".MuiLink-root"), (e) => {
        const s = getComputedStyle(e);
        return (
          (!s.textDecorationLine.includes("underline") || rgba(s.color).join() !== primary) &&
          "not underlined in primary"
        );
      }),
    target: (r) =>
      each(
        r,
        all(PRESSED).filter((e) => !off(e) && !e.closest("[role=tooltip]")),
        (e) => {
          e.scrollIntoView({ block: "center", inline: "center" });
          const b = box(e);
          const half = (r.is as number) / 2 - 1;
          const [x, y] = [b.left + b.width / 2, b.top + b.height / 2];
          const missed = [
            [-half, 0],
            [half, 0],
            [0, -half],
            [0, half],
          ].filter(([dx, dy]) => {
            const p = [x + dx!, y + dy!];
            if (p[0]! < 0 || p[1]! < 0 || p[0]! > innerWidth || p[1]! > innerHeight) return false;
            const hit = document.elementFromPoint(p[0]!, p[1]!);
            return !hit || !(e.contains(hit) || hit === e);
          });
          return missed.length > 0 && `${b.width.toFixed(0)}×${b.height.toFixed(0)}`;
        },
      ),
    apart: (r) =>
      each(r, all(r.of as string), (e) => {
        const b = box(e);
        const other = all(r.of as string).find(
          (o) =>
            o !== e &&
            box(o).left >= b.right - 1 &&
            box(o).top < b.bottom &&
            box(o).bottom > b.top &&
            box(o).left - b.right < (r.min as number) - 0.5,
        );
        return other && `${(box(other).left - b.right).toFixed(0)}px before ${name(other)}`;
      }),
    button_contrast: (r) =>
      each(
        r,
        all(".MuiButton-root").filter((e) => !off(e)),
        (e) => {
          const v = e.matches(".MuiButton-contained") ? "filled" : "outlined";
          const label = texts(e)[0];
          if (!label) return;
          const ground = behind(e.parentNode);
          const fill = v === "outlined" ? over(rgba(style(label).color), ground) : behind(label.parentElement);
          const c = contrast(fill, ground);
          return c < (r.is as number) && `${v}, ${c.toFixed(2)}`;
        },
      ),
    icon_contrast: (r) =>
      each(
        r,
        all("svg.icon").filter((e) => !off(e)),
        (e) => {
          const ground = behind(e.parentElement);
          const c = contrast(over(rgba(getComputedStyle(e).fill), ground), ground);
          return c < (r.is as number) && c.toFixed(2);
        },
      ),
    words: (r) =>
      each(
        r,
        all(r.of as string).filter((e) => !(r.unless && e.matches(r.unless as string))),
        (e) => {
          const s = said(e, r.unless as string);
          const long = r.max_words !== undefined && s.split(" ").length > (r.max_words as number);
          const never = r.never !== undefined && new RegExp(r.never as string).test(s);
          return s !== "" && (long || never) && s.slice(0, 90);
        },
      ),
    one_line: (r) =>
      each(r, all(r.of as string), (e) => {
        const t = texts(e);
        const tops = new Set(
          t.flatMap((x) => {
            const g = document.createRange();
            g.selectNodeContents(x);
            return [...g.getClientRects()].map((b) => Math.round((b.top + b.height / 2) / 10));
          }),
        );
        return Math.max(...tops) - Math.min(...tops) > 1 && "wraps";
      }),
    stretch: (r) =>
      each(r, all(r.of as string), (e) => {
        const g = document.createRange();
        g.selectNodeContents(e);
        const parts = [...g.getClientRects()].filter((b) => b.width);
        const inner = Math.max(...parts.map((b) => b.right)) - Math.min(...parts.map((b) => b.left));
        return box(e).width - inner > (r.max as number) && `${box(e).width.toFixed(0)} wide for ${inner.toFixed(0)}`;
      }),
    two_cues: (r) =>
      each(r, all("table.list tr.Mui-selected"), (e) => {
        const other = all("table.list tr.opens:not(.Mui-selected)")[0];
        const look = (x: Element) => {
          const c = getComputedStyle(x.querySelector("td")!);
          return c.fontWeight + (c.boxShadow === "none");
        };
        return other && look(e) === look(other) && "differs in color alone";
      }),
    headings: (r) => {
      const levels = all("h1, h2, h3, h4").map((e) => Number(e.tagName[1]));
      seen.push([r.id, levels.length]);
      levels.forEach((l, i) => {
        if (l > (levels[i - 1] ?? 0) + 1) found.push([r.id, `h${l} after h${levels[i - 1] ?? 0}`]);
      });
    },
    regions: (r) =>
      each(
        r,
        all(".panel, nav, form, [role=group], [role=radiogroup], table"),
        (e) => !e.getAttribute("aria-label") && "no name",
      ),
    below: (r) =>
      each(r, all(r.of as string), (e) => {
        const b = box(e);
        const next = all(r.of as string)
          .filter((o) => box(o).top >= b.bottom - 1 && box(o).left < b.right && box(o).right > b.left)
          .sort((p, q) => box(p).top - box(q).top)[0];
        return (
          next &&
          next.parentElement === e.parentElement &&
          box(next).top - b.bottom < (r.min as number) - 0.5 &&
          `${(box(next).top - b.bottom).toFixed(0)}px`
        );
      }),
    field_label: (r) =>
      each(r, all(".MuiTextField-root"), (e) => {
        const cut = texts(e)
          .map((t) => t.parentElement!)
          .find((p) => p.scrollWidth > p.clientWidth + 1 && getComputedStyle(p).overflow !== "visible");
        return cut && "its label is cut";
      }),
    said: (r) =>
      each(
        r,
        all(r.of as string),
        (e) =>
          !new RegExp(r.word as string, "i").test((e.closest(r.in as string) as HTMLElement)?.innerText ?? "") &&
          "says nothing about it",
      ),
    strongest: (r) => {
      const chief = all("main .MuiButton-contained").filter((e) => !off(e));
      if (!chief.length) return;
      const fill = (e: Element) => contrast(behind(e), behind(e.parentNode));
      const best = Math.min(...chief.map(fill));
      each(
        r,
        all("main *").filter(
          (e) =>
            !e.closest(".MuiButton-root, i, svg, b") &&
            parseFloat(getComputedStyle(e).borderTopLeftRadius) > 0 &&
            rgba(getComputedStyle(e).backgroundColor)[3]! > 0.5,
        ),
        (e) => {
          const c = contrast(behind(e), behind(e.parentNode));
          return c >= best && `stands out more than the action, ${c.toFixed(1)} against ${best.toFixed(1)}`;
        },
      );
    },
    largest: (r) => {
      const chief = Math.max(0, ...all("main .MuiButton-contained").map((e) => box(e).height));
      if (chief)
        each(
          r,
          all("main .MuiButton-root, main .MuiIconButton-root"),
          (e) => box(e).height > chief + 1 && `${box(e).height} high, the main action ${chief}`,
        );
    },
    size_steps: (r) => {
      const sizes = [...new Set(all(r.of as string).map((e) => parseFloat(getComputedStyle(e).fontSize)))].sort(
        (a, b) => a - b,
      );
      seen.push([r.id, sizes.length]);
      sizes.forEach((v, i) => {
        if (i && v / sizes[i - 1]! < (r.min as number)) found.push([r.id, `${sizes[i - 1]} and ${v}px`]);
      });
    },
    one_line_color: (r) => {
      const colors = new Set(
        all(r.of as string)
          .filter((e) => parseFloat(getComputedStyle(e).borderBottomWidth) > 0)
          .map((e) => getComputedStyle(e).borderBottomColor),
      );
      seen.push([r.id, colors.size]);
      if (colors.size > 1) found.push([r.id, [...colors].join(", ")]);
    },
    tones: (r) =>
      each(r, all(r.of as string), (e) => {
        const c = contrast(behind(e), behind(e.parentNode));
        return c < (r.min as number) && `${c.toFixed(3)} to what it lies on`;
      }),
    in_line: (r) => {
      const [a, b] = (r.of as string[]).map((q) => all(q)[0]);
      if (!a || !b) return;
      seen.push([r.id, 1]);
      const line = (e: Element) => {
        const g = document.createRange();
        g.selectNodeContents(e);
        const c = g.getClientRects()[0]!;
        return c.top + c.height / 2;
      };
      const d = Math.abs(line(a) - line(b));
      if (d > (r.max as number)) found.push([r.id, `${d.toFixed(0)}px apart`]);
    },
    in_columns: (r) =>
      each(r, all(r.of as string), (e) => {
        const at: number[][] = [];
        for (const row of all("tr", e))
          [...row.children].forEach((c, i, l) => {
            const t = texts(c)[0];
            if (
              !t ||
              c.querySelector("svg, .weight, .hidden") ||
              c.className.includes("adds") ||
              /end|right|center/.test(getComputedStyle(c).textAlign) ||
              l.length !== e.querySelector("tr")!.children.length
            )
              return;
            const g = document.createRange();
            g.selectNodeContents(t);
            (at[i] ??= []).push(g.getClientRects()[0]!.left);
          });
        const off = at.findIndex((l) => l && Math.max(...l) - Math.min(...l) > 1.5);
        return off >= 0 && `column ${off + 1} starts at ${[...new Set(at[off]!.map(Math.round))].join(" and ")}`;
      }),
    in_cell: (r) =>
      each(
        r,
        all(r.of as string).filter((e) => getComputedStyle(e).overflowX === "visible"),
        (e) => {
          const over =
            Math.max(
              ...texts(e).flatMap((t) => {
                const g = document.createRange();
                g.selectNodeContents(t);
                return [...g.getClientRects()].map((b) => b.right);
              }),
            ) - box(e).right;
          return over > 1 && `goes ${over.toFixed(0)}px over its cell`;
        },
      ),
    whole: (r) =>
      each(r, all(r.of as string), (e) => {
        const cut = texts(e).find((t) => {
          if (!new RegExp(r.like as string).test(t.data.trim())) return false;
          const g = document.createRange();
          g.selectNodeContents(t);
          return new Set([...g.getClientRects()].map((b) => Math.round(b.top))).size > 1;
        });
        return cut && `${cut.data} is broken`;
      }),
    uncovered: (r) => {
      seen.push([r.id, all_texts.length]);
      for (const t of all_texts) {
        const g = document.createRange();
        g.selectNodeContents(t);
        const b = g.getClientRects()[0]!;
        const clip = [...above(t.parentElement)]
          .slice(0, 5)
          .filter((e) => getComputedStyle(e).overflowX === "hidden")
          .map((e) => box(e).right);
        const [x, y] = [(b.left + Math.min(b.right, ...clip)) / 2, b.top + b.height / 2];
        const pane = t.parentElement!.closest(".body, .scroll, .panel");
        const room = pane && box(pane);
        if (!room || x < room.left || x > room.right || y < room.top + 8 || y > room.bottom - 8) continue;
        const hit = document.elementFromPoint(x, y);
        const host = [...above(t.parentElement)];
        if (
          hit &&
          !host.includes(hit) &&
          !hit.contains(t.parentElement) &&
          !hit.closest("footer") &&
          !(t.parentElement!.closest("label") && hit.closest(".MuiTextField-root")?.contains(t))
        )
          found.push([r.id, `${t.data.trim().slice(0, 30)} under ${name(hit)}`]);
      }
    },
  };
  for (const r of rules) {
    if (r.at && !r.at.includes(size)) continue;
    if (r.when && !document.querySelector(r.when as string)) continue;
    if (r.unless && r.check === "number" && document.querySelector(r.unless as string)) continue;
    CHECKS[r.check]?.(r);
  }
  return { faults: found, measured: seen };
}

// ---------- the browser ----------

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const thrown: string[] = [];
const closing: (() => void)[] = [];
/** A window of Chrome, in a process of its own, and what can be done in it. */
async function tab() {
  const profile = mkdtempSync(join(tmpdir(), "m3-"));
  const port = 9400 + closing.length + Math.floor(Math.random() * 40) * 10;
  const flags = [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--hide-scrollbars",
    "--allow-file-access-from-files",
    "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4",
  ]; // with a mouse
  const chrome = spawn(
    process.env.CHROME ?? "google-chrome",
    [...flags, `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "about:blank"],
    { stdio: "ignore" },
  );
  closing.push(() => {
    chrome.kill();
    setTimeout(() => rmSync(profile, { recursive: true, force: true, maxRetries: 5 }), 300);
  });
  let target: { webSocketDebuggerUrl: string } | undefined;
  for (let i = 0; i < 100 && !target; i++) {
    await sleep(100);
    target = await fetch(`http://127.0.0.1:${port}/json`)
      .then((r) => r.json())
      .then((l) => l.find((x: { type: string }) => x.type === "page"))
      .catch(() => undefined);
  }
  const ws = new WebSocket(target!.webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let last = 0;
  const waits = new Map<number, (x: any) => void>();
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data as string);
    if (d.id) waits.get(d.id)?.(d);
    else if (d.method === "Runtime.exceptionThrown")
      thrown.push(d.params.exceptionDetails.exception?.description ?? d.params.exceptionDetails.text);
  };
  const send = (method: string, params: object = {}) =>
    new Promise<any>((ok) => {
      waits.set(++last, (d) => ok(d.result ?? d));
      ws.send(JSON.stringify({ id: last, method, params }));
    });
  /** What a function gives inside the page, or what a line of code does. */
  const run = async <A extends unknown[], T>(what: ((...given: A) => T) | string, ...given: A): Promise<any> => {
    const code = typeof what === "string" ? what : `(${what})(${given.map((x) => JSON.stringify(x)).join()})`;
    const r = await send("Runtime.evaluate", { expression: code, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`${r.exceptionDetails.exception?.description}`.slice(0, 600));
    return r.result?.value;
  };
  const key = async (k: string) => {
    const code = k.length === 1 ? `Key${k.toUpperCase()}` : k;
    const more =
      k.length === 1 ? { text: k } : { windowsVirtualKeyCode: { Tab: 9, ArrowDown: 40 }[k as "Tab" | "ArrowDown"] };
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: k, code, ...more });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: k, code, ...more });
    await sleep(60);
  };
  /** Folds the sidebar, or unfolds it. A narrow window has no room to unfold it, and so no way to. */
  const turn = async (where: string) => {
    const look = () => {
      const button = document.querySelector(".bar [aria-expanded]");
      const width = document.querySelector<HTMLElement>(".places")!.offsetWidth;
      return button && [button.ariaExpanded, button.querySelector("path")!.getAttribute("d"), width];
    };
    const before = await run(look);
    if (!before) return;
    await run("document.querySelector('.bar [aria-expanded]').click(), 1");
    await sleep(100);
    const after = await run(look);
    count("rail-turns");
    count("rail-icon-changes");
    if (before[0] === after[0] || before[2] === after[2]) fault("rail-turns", where, "the button changes nothing");
    if (before[1] === after[1]) fault("rail-icon-changes", where, "the same drawing whether folded or not");
  };
  const open = async (scene: string, size: keyof typeof SIZES, dark: boolean) => {
    await send("Emulation.setDeviceMetricsOverride", {
      width: SIZES[size][0],
      height: SIZES[size][1],
      deviceScaleFactor: 1,
      mobile: false,
    });
    await send("Emulation.setEmulatedMedia", {
      features: [
        { name: "prefers-color-scheme", value: dark ? "dark" : "light" },
        { name: "prefers-reduced-motion", value: "reduce" },
      ],
    });
    await send("Page.navigate", { url: "about:blank" });
    await send("Page.navigate", { url: `file://${page}${SCENES[scene]}` });
    for (let i = 0; i < 100; i++) {
      await sleep(50);
      if (await run("Boolean(document.querySelector('main'))").catch(() => false)) break;
    }
    await run("document.fonts.ready.then(() => 1)");
    if (scene.endsWith("_turned")) await turn(`${scene}, ${size}`);
    await sleep(scene === "slow" ? 700 : 400);
  };
  for (const x of ["Runtime", "Page", "Accessibility", "DOM"]) await send(`${x}.enable`);
  return { send, run, key, open };
}
type Tab = Awaited<ReturnType<typeof tab>>;
/** Do each thing of a list in one of several tabs. */
const spread = async <T>(list: T[], act: (t: Tab, x: T) => Promise<void>, tabs = 6) => {
  const left = [...list];
  await Promise.all(
    Array.from({ length: tabs }, async () => {
      const t = await tab();
      for (let x; (x = left.shift()) !== undefined;) {
        await act(t, x);
        if (process.stderr.isTTY || process.env.LOUD) console.error(`${left.length} left`);
      }
    }),
  );
};
const fault = (rule: string, where: string, what: string) => faults.push({ rule, where, what });

// ---------- every scene, at every size, by day and by night ----------

const drawings = new Map<string, { open: Set<string>; not: Set<string> }>();
const inPage = book.rule.filter((r) => !STATIC[r.check]);
const views = Object.keys(SCENES).flatMap((scene) =>
  (Object.keys(SIZES) as (keyof typeof SIZES)[]).flatMap((size) =>
    [false, true].map((dark) => ({ scene, size, dark })),
  ),
);
await spread(views, async ({ send, run, open }, { scene, size, dark }) => {
  await open(scene, size, dark);
  const where = `${scene}, ${size}, ${dark ? "night" : "day"}`;
  const rules = inPage.filter((r) => !r.scene || r.scene === scene);
  // unfolded in an expanded window, the sidebar leaves the room of a medium one
  const room = size === "expanded" && scene.endsWith("_turned") ? "medium" : size;
  const got = await run(measure, rules, room);
  for (const [id, n] of got.measured) count(id, n);
  for (const [id, what] of got.faults) fault(id, where, what);
  const places = await run(() =>
    [...document.querySelectorAll(".places .MuiListItemButton-root")].map((x) => [
      x.textContent,
      x.classList.contains("Mui-selected"),
      x.querySelector("path")!.getAttribute("d"),
    ]),
  );
  for (const [name, chosen, d] of places) {
    const held = drawings.get(name) ?? { open: new Set(), not: new Set() };
    held[chosen ? "open" : "not"].add(d);
    drawings.set(name, held);
  }
  if (dark) return;
  const tree = ((await send("Accessibility.getFullAXTree")).nodes ?? []) as {
    ignored: boolean;
    role?: { value: string };
    name?: { value: string };
  }[];
  const nodes = tree.filter((n) => !n.ignored);
  for (const n of nodes.filter((x) =>
    /^(button|link|textbox|searchbox|option|radio|checkbox|tab|slider|progressbar|toolbar|listbox)$/.test(
      x.role?.value ?? "",
    ),
  )) {
    count("names");
    count("no-role-in-name");
    if (!n.name?.value.trim()) fault("names", where, `a ${n.role!.value} without a name in ${scene}`);
    if (/\b(button|menu|link|textbox|toolbar|checkbox)\b/i.test(n.name?.value ?? ""))
      fault("no-role-in-name", where, n.name!.value);
  }
  // letters twice as large, in a narrow, a middle and a wide window
  if (size === "medium" || size === "extra-large") return;
  await run("document.documentElement.style.fontSize = '200%'");
  await sleep(150);
  const large = await run(() => {
    const shown = (e: Element) => e.checkVisibility() && e.getBoundingClientRect().width > 0;
    const wide = [...document.querySelectorAll(".panel")]
      .filter((p) => p.scrollWidth > p.clientWidth + 1)
      .map((p) => `a pane is wider than its room, by ${p.scrollWidth - p.clientWidth}: ${p.ariaLabel}`);
    const cut = [
      ...document.querySelectorAll<HTMLElement>(
        ".MuiButton-root, h1, h2, h3, .places .MuiListItemText-root, p, dt, dd",
      ),
    ]
      .filter((e) => shown(e) && e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0)
      .filter((e) => ["hidden", "clip"].includes(getComputedStyle(e).overflowX))
      .map((e) => `cut: ${e.innerText.slice(0, 40)}`);
    const over = document.documentElement.scrollWidth > innerWidth + 1 ? ["the page is wider than the window"] : [];
    return [...over, ...wide, ...cut];
  });
  count("twice-as-large");
  for (const what of large) fault("twice-as-large", where, what);
});
for (const [name, d] of drawings) {
  count("filled-place");
  if ([...d.open].some((x) => d.not.has(x))) fault("filled-place", name, "the same drawing whether open or not");
}

// ---------- what a hand and a keyboard find ----------

await spread(
  ["pair", "unlisted", "answers", "entity", "found_one", "file", "run"],
  async ({ send, run, key, open }, scene) => {
    const picture = async (clip: { x: number; y: number; width: number; height: number }) =>
      (await send("Page.captureScreenshot", { format: "png", clip: { ...clip, scale: 1 } })).data as string;
    await open(scene, "large", false);
    // each kind of thing that can be pressed changes under the cursor
    const kinds = await run(() => {
      const found: Record<string, object> = {};
      const pressed = ".MuiButton-root, .MuiIconButton-root, .MuiListItemButton-root, tr.opens, [role=radio]";
      for (const e of document.querySelectorAll<HTMLButtonElement>(pressed)) {
        const { x, y, width, height, top, bottom } = e.getBoundingClientRect();
        const like = /MuiButton-(contained|outlined|text)|MuiIconButton-root|MuiListItemButton-root|opens/;
        const kind = like.exec(e.className)?.[0] ?? e.role!;
        const chosen = e.classList.contains("Mui-selected") || e.ariaChecked === "true";
        const there = width > 0 && top > 0 && bottom < innerHeight;
        if (there && !e.disabled && !chosen) found[kind] ??= { x, y, width, height };
      }
      return found;
    });
    for (const [kind, clip] of Object.entries(kinds) as [
      string,
      { x: number; y: number; width: number; height: number },
    ][]) {
      await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 2, y: 2 });
      await sleep(250);
      const before = await picture(clip);
      await send("Input.dispatchMouseEvent", {
        type: "mouseMoved",
        x: clip.x + clip.width / 2,
        y: clip.y + clip.height / 2,
      });
      await sleep(350);
      count("hover");
      if (before === (await picture(clip))) fault("hover", scene, `${kind} looks the same under the cursor`);
      if (!kind.startsWith("MuiIconButton")) continue;
      await sleep(300);
      count("tooltip");
      if (!(await run("document.querySelector('[role=tooltip]')?.textContent")))
        fault("tooltip", scene, "an icon button without a word under the cursor");
    }
    await send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 2, y: 2 });
    // Tab goes from the places to the first pane, then to the second, and shows where it is
    await open(scene, "large", false);
    await run("document.activeElement?.blur(), document.querySelector('.places .Mui-selected')?.focus(), 1");
    let pane = 0;
    for (let i = 0; i < 14; i++) {
      await key("Tab");
      const at = await run(() => {
        const e = document.activeElement;
        if (!e || e === document.body) return null;
        const lit = e.closest<HTMLElement>(".MuiTextField-root, .filter, button, pre, a") ?? (e as HTMLElement);
        lit.scrollIntoView({ block: "center" });
        const { x, y, width, height } = lit.getBoundingClientRect();
        return {
          name: `${lit.tagName.toLowerCase()} ${lit.innerText.slice(0, 30)}`,
          pane: lit.closest(".places") ? 0 : lit.closest(".open-panel") ? 2 : 1,
          ...{ x: x - 6, y: y - 6, width: width + 12, height: height + 12 },
        };
      });
      if (!at) break;
      count("focus-order");
      if (at.pane < pane) fault("focus-order", scene, `${at.name} comes after what stands to the right of it`);
      pane = at.pane;
      await sleep(200);
      const lit = await picture(at);
      await run("document.activeElement.blur(), 1"); // the next Tab goes on from here all the same
      await sleep(250);
      const dark = await picture(at);
      count("focus-ring");
      if (lit === dark) fault("focus-ring", scene, `${at.name} looks the same with the focus`);
    }
  },
);
{
  const { run, key, open } = await tab();
  await open("pair", "large", false);
  await run(() => {
    const seen = window as unknown as { waited: number };
    seen.waited = 0;
    const look = () => void (seen.waited += document.querySelectorAll("[role=progressbar]").length);
    new MutationObserver(look).observe(document.body, { childList: true, subtree: true });
  });
  const at = () => run("location.hash");
  const first = await at();
  await key("s");
  await sleep(300);
  count("shortcut-focus", 2);
  if (first === (await at())) fault("shortcut-focus", "pair", "S does nothing while the pair has the focus");
  for (let i = 0; i < 3; i++) {
    await key("s");
    await sleep(150);
  }
  count("no-indicator-at-once");
  if (await run("window.waited")) fault("no-indicator-at-once", "pair", "an indicator came for what was there at once");
  await run("document.querySelector('.places .Mui-selected').focus(), 1");
  const second = await at();
  await key("s");
  await sleep(300);
  if (second !== (await at())) fault("shortcut-focus", "pair", "S works while the navigation has the focus");
  await run("document.querySelector('.decide').focus(), 1");
  const from = await at();
  await key("ArrowDown");
  await sleep(300);
  count("arrow-keys");
  if (from === (await at())) fault("arrow-keys", "pair", "the arrow down leads to no other pair");
}

// ---------- what came of it ----------

for (const what of new Set(thrown)) fault("no rule: the page itself", "", what.slice(0, 200));
for (const close of closing) close();
await sleep(600);
const broken = new Map<string, Fault[]>();
for (const f of faults) broken.set(f.rule, [...(broken.get(f.rule) ?? []), f]);
for (const [id, list] of broken) {
  const rule = book.rule.find((r) => r.id === id);
  console.log(`\n✗ ${id}  ${list.length} times`);
  if (rule) console.log(`  ${rule.says ?? `The console: ${rule.console}`}  (${rule.from})`);
  for (const what of [...new Map(list.map((f) => [f.what, f])).values()].slice(0, Number(option("--show") ?? 5)))
    console.log(`    ${what.where}: ${what.what}`);
}
const idle = [...measured].filter(([, n]) => !n).map(([id]) => id);
const [n, held_to] = [[...measured.values()].reduce((a, b) => a + b, 0), book.rule.filter((r) => !broken.has(r.id))];
console.log(`\n${read.rule.length} rules of Material 3 and ${read.console.length} of the console,`);
console.log(`${n.toLocaleString("en")} measurements in ${views.length} views:`);
console.log(`${held_to.length} hold, ${broken.size} are broken.`);
if (idle.length) console.log(`Never met, so never measured: ${idle.join(", ")}`);
console.log(`${book.judged.length} more are for people to judge (m3.toml).`);
process.exit(broken.size || idle.length ? 1 : 0);
