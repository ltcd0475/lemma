export type MathToken =
  | { type: "num"; value: number }
  | { type: "ident"; value: string }
  | { type: "op"; value: string }
  | { type: "lparen" }
  | { type: "rparen" }
  | { type: "comma" };

const SAFE_CONSTANTS: Record<string, number> = {
  pi: Math.PI,
  e: Math.E,
};

const SAFE_FUNCS: Record<string, (...args: number[]) => number> = {
  sin: (x) => Math.sin(x),
  cos: (x) => Math.cos(x),
  tan: (x) => Math.tan(x),
  asin: (x) => Math.asin(x),
  acos: (x) => Math.acos(x),
  atan: (x) => Math.atan(x),
  sinh: (x) => Math.sinh(x),
  cosh: (x) => Math.cosh(x),
  tanh: (x) => Math.tanh(x),
  exp: (x) => Math.exp(x),
  ln: (x) => Math.log(x),
  log: (x, base) => (base !== undefined ? Math.log(x) / Math.log(base) : Math.log10(x)),
  log2: (x) => Math.log2(x),
  log10: (x) => Math.log10(x),
  sqrt: (x) => Math.sqrt(x),
  abs: (x) => Math.abs(x),
  floor: (x) => Math.floor(x),
  ceil: (x) => Math.ceil(x),
  round: (x) => Math.round(x),
  sign: (x) => Math.sign(x),
  sigmoid: (x) => 1 / (1 + Math.exp(-x)),
  relu: (x) => Math.max(0, x),
  softplus: (x) => (x > 20 ? x : Math.log(1 + Math.exp(x))),
  min: (...xs) => Math.min(...xs),
  max: (...xs) => Math.max(...xs),
  pow: (a, b) => Math.pow(a, b),
};

function tokenizeMathExpr(raw: string): MathToken[] {
  const src = raw
    .trim()
    .replace(/\*\*/g, "^")
    .replace(/×/g, "*")
    .replace(/÷/g, "/")
    .replace(/−/g, "-");
  const rawTokens: MathToken[] = [];
  let i = 0;

  while (i < src.length) {
    const ch = src[i];
    if (/\s/.test(ch)) {
      i += 1;
      continue;
    }
    if (/[0-9.]/.test(ch)) {
      let j = i;
      let dotSeen = ch === ".";
      j += 1;
      while (j < src.length) {
        const c = src[j];
        if (/[0-9]/.test(c)) {
          j += 1;
        } else if (c === "." && !dotSeen) {
          dotSeen = true;
          j += 1;
        } else if ((c === "e" || c === "E") && /[0-9+-]/.test(src[j + 1] || "")) {
          j += 2;
        } else {
          break;
        }
      }
      const num = Number(src.slice(i, j));
      if (!Number.isFinite(num)) return [];
      rawTokens.push({ type: "num", value: num });
      i = j;
      continue;
    }
    if (/[a-zA-Z_]/.test(ch)) {
      let j = i + 1;
      while (j < src.length && /[a-zA-Z0-9_]/.test(src[j])) j += 1;
      rawTokens.push({ type: "ident", value: src.slice(i, j).toLowerCase() });
      i = j;
      continue;
    }
    if ("+-*/^".includes(ch)) {
      rawTokens.push({ type: "op", value: ch });
      i += 1;
      continue;
    }
    if (ch === "(") {
      rawTokens.push({ type: "lparen" });
      i += 1;
      continue;
    }
    if (ch === ")") {
      rawTokens.push({ type: "rparen" });
      i += 1;
      continue;
    }
    if (ch === ",") {
      rawTokens.push({ type: "comma" });
      i += 1;
      continue;
    }
    return [];
  }

  const out: MathToken[] = [];
  for (let idx = 0; idx < rawTokens.length; idx += 1) {
    const prev = out[out.length - 1];
    const cur = rawTokens[idx];
    if (prev) {
      const prevEndsAtom =
        prev.type === "num" ||
        prev.type === "rparen" ||
        (prev.type === "ident" && !(prev.value in SAFE_FUNCS && cur.type === "lparen"));
      const curStartsAtom = cur.type === "ident" || cur.type === "lparen" || cur.type === "num";
      if (prevEndsAtom && curStartsAtom) {
        out.push({ type: "op", value: "*" });
      }
    }
    out.push(cur);
  }
  return out;
}

/** Deterministic recursive-descent evaluator without eval/Function. */
export function evaluateMathExpr(rawExpr: string, vars: Record<string, number>): number {
  const tokens = tokenizeMathExpr(rawExpr);
  if (tokens.length === 0) return Number.NaN;
  let pos = 0;

  const peek = (): MathToken | undefined => tokens[pos];
  const consume = (): MathToken | undefined => {
    const t = tokens[pos];
    pos += 1;
    return t;
  };

  const parseExpr = (): number => {
    let val = parseTerm();
    for (;;) {
      const t = peek();
      if (t?.type !== "op" || (t.value !== "+" && t.value !== "-")) break;
      consume();
      const rhs = parseTerm();
      val = t.value === "+" ? val + rhs : val - rhs;
    }
    return val;
  };

  const parseTerm = (): number => {
    let val = parseUnary();
    for (;;) {
      const t = peek();
      if (t?.type !== "op" || (t.value !== "*" && t.value !== "/")) break;
      consume();
      const rhs = parseUnary();
      val = t.value === "*" ? val * rhs : val / rhs;
    }
    return val;
  };

  const parseUnary = (): number => {
    const t = peek();
    if (t?.type === "op" && t.value === "-") {
      consume();
      return -parseUnary();
    }
    if (t?.type === "op" && t.value === "+") {
      consume();
      return parseUnary();
    }
    return parsePower();
  };

  const parsePower = (): number => {
    const base = parsePrimary();
    const t = peek();
    if (t?.type === "op" && t.value === "^") {
      consume();
      const exp = parseUnary();
      return Math.pow(base, exp);
    }
    return base;
  };

  const parsePrimary = (): number => {
    const tok = peek();
    if (!tok) return Number.NaN;
    if (tok.type === "num") {
      consume();
      return tok.value;
    }
    if (tok.type === "lparen") {
      consume();
      const inner = parseExpr();
      if (peek()?.type === "rparen") consume();
      return inner;
    }
    if (tok.type === "ident") {
      consume();
      const name = tok.value;
      if (peek()?.type === "lparen" && name in SAFE_FUNCS) {
        consume();
        const args: number[] = [];
        if (peek()?.type !== "rparen") {
          args.push(parseExpr());
          while (peek()?.type === "comma") {
            consume();
            args.push(parseExpr());
          }
        }
        if (peek()?.type === "rparen") consume();
        return SAFE_FUNCS[name](...args);
      }
      if (name in vars) return vars[name];
      if (name in SAFE_CONSTANTS) return SAFE_CONSTANTS[name];
      return Number.NaN;
    }
    return Number.NaN;
  };

  const res = parseExpr();
  return pos === tokens.length && Number.isFinite(res) ? res : Number.NaN;
}
