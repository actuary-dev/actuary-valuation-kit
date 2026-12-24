import { Fragment, type ReactNode } from "react";

/** Bold, code and plain text of one line. Links stay text: an answer must not lead elsewhere. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((part, i) =>
    part.startsWith("**") && part.length > 4 ? <strong key={i} className="font-semibold">{part.slice(2, -2)}</strong>
    : part.startsWith("`") && part.length > 2 ? <code key={i} className="rounded bg-surface-2 px-1 font-mono text-[0.9em]">{part.slice(1, -1)}</code>
    : <Fragment key={i}>{part.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")}</Fragment>);
}

const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** The little formatting an answer or a report uses: headings, lists, paragraphs. Never HTML. */
export function Prose({ text, className }: { text: string; className?: string }) {
  const blocks: { is: "p" | "h" | "ul" | "ol"; lines: string[] }[] = [];
  let open = false;
  for (const line of text.split("\n")) {
    const last = blocks.at(-1);
    if (!line.trim()) open = false;
    else if (/^#{1,6}\s/.test(line)) {
      blocks.push({ is: "h", lines: [line.replace(/^#+\s*/, "")] });
      open = false;
    } else if (BULLET.test(line)) {
      const is = /^\s*\d/.test(line) ? "ol" : "ul";
      const item = line.replace(BULLET, "");
      if (last?.is === is) last.lines.push(item);
      else blocks.push({ is, lines: [item] });
      open = true;
    } else if (open && last) last.lines[last.lines.length - 1] += ` ${line.trim()}`;
    else {
      blocks.push({ is: "p", lines: [line.trim()] });
      open = true;
    }
  }
  return (
    <div className={className}>
      {blocks.map((b, i) => {
        if (b.is === "h") return <h3 key={i} className="type-subhead mt-4 mb-1 first:mt-0">{inline(b.lines[0])}</h3>;
        if (b.is === "p") return <p key={i} className="mt-2 leading-[22px] text-pretty first:mt-0">{inline(b.lines[0])}</p>;
        const List = b.is;
        return <List key={i} className={`mt-1.5 space-y-0.5 pl-5 leading-[22px] first:mt-0 ${b.is === "ol" ? "list-decimal" : "list-disc"} marker:text-text-3`}>{b.lines.map((line, j) => <li key={j}>{inline(line)}</li>)}</List>;
      })}
    </div>
  );
}
