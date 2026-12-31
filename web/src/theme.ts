// The look of Google Cloud's console, told to Material UI: white panels on a pale ground, 14-pixel text, dense tables
// with thin lines, and one filled button. Every color stands here, by day and by night, and nowhere else.
import { createTheme } from "@mui/material/styles";

declare module "@mui/material/styles" {
  interface Palette {
    console: Record<
      "head" | "chosen" | "track" | "mark" | "same" | "sameLine" | "other" | "otherLine" | "good",
      string
    >;
  }
  interface PaletteOptions {
    console: Palette["console"];
  }
}
const face =
  '"Google Sans Flex Variable", "Noto Sans JP", "BIZ UDPGothic", "Yu Gothic UI", "Hiragino Sans", Meiryo, ' +
  "system-ui, sans-serif";
const text = (size: number, line: number, weight: number) => ({
  fontSize: `${size / 16}rem`,
  lineHeight: `${line / 16}rem`,
  fontWeight: weight,
  letterSpacing: 0,
});

export const theme = createTheme({
  cssVariables: { colorSchemeSelector: "media" },
  colorSchemes: {
    light: {
      palette: {
        primary: { main: "#0b57d0" },
        warning: { main: "#b06000" },
        error: { main: "#b3261e" },
        text: { primary: "#1f1f1f", secondary: "#5b5f66" },
        divider: "#dde1e8",
        background: { default: "#f0f4fb", paper: "#ffffff" },
        console: {
          head: "#eef2f9",
          chosen: "#d9e5fb",
          track: "#eceff4",
          mark: "#feefc3",
          good: "#146c2e",
          same: "#8ab4f8",
          sameLine: "#1a73e8",
          other: "#fbbc7d",
          otherLine: "#c26401",
        },
      },
    },
    dark: {
      palette: {
        primary: { main: "#a8c7fa" },
        warning: { main: "#fcad70" },
        error: { main: "#f2b8b5" },
        text: { primary: "#e3e3e3", secondary: "#aeb3ba" },
        divider: "#3a3e45",
        background: { default: "#0f1115", paper: "#1b1d21" },
        console: {
          head: "#262a31",
          chosen: "#1f3a63",
          track: "#2b2f36",
          mark: "#5c4813",
          good: "#6dd58c",
          same: "#2f5fae",
          sameLine: "#8ab4f8",
          other: "#8a4b12",
          otherLine: "#fcad70",
        },
      },
    },
  },
  shape: { borderRadius: 8 },
  typography: {
    fontFamily: face,
    fontSize: 14,
    h1: text(22, 28, 400),
    h2: text(22, 28, 400),
    body1: text(14, 20, 400),
    body2: text(14, 20, 400),
    caption: text(12, 16, 400),
    subtitle2: text(14, 20, 500),
    button: { ...text(14, 20, 500), textTransform: "none" },
  },
  components: {
    MuiButton: {
      defaultProps: { disableElevation: true },
      styleOverrides: {
        root: { height: "2.25rem", flex: "none", whiteSpace: "nowrap" },
        sizeSmall: { height: "2rem", fontSize: "0.875rem" },
      },
    },
    MuiIconButton: {
      defaultProps: { size: "small" },
      styleOverrides: { root: { width: "2rem", height: "2rem", flex: "none", borderRadius: 8 } },
    },
    MuiTextField: { defaultProps: { size: "small", autoComplete: "off" } },
    MuiOutlinedInput: { styleOverrides: { root: { height: "2.25rem", fontSize: "0.875rem", lineHeight: "1.25rem" } } },
    MuiInputLabel: {
      styleOverrides: {
        root: {
          fontSize: "0.875rem",
          lineHeight: "1.25rem",
          "&:not(.MuiInputLabel-shrink)": { transform: "translate(14px, 8px)" },
        },
      },
    },
    MuiTable: { defaultProps: { size: "small" } },
    MuiTableCell: {
      styleOverrides: {
        root: ({ theme: t }) => ({ padding: "7px 12px", borderColor: t.vars!.palette.divider }),
        head: ({ theme: t }) => ({
          ...text(14, 20, 500),
          background: t.vars!.palette.console.head,
          whiteSpace: "nowrap",
        }),
      },
    },
    MuiTableRow: {
      styleOverrides: {
        root: ({ theme: t }) => ({
          "&.Mui-selected, &.Mui-selected:hover": { background: t.vars!.palette.console.chosen },
        }),
      },
    },
    MuiBadge: { styleOverrides: { dot: { width: 6, minWidth: 6, height: 6 } } },
    MuiTooltip: { defaultProps: { enterDelay: 300 } },
    MuiAlert: { defaultProps: { variant: "standard" }, styleOverrides: { root: { alignItems: "flex-start" } } },
  },
});
