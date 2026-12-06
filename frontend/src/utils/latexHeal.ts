const BRACE3 = "\\{(?:[^{}\\n]|\\{(?:[^{}\\n]|\\{[^{}\\n]*\\})*\\})*\\}";
const SUB_SUP = `(?:${BRACE3}|_[a-zA-Z0-9]+|_${BRACE3}|\\^[a-zA-Z0-9]+|\\^${BRACE3})`;

const BARE_LATEX_SEG_SPLIT =
  /(\$\$[\s\S]*?\$\$|\$[^$\n]+\$|`[^`]+`|\[[^\]]+\]\(board:[^)]+\)|\[\[REF:[a-zA-Z0-9_:-]+\]\])/g;
const BARE_LATEX_PAREN_RE = /\(([^()\n]*\\[a-zA-Z]{2,}[^()\n]*)\)/g;
const BARE_SQRT_BRACE_RE = /(?<![\\$A-Za-z])sqrt\{([^{}\n]+)\}/g;
const BARE_SQRT_TOKEN_RE = /(?<![\\$A-Za-z])sqrt([A-Za-z](?:_[A-Za-z0-9{}]+|\^[A-Za-z0-9{}]+)+)\b/g;
const BARE_LATEX_CMD_RE = new RegExp(
  `(?<![\\\\$a-zA-Z0-9])(\\\\(?:lambda|sigma|Sigma|Delta|Gamma|Omega|Theta|Phi|Psi|alpha|beta|gamma|delta|epsilon|varepsilon|theta|phi|psi|omega|mu|nu|rho|tau|pi|det|dim|rank|ker|tr|trace|diag|frac|dfrac|tfrac|sqrt|sum|prod|int|mathbf|mathrm|mathcal|mathbb|text|textbf|textit|vec|hat|bar|tilde|neq|ne|leq|le|geq|ge|approx|equiv|sim|cdot|times|pm|mp|infty|partial|nabla|forall|exists|in|notin|subset|subseteq|cup|cap|rightarrow|Rightarrow|implies|iff|to|leftarrow|Leftarrow|dots|cdots|ldots|softmax|log|exp|max|min)(?![a-zA-Z])${SUB_SUP}*)`,
  "g"
);

const CTRL_FIXUPS: Array<[string, string, RegExp]> = [
  ["\t", "\\t", /^(extbf|extit|extrm|exttt|ext|imes|heta|au|ilde|o|op|riangle|anh|an|frac|race)(?![a-zA-Z])/],
  ["\f", "\\f", /^(rac|orall|lat|box)(?![a-zA-Z])/],
  ["\b", "\\b", /^(egin|eta|ar|f|inom|igcup|igcap|igoplus|igotimes|ot|ullet|oxed|ackslash|reve)(?![a-zA-Z])/],
  ["\r", "\\r", /^(ightarrow|ight|ho|angle|ceil|floor)(?![a-zA-Z])/],
];

export function healLatexEscapes(raw: string): string {
  if (!raw) return "";
  let s = raw;
  for (const [ctrl, escPrefix, re] of CTRL_FIXUPS) {
    if (!s.includes(ctrl)) continue;
    const chunks = s.split(ctrl);
    let rebuilt = chunks[0];
    for (let i = 1; i < chunks.length; i += 1) {
      const part = chunks[i];
      rebuilt += re.test(part) ? `${escPrefix}${part}` : `${ctrl}${part}`;
    }
    s = rebuilt;
  }
  return s.replace(/\{\s+ext\{/g, "{\\text{");
}

export function repairPureTex(tex: string): string {
  let clean = healLatexEscapes(tex || "").trim();
  if (!clean) return "";
  if (clean.startsWith("$$") && clean.endsWith("$$") && clean.length > 4) {
    clean = clean.slice(2, -2).trim();
  } else if (
    clean.startsWith("$") &&
    clean.endsWith("$") &&
    clean.length > 2 &&
    !clean.slice(1, -1).includes("$")
  ) {
    clean = clean.slice(1, -1).trim();
  }

  let depth = 0;
  let esc = false;
  for (let i = 0; i < clean.length; i += 1) {
    const ch = clean[i];
    if (esc) {
      esc = false;
      continue;
    }
    if (ch === "\\") {
      esc = true;
    } else if (ch === "{") {
      depth += 1;
    } else if (ch === "}") {
      depth -= 1;
    }
  }
  if (depth > 0) {
    clean += "}".repeat(depth);
  } else {
    while (depth < 0 && clean.endsWith("}")) {
      clean = clean.slice(0, -1);
      depth += 1;
    }
  }
  return clean.trim();
}

export function autoWrapBareLatex(raw: string): string {
  const healed = healLatexEscapes(raw || "");
  if (!healed || (!healed.includes("\\") && !healed.includes("sqrt"))) return healed;
  const parts = healed.split(BARE_LATEX_SEG_SPLIT);
  const out: string[] = [];
  for (const seg of parts) {
    if (!seg) continue;
    if (
      (seg.startsWith("$$") && seg.endsWith("$$")) ||
      (seg.startsWith("$") && seg.endsWith("$")) ||
      (seg.startsWith("`") && seg.endsWith("`")) ||
      (seg.includes("(board:") && seg.endsWith(")")) ||
      (seg.startsWith("[[REF:") && seg.endsWith("]]"))
    ) {
      out.push(seg);
      continue;
    }
    const normSeg = seg
      .replace(BARE_SQRT_BRACE_RE, (_m, inner: string) => `\\sqrt{${inner}}`)
      .replace(BARE_SQRT_TOKEN_RE, (_m, inner: string) => `\\sqrt{${inner}}`);
    const parenWrapped = normSeg.replace(BARE_LATEX_PAREN_RE, (_m, inner: string) => `$(${inner})$`);
    const subParts = parenWrapped.split(/(\$[^$\n]+\$)/g);
    let wrappedSeg = subParts
      .filter(Boolean)
      .map((sub) =>
        sub.startsWith("$") && sub.endsWith("$")
          ? sub
          : sub.replace(BARE_LATEX_CMD_RE, (_m, cmd: string) => `$${cmd}$`)
      )
      .join("");
    for (let pass = 0; pass < 6; pass += 1) {
      const next = wrappedSeg.replace(
        /\$([^$\n]+)\$([\s0-9=<>+\-*/^_:|()[\]]*)\$([^$\n]+)\$/g,
        (_m, left: string, mid: string, right: string) => `$${left}${mid}${right}$`
      );
      if (next === wrappedSeg) break;
      wrappedSeg = next;
    }
    const segTokens = wrappedSeg.split(/(\$[^$\n]+\$)/g);
    for (let i = 0; i < segTokens.length - 1; i += 1) {
      const plainS = segTokens[i];
      const mathS = segTokens[i + 1];
      if (!mathS || !mathS.startsWith("$") || !mathS.endsWith("$") || plainS.startsWith("$")) {
        continue;
      }
      const leadM = plainS.match(
        /(?<![A-Za-zÀ-ỹ$])([A-Za-z](?:_[A-Za-z0-9{}]+|\^[A-Za-z0-9{}]+)+)\s*$/
      );
      if (leadM && leadM.index !== undefined) {
        segTokens[i] = plainS.slice(0, leadM.index);
        segTokens[i + 1] = `$${leadM[1]} ${mathS.slice(1, -1)}$`;
      }
    }
    wrappedSeg = segTokens.join("");
    wrappedSeg = wrappedSeg.replace(
      /\$([^$\n]*\\[^$\n]*)\$(\s*(?:=|<=|>=|<|>)\s*-?[0-9]+(?:\s*,\s*-?[0-9]+)*)(?![a-zA-ZÀ-ỹ0-9])/g,
      (_m, tex: string, tail: string) => `$${tex}${tail}$`
    );
    out.push(wrappedSeg);
  }
  return out.join("");
}
