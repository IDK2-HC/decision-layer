export type Inline = { t: "text" | "code"; v: string } | { t: "strong"; v: Inline[] };
export type Block = { t: "p"; lines: Inline[][] } | { t: "ul" | "ol"; items: Inline[][] };

const ESCAPE = /\\([\\`*_{}\[\]()#+\-.!~|<>$])/g;
export const unescapeMd = (text: string) => text.replace(ESCAPE, "$1");

export function parseInline(source: string): Inline[] {
  const out: Inline[] = [];
  let text = "";
  function flush() {
    if (text) out.push({ t: "text", v: unescapeMd(text) });
    text = "";
  }
  let i = 0;
  while (i < source.length) {
    const ch = source[i];
    if (ch === "\\" && i + 1 < source.length) {
      text += source.slice(i, i + 2);
      i += 2;
      continue;
    }
    if (ch === "`") {
      let count = 1;
      while (source[i + count] === "`") count++;
      const fence = "`".repeat(count);
      const end = source.indexOf(fence, i + count);
      if (end > i + count) {
        flush();
        out.push({ t: "code", v: source.slice(i + count, end).trim() });
        i = end + count;
        continue;
      }
      text += fence;
      i += count;
      continue;
    }
    if (source.startsWith("**", i)) {
      const end = source.indexOf("**", i + 2);
      if (end > i + 2) {
        flush();
        out.push({ t: "strong", v: parseInline(source.slice(i + 2, end)) });
        i = end + 2;
        continue;
      }
    }
    text += ch;
    i++;
  }
  flush();
  return out;
}

const BULLET = /^\s*[-*•]\s+(.*)$/;
const ORDERED = /^\s*\d{1,3}[.)]\s+(.*)$/;

export function parseQuestion(raw: string): Block[] {
  const blocks: Block[] = [];
  let paragraph: Inline[][] = [];
  function endParagraph() {
    if (paragraph.length) blocks.push({ t: "p", lines: paragraph });
    paragraph = [];
  }
  for (const line of raw.replace(/\r\n?/g, "\n").trim().split("\n")) {
    const bullet = BULLET.exec(line);
    const list = bullet ?? ORDERED.exec(line);
    if (list) {
      const afterParagraph = paragraph.length > 0;
      endParagraph();
      const kind = bullet ? "ul" : "ol";
      const previous = blocks.at(-1);
      const item = parseInline(list[1]);
      if (!afterParagraph && previous?.t === kind) previous.items.push(item);
      else blocks.push({ t: kind, items: [item] });
    } else if (line.trim()) {
      paragraph.push(parseInline(line.trim()));
    } else {
      endParagraph();
    }
  }
  endParagraph();
  return blocks;
}
