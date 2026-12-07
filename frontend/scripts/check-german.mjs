// D80: every text on screen exists in German and in English.
//
// Run by `npm run lint`. Reads the source with the TypeScript parser and fails on
// 1. a t("…") or tx("…") text that de.ts doesn't translate,
// 2. a German text whose {holes} differ from the English,
// 3. a German text nothing uses any more,
// 4. text on screen that isn't wrapped in t() at all.
import fs from "node:fs";
import path from "node:path";
import ts from "typescript";

const SRC = new URL("../src", import.meta.url).pathname;
const { DE } = await import("../src/de.ts");

// Names and units that read the same in both languages.
const SAME = /\b(Forkcast|USDA|Open Food Facts|kcal|kg|cm|min|g|Deutsch|English)\b/g;
const SPOKEN = new Set(["aria-label", "placeholder", "title", "alt", "label", "kicker"]);
const hasWords = (s) => /\p{L}{2,}/u.test(s.replace(SAME, ""));
const holes = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();

const problems = [];
const used = new Set();

for (const file of fs.readdirSync(SRC, { recursive: true })) {
  if (!/\.tsx?$/.test(file) || file === "de.ts") continue;
  const code = fs.readFileSync(path.join(SRC, file), "utf8");
  const tree = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const at = (node) => `${file}:${tree.getLineAndCharacterOfPosition(node.getStart()).line + 1}`;
  const unwrapped = (node, text) => problems.push(`${at(node)} not translated, wrap it in t(): ${text.trim().slice(0, 80)}`);

  /** The plain strings an expression can show: cond ? "a" : "b", x && "c", x ?? "d". */
  const shown = (node) => {
    if (ts.isParenthesizedExpression(node)) shown(node.expression);
    else if (ts.isConditionalExpression(node)) [node.whenTrue, node.whenFalse].forEach(shown);
    else if (ts.isBinaryExpression(node)) [node.left, node.right].filter((n) => !ts.isBinaryExpression(n) || true).forEach((n, i) => {
      const op = node.operatorToken.kind;
      const values = [ts.SyntaxKind.AmpersandAmpersandToken, ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.PlusToken];
      if (values.includes(op) && (i === 1 || op !== ts.SyntaxKind.AmpersandAmpersandToken)) shown(n);
    });
    else if (ts.isStringLiteralLike(node) && hasWords(node.text)) unwrapped(node, node.text);
    else if (ts.isTemplateExpression(node)) {
      const text = [node.head, ...node.templateSpans.map((s) => s.literal)].map((p) => p.text).join(" ");
      if (hasWords(text)) unwrapped(node, text);
      node.templateSpans.forEach((s) => shown(s.expression));
    }
  };

  const visit = (node) => {
    if (ts.isCallExpression(node) && ["t", "tx"].includes(node.expression.getText())) {
      const key = node.arguments[0];
      if (!ts.isStringLiteralLike(key)) problems.push(`${at(node)} t() needs the text itself, not ${key.getText()}`);
      else {
        used.add(key.text);
        if (!(key.text in DE)) problems.push(`${at(node)} no German for ${JSON.stringify(key.text)}`);
        else if (holes(DE[key.text]) !== holes(key.text))
          problems.push(`${at(node)} {${holes(key.text)}} became {${holes(DE[key.text])}} in ${JSON.stringify(DE[key.text])}`);
      }
    }
    if (ts.isJsxText(node) && hasWords(node.text)) unwrapped(node, node.text);
    if (ts.isJsxExpression(node) && node.expression && !ts.isJsxAttribute(node.parent)) shown(node.expression);
    if (ts.isJsxAttribute(node) && SPOKEN.has(node.name.getText()) && node.initializer) {
      if (ts.isStringLiteral(node.initializer)) shown(node.initializer);
      else if (node.initializer.expression) shown(node.initializer.expression);
    }
    if (ts.isCallExpression(node) && /^set\w*Error$|^setNote$/.test(node.expression.getText())) node.arguments.forEach(shown);
    ts.forEachChild(node, visit);
  };
  visit(tree);
}
for (const key of Object.keys(DE)) if (!used.has(key)) problems.push(`de.ts: nothing uses ${JSON.stringify(key)}`);

if (process.argv.includes("--missing")) {
  console.log(JSON.stringify([...used].filter((k) => !(k in DE)), null, 1));
} else if (problems.length) {
  console.error(problems.join("\n") + `\n\n${problems.length} problems with the German version`);
  process.exit(1);
} else {
  console.log(`German: all ${used.size} texts translated`);
}
