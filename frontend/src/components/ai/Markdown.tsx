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
  | { type: 'list'; items: ListItem[] };

const HEADING_RE = /^#{1,4}\s+(.*)$/;
const ITEM_RE = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
const INLINE_RE = /(\*\*(?:(?!\*\*).)+\*\*|`[^`]+`)/g;

function parse(source: string): Block[] {
  const blocks: Block[] = [];
  let paragraph: string[] = [];
  let list: ListItem[] | null = null;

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

  for (const line of source.replace(/\r/g, '').split('\n')) {
    if (!line.trim() || /^-{3,}$/.test(line.trim())) {
      flushParagraph();
      flushList();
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
            <h3 key={index} className="text-sm font-bold text-post-navy">
              {inline(block.text)}
            </h3>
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
