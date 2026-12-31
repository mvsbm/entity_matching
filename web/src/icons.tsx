/// <reference types="vite/client" />
// Google's Material Symbols, each as its own drawing, so that the page loads nothing from elsewhere.
import add from "@material-symbols/svg-400/outlined/add.svg?raw";
import back from "@material-symbols/svg-400/outlined/arrow_back.svg?raw";
import check from "@material-symbols/svg-400/outlined/check.svg?raw";
import done from "@material-symbols/svg-400/outlined/check_circle-fill.svg?raw";
import before from "@material-symbols/svg-400/outlined/chevron_left.svg?raw";
import next from "@material-symbols/svg-400/outlined/chevron_right.svg?raw";
import circle from "@material-symbols/svg-400/outlined/circle.svg?raw";
import close from "@material-symbols/svg-400/outlined/close.svg?raw";
import pairs from "@material-symbols/svg-400/outlined/difference.svg?raw";
import run from "@material-symbols/svg-400/outlined/database.svg?raw";
import save from "@material-symbols/svg-400/outlined/download.svg?raw";
import error from "@material-symbols/svg-400/outlined/error.svg?raw";
import filter from "@material-symbols/svg-400/outlined/filter_list.svg?raw";
import folder from "@material-symbols/svg-400/outlined/folder_open.svg?raw";
import entities from "@material-symbols/svg-400/outlined/group.svg?raw";
import down from "@material-symbols/svg-400/outlined/keyboard_arrow_down.svg?raw";
import up from "@material-symbols/svg-400/outlined/keyboard_arrow_up.svg?raw";
import menu from "@material-symbols/svg-400/outlined/menu.svg?raw";
import fold from "@material-symbols/svg-400/outlined/menu_open.svg?raw";
import link from "@material-symbols/svg-400/outlined/link.svg?raw";
import pending from "@material-symbols/svg-400/outlined/pending.svg?raw";
import search from "@material-symbols/svg-400/outlined/person_search.svg?raw";
import build from "@material-symbols/svg-400/outlined/play_arrow.svg?raw";
import again from "@material-symbols/svg-400/outlined/refresh.svg?raw";
import warn from "@material-symbols/svg-400/outlined/warning.svg?raw";

import entitiesFull from "@material-symbols/svg-400/outlined/group-fill.svg?raw";
import pairsFull from "@material-symbols/svg-400/outlined/difference-fill.svg?raw";
import runFull from "@material-symbols/svg-400/outlined/database-fill.svg?raw";
import searchFull from "@material-symbols/svg-400/outlined/person_search-fill.svg?raw";
import lens from "@material-symbols/svg-400/outlined/search.svg?raw";

const FULL: Partial<Record<string, string>> = {
  entities: entitiesFull,
  pairs: pairsFull,
  run: runFull,
  search: searchFull,
}; // the place that is open
const ICONS = {
  lens,
  menu,
  fold,
  add,
  back,
  check,
  done,
  before,
  next,
  circle,
  close,
  pairs,
  run,
  save,
  error,
  filter,
  folder,
  entities,
  down,
  up,
  link,
  pending,
  search,
  build,
  again,
  warn,
};
export type Name = keyof typeof ICONS;
export const Icon = ({ name, full }: { name: Name; full?: boolean }) => (
  <svg className="icon" viewBox="0 -960 960 960" aria-hidden="true">
    <path d={/<path d="([^"]+)"/.exec((full && FULL[name]) || ICONS[name])?.[1]} />
  </svg>
);
