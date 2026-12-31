import katex from 'katex';
import { Fragment, useMemo, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { useI18n } from '../i18n';
import { localizeStrategyIds } from '../lib/strategies';

/** Safe Markdown renderer: raw HTML is never injected; KaTeX trust=false; untrusted text escaped. */

function escapeHtml(s: string): string {
  return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

const DSML_BLOCK_RE = /<[^>]*DSML[^>]*>[\s\S]*?<\/[^>]*DSML[^>]*>/gi;
// Standalone / unpaired DSML tags incl. full-width bar variants.
const DSML_TAG_RE = /<\/?[^>]*DSML[^>]*>/gi;
const XML_INVOKE_RE = /<invoke\s+name=["'][^"']+["'][^>]*>[\s\S]*?<\/invoke>/gi;

export function sanitizeAssistantMarkdown(text: string): { text: string; hidden: boolean } {
  let hidden = false;
  let out = String(text || '').replace(DSML_BLOCK_RE, () => { hidden = true; return ''; });
  out = out.replace(XML_INVOKE_RE, () => { hidden = true; return ''; });
  out = out.replace(DSML_TAG_RE, () => { hidden = true; return ''; });
  out = out.replace(/\n{3,}/g, '\n\n').trim();
  return { text: out, hidden };
}

function renderKatex(tex: string, displayMode: boolean): ReactNode {
  try {
    const html = katex.renderToString(tex, { displayMode, throwOnError: false, trust: false, strict: 'ignore', output: 'html' });
    return <span className={displayMode ? 'block my-2 overflow-x-auto' : 'inline-block align-middle'} dangerouslySetInnerHTML={{ __html: html }} />;
  } catch {
    return <code>{tex}</code>;
  }
}

function safeUrl(url: string): string | null {
  const u = url.trim();
  if (u.startsWith('/') && !u.startsWith('//')) return u;
  if (u.startsWith('#')) return u;
  if (/^https?:\/\//i.test(u)) return u;
  return null;
}

function renderLink(label: ReactNode, url: string, key: number): ReactNode {
  const safe = safeUrl(url);
  if (!safe) return <span key={key}>{label}</span>;
  if (safe.startsWith('/')) {
    return (
      <Link key={key} to={safe} className="link">
        {label}
      </Link>
    );
  }
  return (
    <a key={key} href={safe} target="_blank" rel="noopener noreferrer nofollow" className="link">
      {label}
    </a>
  );
}

function inline(rawText: string, keyPrefix: string, lang: 'zh' | 'en' = 'zh'): ReactNode[] {
  const text = localizeStrategyIds(rawText, lang);
  const nodes: ReactNode[] = [];
  let i = 0;
  let key = 0;
  const pushText = (t: string) => {
    if (t) nodes.push(<Fragment key={`${keyPrefix}-t${key++}`}>{t}</Fragment>);
  };
  while (i < text.length) {
    // inline math $...$ (not escaped, not empty, no newline)
    if (text[i] === '$' && text[i + 1] !== '$') {
      const end = text.indexOf('$', i + 1);
      if (end > i + 1 && !text.slice(i + 1, end).includes('\n') && text[end - 1] !== '\\') {
        nodes.push(<Fragment key={`${keyPrefix}-m${key++}`}>{renderKatex(text.slice(i + 1, end), false)}</Fragment>);
        i = end + 1;
        continue;
      }
    }
    // inline code
    if (text[i] === '`') {
      const end = text.indexOf('`', i + 1);
      if (end > i) {
        nodes.push(<code key={`${keyPrefix}-c${key++}`} className="md-code-inline">{text.slice(i + 1, end)}</code>);
        i = end + 1;
        continue;
      }
    }
    // image ![alt](url) -> render as link text (no remote image loading)
    if (text[i] === '!' && text[i + 1] === '[') {
      const m = /^!\[([^\]]*)\]\(([^)\s]+)\)/.exec(text.slice(i));
      if (m) {
        nodes.push(<span key={`${keyPrefix}-img${key++}`} className="text-muted">[image: {m[1] || m[2]}]</span>);
        i += m[0].length;
        continue;
      }
    }
    // link
    if (text[i] === '[') {
      const m = /^\[([^\]]+)\]\(([^)\s]+)\)/.exec(text.slice(i));
      if (m) {
        nodes.push(renderLink(inline(m[1], `${keyPrefix}-l${key}`, lang), m[2], key++));
        i += m[0].length;
        continue;
      }
    }
    // bold
    if (text.startsWith('**', i)) {
      const end = text.indexOf('**', i + 2);
      if (end > i + 2) {
        nodes.push(<strong key={`${keyPrefix}-b${key++}`}>{inline(text.slice(i + 2, end), `${keyPrefix}-b${key}`, lang)}</strong>);
        i = end + 2;
        continue;
      }
    }
    // italic *...*
    if (text[i] === '*' && text[i + 1] !== '*' && text[i + 1] !== ' ') {
      const end = text.indexOf('*', i + 1);
      if (end > i + 1 && text[end - 1] !== ' ') {
        nodes.push(<em key={`${keyPrefix}-i${key++}`}>{inline(text.slice(i + 1, end), `${keyPrefix}-i${key}`, lang)}</em>);
        i = end + 1;
        continue;
      }
    }
    // tool-call citation token tc_xxx -> scrolls to / highlights the matching tool card
    if (text.startsWith('tc_', i)) {
      const m = /^tc_[a-zA-Z0-9]{4,40}/.exec(text.slice(i));
      if (m) {
        const cid = m[0];
        nodes.push(
          <button
            key={`${keyPrefix}-tc${key++}`}
            type="button"
            className="link mono text-[10.5px] align-baseline"
            title={`tool_call_id: ${cid}`}
            onClick={() => {
              const el = document.querySelector(`[data-tool-call-id="${cid}"]`);
              if (el) {
                el.scrollIntoView({ block: 'center', behavior: 'smooth' });
                el.classList.add('ring-2', 'ring-brand/60');
                window.setTimeout(() => el.classList.remove('ring-2', 'ring-brand/60'), 1600);
              }
            }}
          >
            {cid}
          </button>,
        );
        i += cid.length;
        continue;
      }
    }
    // bare citation route e.g. /paper or /jobs/job_x etc.
    if (text[i] === '/' && (i === 0 || /\s|[(（:：,，]/.test(text[i - 1]))) {
      const m = /^(\/(?:paper|forward|research|alpha-library|experiments|papers|data-center|operations|jobs|assistant|health)(?:\/[A-Za-z0-9_.?=&%-]+)?(?:\?[^\s)）]+)?)/.exec(text.slice(i));
      if (m) {
        nodes.push(renderLink(m[1], m[1], key++));
        i += m[1].length;
        continue;
      }
    }
    // accumulate plain text until next special char
    let j = i + 1;
    while (j < text.length && !'`$[*!/'.includes(text[j]) && !(text[j] === 't' && text.startsWith('tc_', j))) j++;
    pushText(text.slice(i, j));
    i = j;
  }
  return nodes;
}

interface Block {
  type: 'p' | 'h' | 'code' | 'ul' | 'ol' | 'table' | 'quote' | 'hr' | 'math';
  level?: number;
  content?: string;
  lang?: string;
  items?: string[];
  rows?: string[][];
  header?: string[];
}

function splitRow(line: string): string[] {
  const t = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return t.split('|').map((c) => c.trim());
}

function parseBlocks(src: string): Block[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n');
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    // code fence
    if (/^\s*```/.test(line)) {
      const lang = line.trim().replace(/^```/, '').trim();
      const buf: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) { buf.push(lines[i]); i++; }
      if (i < lines.length) i++;
      blocks.push({ type: 'code', lang, content: buf.join('\n') });
      continue;
    }
    // display math $$ ... $$
    if (/^\s*\$\$/.test(line)) {
      const rest = line.trim().slice(2);
      if (rest.endsWith('$$') && rest.length >= 2) {
        blocks.push({ type: 'math', content: rest.slice(0, -2).trim() });
        i++; continue;
      }
      const buf: string[] = [rest];
      i++;
      while (i < lines.length && !/\$\$\s*$/.test(lines[i])) { buf.push(lines[i]); i++; }
      if (i < lines.length) { buf.push(lines[i].replace(/\$\$\s*$/, '')); i++; }
      blocks.push({ type: 'math', content: buf.join('\n').trim() });
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) { blocks.push({ type: 'h', level: h[1].length, content: h[2] }); i++; continue; }
    if (/^\s*([-*_])\s*\1\s*\1[\s\-*_]*$/.test(line)) { blocks.push({ type: 'hr' }); i++; continue; }
    if (/^\s*>\s?/.test(line)) {
      const buf: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^\s*> ?/, '')); i++; }
      blocks.push({ type: 'quote', content: buf.join('\n') });
      continue;
    }
    // table
    if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const header = splitRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
      blocks.push({ type: 'table', header, rows });
      continue;
    }
    // lists
    if (/^\s*[-*+]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*[-*+]\s+/, '')); i++; }
      blocks.push({ type: 'ul', items });
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) { items.push(lines[i].replace(/^\s*\d+[.)]\s+/, '')); i++; }
      blocks.push({ type: 'ol', items });
      continue;
    }
    // paragraph
    const buf: string[] = [line];
    i++;
    while (i < lines.length && lines[i].trim() && !/^\s*(```|#{1,4}\s|>\s?|[-*+]\s|\d+[.)]\s|\|)/.test(lines[i]) && !/^\s*\$\$/.test(lines[i])) {
      buf.push(lines[i]); i++;
    }
    blocks.push({ type: 'p', content: buf.join('\n') });
  }
  return blocks;
}

export function Markdown({ content, className }: { content: string; className?: string }) {
  const { lang } = useI18n();
  const safe = useMemo(() => sanitizeAssistantMarkdown(content || ''), [content]);
  const blocks = useMemo(() => parseBlocks(safe.text), [safe.text]);
  return (
    <div className={`md-body ${className || ''}`}>
      {safe.hidden && <div className="text-[10.5px] text-muted border border-dashed border-border rounded px-2 py-1 mb-1.5" data-testid="unparsed-tool-hidden">{lang === 'zh' ? '⚠ 无法解析的工具请求输出已隐藏 / unparsed tool-request output hidden' : '⚠ Unparsed tool-request output hidden'}</div>}
      {blocks.map((b, idx) => {
        if (b.type === 'h') {
          const Tag = (`h${Math.min(4, Math.max(1, b.level || 1))}` as unknown) as 'h1';
          return <Tag key={idx} className={`md-h md-h${b.level}`}>{inline(b.content || '', `h${idx}`, lang)}</Tag>;
        }
        if (b.type === 'p') {
          const parts = (b.content || '').split('\n');
          return (
            <p key={idx} className="md-p">
              {parts.map((p, j) => (
                <Fragment key={j}>
                  {inline(p, `p${idx}-${j}`, lang)}
                  {j < parts.length - 1 && <br />}
                </Fragment>
              ))}
            </p>
          );
        }
        if (b.type === 'code') {
          return (
            <div key={idx} className="md-code-wrap">
              <div className="md-code-head">
                <span>{b.lang || 'text'}</span>
                <button type="button" className="btn btn-ghost btn-sm !h-5 !px-1.5 text-[10.5px]" onClick={() => navigator.clipboard?.writeText(b.content || '')}>复制代码</button>
              </div>
              <pre className="md-code"><code>{b.content}</code></pre>
            </div>
          );
        }
        if (b.type === 'math') return <div key={idx}>{renderKatex(b.content || '', true)}</div>;
        if (b.type === 'ul') {
          return <ul key={idx} className="md-ul">{b.items?.map((it, j) => <li key={j}>{inline(it, `ul${idx}-${j}`, lang)}</li>)}</ul>;
        }
        if (b.type === 'ol') {
          return <ol key={idx} className="md-ol">{b.items?.map((it, j) => <li key={j}>{inline(it, `ol${idx}-${j}`, lang)}</li>)}</ol>;
        }
        if (b.type === 'quote') return <blockquote key={idx} className="md-quote">{inline(b.content || '', `q${idx}`, lang)}</blockquote>;
        if (b.type === 'hr') return <hr key={idx} className="md-hr" />;
        if (b.type === 'table') {
          return (
            <div key={idx} className="md-table-wrap">
              <table className="table-dense md-table">
                <thead><tr>{b.header?.map((h, j) => <th key={j}>{inline(h, `th${idx}-${j}`, lang)}</th>)}</tr></thead>
                <tbody>
                  {b.rows?.map((r, ri) => (
                    <tr key={ri}>{r.map((c, ci) => <td key={ci}>{inline(c, `td${idx}-${ri}-${ci}`, lang)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        return null;
      })}
    </div>
  );
}

export { escapeHtml };
