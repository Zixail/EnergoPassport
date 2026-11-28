import { Fragment, type ReactNode } from 'react';

/**
 * Минимальный безопасный рендер Markdown для ответов ИИ-помощника:
 * заголовки, списки с одним уровнем вложенности, **жирный** и `код`.
 * HTML из ответа не интерпретируется — всё выводится как текст React.
 */

interface ListItem {
  text: string;
  ordered: boolean;
  children: ListItem[];
}

type Block =
  | { type: 'heading'; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'list'; items: ListItem[] }
  | { type: 'table'; headers: string[]; rows: string[][] };

const HEADING_RE = /^\s*#{1,4}\s+(.*)$/;
const ITEM_RE = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
const TABLE_SEP_RE = /^\|?\s*:?-{2,}:?(?:\s*\|\s*:?-{2,}:?)+\s*\|?$/;
const INLINE_RE = /(\*\*(?:(?!\*\*).)+\*\*|`[^`]+`)/g;

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map((cell) => cell.trim());
}

function normalizeInlineLists(raw: string): string {
  return raw
    .replace(/\r/g, '')
    .replace(/[ \t]+(#{1,4}\s+)/g, '\n\n$1')
    .replace(/([.!?;])[ \t]+(\d+[.)])[ \t]+(?=[А-ЯЁA-Z*`])/g, '$1\n$2 ')
    .replace(/(:)[ \t]+-[ \t]+(?=[А-ЯЁA-Z*`])/g, '$1\n  - ')
    .replace(/([.;)])[ \t]+-[ \t]+(?=[А-ЯЁA-Z*`])/g, '$1\n  - ');
}

function parse(source: string): Block[] {
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  let list: ListItem[] | null = null;
  const lines = normalizeInlineLists(source).split('\n');

  const flushParagraph = () => {
    if (paragraph.length) {
      blocks.push({ type: 'paragraph', text: paragraph.join('\n') });
      paragraph = [];
    }
  };
  const flushList = () => {
    if (list) {
      blocks.push({ type: 'list', items: list });
      list = null;
    }
  };

  for (let idx = 0; idx < lines.length; idx += 1) {
    const line = lines[idx];
    if (!line.trim() || /^-{3,}$/.test(line.trim())) {
      flushParagraph();
      flushList();
      continue;
    }
    if (line.includes('|') && idx + 1 < lines.length && TABLE_SEP_RE.test(lines[idx + 1].trim())) {
      flushParagraph();
      flushList();
      const headers = splitTableRow(line);
      const rows: string[][] = [];
      idx += 2;
      while (idx < lines.length && lines[idx].includes('|') && lines[idx].trim()) {
        if (!TABLE_SEP_RE.test(lines[idx].trim())) {
          rows.push(splitTableRow(lines[idx]));
        }
        idx += 1;
      }
      idx -= 1;
      blocks.push({ type: 'table', headers, rows });
      continue;
    }
    const heading = line.match(HEADING_RE);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push({ type: 'heading', text: heading[1] });
      continue;
    }
    const item = line.match(ITEM_RE);
    if (item) {
      flushParagraph();
      const nested = item[1].length >= 2;
      const entry: ListItem = { text: item[3], ordered: /\d/.test(item[2]), children: [] };
      if (nested && list && list.length) {
        list[list.length - 1].children.push(entry);
      } else {
        if (list && list[0].ordered !== entry.ordered) {
          flushList();
        }
        list = list ?? [];
        list.push(entry);
      }
      continue;
    }
    if (list && /^\s{2,}/.test(line)) {
      list[list.length - 1].text += ` ${line.trim()}`;
      continue;
    }
    flushList();
    paragraph.push(line.trim());
  }
  flushParagraph();
  flushList();
  return blocks;
}

function inline(text: string): ReactNode {
  return text.split(INLINE_RE).map((part, index) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={index}>{inline(part.slice(2, -2))}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      const inner = part.slice(1, -1);
      return (
        <code
          key={index}
          className={`rounded bg-slate-100 px-1 py-px text-[0.92em] text-post-navy ${
            inner.length <= 24 ? 'whitespace-nowrap' : ''
          }`}
        >
          {inner}
        </code>
      );
    }
    return <Fragment key={index}>{part}</Fragment>;
  });
}

function List({ items }: { items: ListItem[] }) {
  const Tag = items[0]?.ordered ? 'ol' : 'ul';
  return (
    <Tag className={`space-y-1 pl-5 ${items[0]?.ordered ? 'list-decimal' : 'list-disc'}`}>
      {items.map((item, index) => (
        <li key={index}>
          {inline(item.text)}
          {item.children.length > 0 && (
            <div className="mt-1">
              <List items={item.children} />
            </div>
          )}
        </li>
      ))}
    </Tag>
  );
}

export function Markdown({ source }: { source: string }) {
  return (
    <div className="space-y-2 break-words">
      {parse(source).map((block, index) => {
        if (block.type === 'heading') {
          return (
            <h3 key={index} className="text-sm font-bold text-post-black">
              {inline(block.text)}
            </h3>
          );
        }
        if (block.type === 'table') {
          return (
            <div key={index} className="overflow-x-auto rounded-lg border border-post-border">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="bg-post-surface text-post-metal">
                  <tr>
                    {block.headers.map((header, hIdx) => (
                      <th key={hIdx} className="border-b border-post-border px-2.5 py-1.5 font-semibold">
                        {inline(header)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-post-border bg-white">
                  {block.rows.map((row, rIdx) => (
                    <tr key={rIdx}>
                      {row.map((cell, cIdx) => (
                        <td key={cIdx} className="px-2.5 py-1.5 align-top text-post-black">
                          {inline(cell)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        if (block.type === 'list') {
          return <List key={index} items={block.items} />;
        }
        return (
          <p key={index} className="whitespace-pre-line">
            {inline(block.text)}
          </p>
        );
      })}
    </div>
  );
}
