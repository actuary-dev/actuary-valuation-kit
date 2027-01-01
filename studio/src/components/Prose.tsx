import { Fragment, type ReactNode } from "react";

const LINK = /\[([^\]]+)\]\((https:\/\/[^\s()<>"]+)\)/;

/** A link of an answer. It names the site it leads to, so a label cannot hide the address. */
function Link({ label, href }: { label: string; href: string }) {
  let site: string;
  try {
    site = new URL(href).hostname;
  } catch {
    return <>{label}</>;
  }
  return <><a href={href} title={href} target="_blank" rel="noopener noreferrer" className="text-accent-text underline underline-offset-2">{label}</a>{label.includes(site) ? "" : ` (${site})`}</>;
}

/** What a link to a place in the page, such as `#evidence-7`, becomes. */
export type Mark = (target: string, label: string) => ReactNode;

/** Bold, code, links to a site and plain text of one line. */
function inline(text: string, mark?: Mark): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((part, i) =>
    part.startsWith("**") && part.length > 4 ? <strong key={i} className="font-semibold">{inline(part.slice(2, -2), mark)}</strong>
    : part.startsWith("`") && part.length > 2 ? <code key={i} className="rounded bg-surface-2 px-1 font-mono text-[0.9em]">{part.slice(1, -1)}</code>
    : <Fragment key={i}>{part.split(/(\[[^\]]+\]\([^)]*\))/).map((piece, j) => {
        const place = mark && /^\[([^\]]+)\]\((#[^)]*)\)$/.exec(piece);
        if (place) return <Fragment key={j}>{mark(place[2], place[1])}</Fragment>;
        const link = LINK.exec(piece);
        return link ? <Link key={j} label={link[1]} href={link[2]} /> : piece.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
      })}</Fragment>);
}

const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/;

const cells = (row: string) => row.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim());

/** The little formatting an answer or a report uses: headings, lists, tables, paragraphs. Never HTML. */
export function Prose({ text, className, mark }: { text: string; className?: string; mark?: Mark }) {
  const blocks: { is: "p" | "h" | "ul" | "ol" | "table"; lines: string[] }[] = [];
  let open = false;
  for (const line of text.split("\n")) {
    const last = blocks.at(-1);
    if (!line.trim()) open = false;
    else if (/^#{1,6}\s/.test(line)) {
      blocks.push({ is: "h", lines: [line.replace(/^#+\s*/, "")] });
      open = false;
    } else if (/^\s*\|.*\|\s*$/.test(line)) {
      if (open && last?.is === "table") last.lines.push(line);
      else blocks.push({ is: "table", lines: [line] });
      open = true;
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
        if (b.is === "h") return <h3 key={i} className="type-subhead mt-4 mb-1 first:mt-0">{inline(b.lines[0], mark)}</h3>;
        if (b.is === "p") return <p key={i} className="mt-2 leading-[22px] text-pretty first:mt-0">{inline(b.lines[0], mark)}</p>;
        if (b.is === "table") {
          const [head, ...rows] = b.lines.filter((row) => !/^[\s|:-]+$/.test(row)).map(cells);
          const num = (cell: string) => (/^[\s\d.,()+−%-]*\d[\s\d.,()+−%-]*$/.test(cell.replace(/\]\(.*?\)|[[*]/g, "")) ? "num" : undefined);
          return <div key={i} tabIndex={0} role="region" aria-label="Table" className="my-3 overflow-x-auto rounded-lg border border-border"><table className="grid-table w-full">
            <thead><tr>{head.map((cell, j) => <th key={j} scope="col" className={rows.length && rows.every((row) => num(row[j] ?? "")) ? "num" : undefined}>{inline(cell, mark)}</th>)}</tr></thead>
            <tbody>{rows.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k} className={num(cell)}>{inline(cell, mark)}</td>)}</tr>)}</tbody>
          </table></div>;
        }
        const List = b.is;
        return <List key={i} className={`mt-1.5 space-y-0.5 pl-5 leading-[22px] first:mt-0 ${b.is === "ol" ? "list-decimal" : "list-disc"} marker:text-text-3`}>{b.lines.map((line, j) => <li key={j}>{inline(line, mark)}</li>)}</List>;
      })}
    </div>
  );
}
