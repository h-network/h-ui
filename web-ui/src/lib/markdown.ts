export type InlineToken =
  | { type: "text"; value: string }
  | { type: "code"; value: string }
  | { type: "strong"; value: string }
  | { type: "em"; value: string }
  | { type: "strike"; value: string }
  | { type: "link"; href: string; label: string };

export type BlockNode =
  | { type: "heading"; level: 1 | 2 | 3; text: string }
  | { type: "paragraph"; lines: string[] }
  | { type: "blockquote"; lines: string[] }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "table"; headers: string[]; rows: string[][]; raw: string }
  | { type: "code"; lang: string; code: string };

export type CodeTokenKind = "plain" | "kw" | "str" | "num" | "cm" | "fn" | "key";

export interface CodeToken {
  kind: CodeTokenKind;
  text: string;
}

export interface MermaidNode {
  id: string;
  label: string;
  shape: "rect" | "round" | "circle";
}

export interface MermaidEdge {
  from: string;
  to: string;
}

export interface MermaidGraph {
  direction: "LR" | "TD";
  nodes: MermaidNode[];
  edges: MermaidEdge[];
}

export type DiffLineKind = "hunk" | "add" | "del" | "context" | "meta";

export interface DiffLine {
  kind: DiffLineKind;
  oldLine: number | null;
  newLine: number | null;
  sign: "+" | "-" | " " | "";
  text: string;
}

export interface DiffFileSection {
  path: string;
  added: number;
  removed: number;
  lines: DiffLine[];
  raw: string;
}

export interface ParsedDiff {
  files: DiffFileSection[];
  totalAdded: number;
  totalRemoved: number;
}

function cleanDiffPath(rawPath: string): string {
  const trimmed = rawPath.trim().split("\t")[0].trim();
  if (trimmed === "/dev/null") return "";
  return trimmed.replace(/^(?:a|b)\//, "");
}

export function parseUnifiedDiff(raw: string): ParsedDiff | null {
  const text = typeof raw === "string" ? raw.replace(/\r\n/g, "\n") : "";
  if (!text.trim()) return null;

  const rawLines = text.split("\n");
  const files: DiffFileSection[] = [];
  let current: DiffFileSection | null = null;
  let rawBuf: string[] = [];
  let oldLn: number | null = null;
  let newLn: number | null = null;
  let sawDiffMarker = false;

  const flushCurrent = () => {
    if (current) {
      current.raw = rawBuf.join("\n");
      files.push(current);
    }
    current = null;
    rawBuf = [];
    oldLn = null;
    newLn = null;
  };

  const ensureFile = (path = "patch"): DiffFileSection => {
    if (!current) {
      current = { path, added: 0, removed: 0, lines: [], raw: "" };
    }
    return current;
  };

  for (const line of rawLines) {
    const gitMatch = /^diff --git\s+a\/(.+?)\s+b\/(.+)$/.exec(line);
    if (gitMatch) {
      sawDiffMarker = true;
      flushCurrent();
      ensureFile(gitMatch[2].trim());
      rawBuf.push(line);
      continue;
    }

    if (line.startsWith("--- ")) {
      sawDiffMarker = true;
      const oldPath = cleanDiffPath(line.slice(4));
      // Start a new file section if we already saw hunks/edits in current
      if (current !== null && (current as DiffFileSection).lines.length > 0) {
        flushCurrent();
      }
      ensureFile(oldPath || "patch");
      rawBuf.push(line);
      continue;
    }

    if (line.startsWith("+++ ")) {
      sawDiffMarker = true;
      const newPath = cleanDiffPath(line.slice(4));
      const sec = ensureFile(newPath || "patch");
      if (newPath) {
        sec.path = newPath;
      }
      rawBuf.push(line);
      continue;
    }

    const hunk = /^@@\s+-(\d+)(?:,\d+)?\s+\+(\d+)(?:,\d+)?\s+@@(.*)$/.exec(line);
    if (hunk) {
      sawDiffMarker = true;
      const sec = ensureFile();
      oldLn = Number.parseInt(hunk[1], 10);
      newLn = Number.parseInt(hunk[2], 10);
      rawBuf.push(line);
      sec.lines.push({
        kind: "hunk",
        oldLine: null,
        newLine: null,
        sign: "",
        text: line,
      });
      continue;
    }

    if (
      line.startsWith("index ") ||
      line.startsWith("new file mode") ||
      line.startsWith("deleted file mode") ||
      line.startsWith("\\ No newline")
    ) {
      const sec = ensureFile();
      rawBuf.push(line);
      sec.lines.push({
        kind: "meta",
        oldLine: null,
        newLine: null,
        sign: "",
        text: line,
      });
      continue;
    }

    if (line.startsWith("+") && !line.startsWith("+++")) {
      sawDiffMarker = true;
      const sec = ensureFile();
      rawBuf.push(line);
      sec.added += 1;
      sec.lines.push({
        kind: "add",
        oldLine: null,
        newLine: newLn,
        sign: "+",
        text: line.slice(1),
      });
      if (newLn !== null) newLn += 1;
      continue;
    }

    if (line.startsWith("-") && !line.startsWith("---")) {
      sawDiffMarker = true;
      const sec = ensureFile();
      rawBuf.push(line);
      sec.removed += 1;
      sec.lines.push({
        kind: "del",
        oldLine: oldLn,
        newLine: null,
        sign: "-",
        text: line.slice(1),
      });
      if (oldLn !== null) oldLn += 1;
      continue;
    }

    const sec = ensureFile();
    rawBuf.push(line);
    const body = line.startsWith(" ") ? line.slice(1) : line;
    sec.lines.push({
      kind: "context",
      oldLine: oldLn,
      newLine: newLn,
      sign: " ",
      text: body,
    });
    if (oldLn !== null) oldLn += 1;
    if (newLn !== null) newLn += 1;
  }

  flushCurrent();
  if (!sawDiffMarker || files.length === 0) return null;

  let totalAdded = 0;
  let totalRemoved = 0;
  for (const f of files) {
    totalAdded += f.added;
    totalRemoved += f.removed;
  }
  return { files, totalAdded, totalRemoved };
}

export function tokenizeInline(text: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  const re =
    /(`[^`\n]+`|\*\*[^*\n]+\*\*|~~[^~\n]+~~|\*[^*\n]+\*|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) {
      tokens.push({ type: "text", value: text.slice(last, m.index) });
    }
    const tok = m[0];
    if (tok.startsWith("`") && tok.endsWith("`")) {
      tokens.push({ type: "code", value: tok.slice(1, -1) });
    } else if (tok.startsWith("**") && tok.endsWith("**")) {
      tokens.push({ type: "strong", value: tok.slice(2, -2) });
    } else if (tok.startsWith("~~") && tok.endsWith("~~")) {
      tokens.push({ type: "strike", value: tok.slice(2, -2) });
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      tokens.push({ type: "em", value: tok.slice(1, -1) });
    } else if (m[2] && m[3]) {
      tokens.push({ type: "link", label: m[2], href: m[3] });
    } else if (tok.startsWith("http://") || tok.startsWith("https://")) {
      tokens.push({ type: "link", label: tok, href: tok });
    } else {
      tokens.push({ type: "text", value: tok });
    }
    last = re.lastIndex;
  }
  if (last < text.length) {
    tokens.push({ type: "text", value: text.slice(last) });
  }
  return tokens;
}

function splitTableRow(line: string): string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
  if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
  return trimmed.split("|").map((c) => c.trim());
}

function isTableSeparator(line: string): boolean {
  const trimmed = line.trim();
  if (!trimmed.includes("-")) return false;
  const cells = splitTableRow(trimmed);
  return cells.length >= 2 && cells.every((c) => /^:?-{2,}:?$/.test(c));
}

export function parseMarkdown(raw: string): BlockNode[] {
  const text = typeof raw === "string" ? raw : "";
  if (!text) return [];

  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: BlockNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code block (including unclosed in-flight fences)
    const fence = /^```([A-Za-z0-9_.+-]{0,32})?\s*$/.exec(line);
    if (fence) {
      const lang = (fence[1] || "").toLowerCase();
      const buf: string[] = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        buf.push(lines[i]);
        i += 1;
      }
      if (i < lines.length && /^```\s*$/.test(lines[i])) {
        i += 1;
      }
      blocks.push({ type: "code", lang, code: buf.join("\n") });
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Headings (#, ##, ###)
    const heading = /^(#{1,3})\s+(.+)$/.exec(line);
    if (heading) {
      blocks.push({
        type: "heading",
        level: heading[1].length as 1 | 2 | 3,
        text: heading[2].trim(),
      });
      i += 1;
      continue;
    }

    // GFM pipe table
    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      isTableSeparator(lines[i + 1])
    ) {
      const rawLines: string[] = [lines[i], lines[i + 1]];
      const headers = splitTableRow(lines[i]);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        rawLines.push(lines[i]);
        const cells = splitTableRow(lines[i]);
        while (cells.length < headers.length) cells.push("");
        rows.push(cells.slice(0, headers.length));
        i += 1;
      }
      blocks.push({
        type: "table",
        headers,
        rows,
        raw: rawLines.join("\n"),
      });
      continue;
    }

    // Blockquote
    if (line.startsWith("> ") || line === ">") {
      const qLines: string[] = [];
      while (i < lines.length && (lines[i].startsWith("> ") || lines[i] === ">")) {
        qLines.push(lines[i].replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push({ type: "blockquote", lines: qLines });
      continue;
    }

    // Unordered list
    if (/^[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^[-*]\s+/, ""));
        i += 1;
      }
      blocks.push({ type: "list", ordered: false, items });
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\d+\.\s+/, ""));
        i += 1;
      }
      blocks.push({ type: "list", ordered: true, items });
      continue;
    }

    // Paragraph
    const pLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^```/.test(lines[i]) &&
      !/^#{1,3}\s+/.test(lines[i]) &&
      !(lines[i].includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) &&
      !lines[i].startsWith("> ") &&
      lines[i] !== ">" &&
      !/^[-*]\s+/.test(lines[i]) &&
      !/^\d+\.\s+/.test(lines[i])
    ) {
      pLines.push(lines[i]);
      i += 1;
    }
    blocks.push({ type: "paragraph", lines: pLines });
  }

  return blocks;
}

const KEYWORDS = new Set([
  "def", "class", "return", "import", "from", "as", "if", "elif", "else", "for",
  "while", "try", "except", "finally", "with", "async", "await", "yield", "pass",
  "None", "True", "False", "and", "or", "not", "in", "is",
  "const", "let", "var", "function", "export", "default", "type", "interface",
  "extends", "new", "throw", "catch", "switch", "case", "break", "continue",
  "true", "false", "null", "undefined", "struct", "fn", "pub", "impl", "match",
  "SELECT", "FROM", "WHERE", "INSERT", "UPDATE", "DELETE", "JOIN", "ORDER", "BY",
]);

export function tokenizeCodeLine(line: string, lang: string): CodeToken[] {
  const out: CodeToken[] = [];
  if (!line) return out;

  const isJson = lang === "json";
  const re = isJson
    ? /("(?:\\.|[^"\\])*"\s*:|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?)/g
    : /(#.*$|\/\/.*$|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b(?=\s*\()|\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(line)) !== null) {
    if (m.index > last) {
      out.push({ kind: "plain", text: line.slice(last, m.index) });
    }
    const tok = m[0];
    if (isJson) {
      if (tok.startsWith('"') && tok.endsWith(":")) {
        const keyPart = tok.slice(0, -1);
        out.push({ kind: "key", text: keyPart });
        out.push({ kind: "plain", text: ":" });
      } else if (tok.startsWith('"')) {
        out.push({ kind: "str", text: tok });
      } else if (/^(?:true|false|null)$/.test(tok)) {
        out.push({ kind: "kw", text: tok });
      } else {
        out.push({ kind: "num", text: tok });
      }
    } else if (tok.startsWith("#") || tok.startsWith("//")) {
      out.push({ kind: "cm", text: tok });
    } else if (tok.startsWith('"') || tok.startsWith("'")) {
      out.push({ kind: "str", text: tok });
    } else if (/^\d/.test(tok)) {
      out.push({ kind: "num", text: tok });
    } else if (KEYWORDS.has(tok)) {
      out.push({ kind: "kw", text: tok });
    } else {
      const nextChar = line[m.index + tok.length];
      out.push({ kind: nextChar === "(" ? "fn" : "plain", text: tok });
    }
    last = re.lastIndex;
  }
  if (last < line.length) {
    out.push({ kind: "plain", text: line.slice(last) });
  }
  return out;
}

export function tryFormatJson(raw: string): string | null {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2);
  } catch {
    return null;
  }
}

function parseMermaidNodeExpr(expr: string): MermaidNode | null {
  const clean = expr.trim();
  const circle = /^([A-Za-z0-9_-]+)\s*\(\(\s*"?([^")]+)"?\s*\)\)$/.exec(clean);
  if (circle) return { id: circle[1], label: circle[2].trim(), shape: "circle" };

  const rect = /^([A-Za-z0-9_-]+)\s*\[\s*"?([^"\]]+)"?\s*\]$/.exec(clean);
  if (rect) return { id: rect[1], label: rect[2].trim(), shape: "rect" };

  const round = /^([A-Za-z0-9_-]+)\s*\(\s*"?([^")]+)"?\s*\)$/.exec(clean);
  if (round) return { id: round[1], label: round[2].trim(), shape: "round" };

  const bare = /^([A-Za-z0-9_-]+)$/.exec(clean);
  if (bare) return { id: bare[1], label: bare[1], shape: "rect" };

  return null;
}

export function parseMermaidFlowchart(raw: string): MermaidGraph | null {
  const lines = raw
    .replace(/\r\n/g, "\n")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("%%"));
  if (lines.length === 0) return null;

  const head = /^(?:flowchart|graph)\s+(LR|RL|TD|TB)\b/i.exec(lines[0]);
  if (!head) return null;
  const direction: "LR" | "TD" = head[1].toUpperCase() === "TD" || head[1].toUpperCase() === "TB" ? "TD" : "LR";

  const nodeMap = new Map<string, MermaidNode>();
  const edges: MermaidEdge[] = [];

  for (let i = 1; i < lines.length; i += 1) {
    const parts = lines[i].split(/\s*(?:-->|---|==>)\s*/);
    if (parts.length < 2) continue;
    for (let j = 0; j < parts.length - 1; j += 1) {
      const a = parseMermaidNodeExpr(parts[j]);
      const b = parseMermaidNodeExpr(parts[j + 1]);
      if (!a || !b) continue;
      if (!nodeMap.has(a.id) || (nodeMap.get(a.id)!.label === a.id && a.label !== a.id)) {
        nodeMap.set(a.id, a);
      }
      if (!nodeMap.has(b.id) || (nodeMap.get(b.id)!.label === b.id && b.label !== b.id)) {
        nodeMap.set(b.id, b);
      }
      edges.push({ from: a.id, to: b.id });
    }
  }

  if (nodeMap.size === 0 || nodeMap.size > 16) return null;
  return { direction, nodes: Array.from(nodeMap.values()), edges };
}
