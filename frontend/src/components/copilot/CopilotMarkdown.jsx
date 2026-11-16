import React from 'react';

// Minimal, dependency-free Markdown renderer that builds React elements (no innerHTML → no XSS).
// Supports: ### headings, bullet & numbered lists, **bold**, *italic* / _italic_, `code`, pipe tables, --- rules.

const INLINE_RE = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|_[^_\s][^_]*_)/g;

function renderInline(text, keyPrefix) {
  const parts = String(text).split(INLINE_RE);
  return parts.map((part, i) => {
    const key = `${keyPrefix}-${i}`;
    if (!part) return null;
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={key} className="font-semibold text-white">{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return <code key={key} className="px-1 py-px rounded bg-slate-900 text-cyan-300 font-mono text-[0.92em]">{part.slice(1, -1)}</code>;
    }
    if ((part.startsWith('*') && part.endsWith('*')) || (part.startsWith('_') && part.endsWith('_'))) {
      if (part.length > 2) return <em key={key} className="text-slate-300">{part.slice(1, -1)}</em>;
    }
    return <React.Fragment key={key}>{part}</React.Fragment>;
  });
}

const isTableRow = (l) => /^\s*\|.*\|\s*$/.test(l);
const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
const splitRow = (l) => l.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());

export default function CopilotMarkdown({ text }) {
  const lines = String(text || '').replace(/\r\n/g, '\n').split('\n');
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) { i++; continue; }

    // Horizontal rule
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} className="border-slate-700/70 my-1" />);
      i++; continue;
    }

    // Headings
    const h = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      const level = h[1].length;
      const cls = level <= 2
        ? 'text-[13px] font-bold text-white mt-1'
        : 'text-[12px] font-semibold text-blue-300 mt-1 uppercase tracking-wide';
      blocks.push(<div key={`h-${i}`} className={cls}>{renderInline(h[2].replace(/\*\*/g, ''), `h${i}`)}</div>);
      i++; continue;
    }

    // Tables
    if (isTableRow(line) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const header = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && isTableRow(lines[i])) { rows.push(splitRow(lines[i])); i++; }
      blocks.push(
        <div key={`t-${i}`} className="overflow-x-auto -mx-0.5">
          <table className="w-full text-[11px] border-collapse">
            <thead>
              <tr>{header.map((c, ci) => <th key={ci} className="text-left font-semibold text-slate-300 border-b border-slate-700 px-1.5 py-1">{renderInline(c, `th${ci}`)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri} className="odd:bg-slate-900/40">
                  {r.map((c, ci) => <td key={ci} className="px-1.5 py-1 border-b border-slate-800 font-mono">{renderInline(c, `td${ri}-${ci}`)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Lists (bullets or numbered); consecutive items grouped, indented items nested visually
    const listMatch = (l) => l.match(/^(\s*)([-*•]|\d+[.)])\s+(.*)$/);
    if (listMatch(line)) {
      const ordered = /\d/.test(listMatch(line)[2]);
      const items = [];
      while (i < lines.length && listMatch(lines[i])) {
        const m = listMatch(lines[i]);
        items.push({ indent: m[1].length >= 2, text: m[3], marker: m[2] });
        i++;
      }
      const Tag = ordered ? 'ol' : 'ul';
      blocks.push(
        <Tag key={`l-${i}`} className={`${ordered ? 'list-decimal' : 'list-disc'} pl-4 space-y-0.5 marker:text-blue-400`}>
          {items.map((it, ii) => (
            <li key={ii} className={it.indent ? 'ml-3 text-slate-300' : ''}>{renderInline(it.text, `li${i}-${ii}`)}</li>
          ))}
        </Tag>
      );
      continue;
    }

    // Paragraph: merge consecutive plain lines
    const para = [trimmed];
    i++;
    while (
      i < lines.length && lines[i].trim() &&
      !/^(#{1,6})\s/.test(lines[i].trim()) && !listMatch(lines[i]) && !isTableRow(lines[i]) &&
      !/^(-{3,}|\*{3,}|_{3,})$/.test(lines[i].trim())
    ) {
      para.push(lines[i].trim());
      i++;
    }
    blocks.push(
      <p key={`p-${i}`}>
        {para.map((pl, pi) => (
          <React.Fragment key={pi}>
            {pi > 0 && <br />}
            {renderInline(pl, `p${i}-${pi}`)}
          </React.Fragment>
        ))}
      </p>
    );
  }

  return <div className="space-y-1.5 break-words">{blocks}</div>;
}
