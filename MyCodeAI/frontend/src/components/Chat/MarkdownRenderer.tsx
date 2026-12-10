import React, { useState } from "react";
import { Check, Copy } from "lucide-react";

const KEYWORDS = new Set([
  "def", "class", "return", "import", "from", "as", "if", "elif", "else",
  "for", "while", "try", "except", "finally", "with", "yield", "async", "await",
  "function", "const", "let", "var", "export", "default", "interface", "type",
  "true", "false", "null", "None", "True", "False", "SELECT", "FROM", "WHERE",
  "INSERT", "UPDATE", "DELETE", "CREATE", "TABLE", "JOIN", "ON", "GROUP", "BY",
  "public", "private", "static", "void", "int", "string", "bool", "return",
]);

function highlightLine(line: string): React.ReactNode[] {
  const tokens = line.split(/(\s+|[()[\]{}.,:;+-/*=<>!]+|"[^"]*"|'[^']*'|`[^`]*`)/g);
  return tokens.map((tok, i) => {
    if (!tok) return null;
    if (tok.startsWith("#") || tok.startsWith("//")) {
      return <span key={i} className="text-[#6a9955]">{tok}</span>;
    }
    if (
      (tok.startsWith('"') && tok.endsWith('"')) ||
      (tok.startsWith("'") && tok.endsWith("'")) ||
      (tok.startsWith("`") && tok.endsWith("`"))
    ) {
      return <span key={i} className="text-[#ce9178]">{tok}</span>;
    }
    if (/^\d+(\.\d+)?$/.test(tok)) {
      return <span key={i} className="text-[#b5cea8]">{tok}</span>;
    }
    if (KEYWORDS.has(tok)) {
      return <span key={i} className="text-[#569cd6] font-medium">{tok}</span>;
    }
    return <React.Fragment key={i}>{tok}</React.Fragment>;
  });
}

function CodeBlock({ language, code }: { language: string; code: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = () => {
    void navigator.clipboard?.writeText(code).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    });
  };

  const lines = code.split("\n");

  return (
    <div className="my-2.5 rounded-[12px] overflow-hidden border border-[#2a2a32] bg-[#141418] text-[#e5e5e5]">
      <div className="flex items-center justify-between px-3 py-1.5 bg-[#1c1c22] border-b border-[#2a2a32] text-[11px] font-mono text-[#9ca3af]">
        <span>{language || "code"}</span>
        <button
          type="button"
          onClick={handleCopy}
          aria-label={copied ? "Copied code" : "Copy code"}
          className="flex items-center gap-1 px-2 py-0.5 rounded hover:bg-[#2a2a32] text-[#d1d5db] cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-500/70"
        >
          {copied ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
          <span>{copied ? "Copied" : "Copy code"}</span>
        </button>
      </div>
      <pre className="p-3 overflow-x-auto max-h-[420px] overflow-y-auto text-[12.5px] leading-[1.55] font-mono">
        <code>
          {lines.map((line, idx) => (
            <div key={idx}>{highlightLine(line)}</div>
          ))}
        </code>
      </pre>
    </div>
  );
}

function isSafeUrl(url: string): boolean {
  try {
    const parsed = new URL(url, "https://example.com");
    return parsed.protocol === "http:" || parsed.protocol === "https:" || parsed.protocol === "mailto:";
  } catch {
    return false;
  }
}

function renderInline(text: string): React.ReactNode[] {
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g;
  const parts = text.split(pattern);
  return parts.map((part, idx) => {
    if (!part) return null;
    if (part.startsWith("`") && part.endsWith("`") && part.length >= 2) {
      return (
        <code
          key={idx}
          className="px-1.5 py-0.5 mx-0.5 rounded bg-[#ececef] dark:bg-[#26262e] font-mono text-[12.5px] text-[#141413] dark:text-[#f3f4f6]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length >= 4) {
      return <strong key={idx} className="font-semibold">{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length >= 2) {
      return <em key={idx} className="italic">{part.slice(1, -1)}</em>;
    }
    const linkMatch = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
    if (linkMatch) {
      const [, label, href] = linkMatch;
      if (isSafeUrl(href)) {
        return (
          <a
            key={idx}
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            className="text-blue-600 dark:text-blue-400 underline hover:opacity-80"
          >
            {label}
          </a>
        );
      }
      return <React.Fragment key={idx}>{label}</React.Fragment>;
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function renderMarkdownBlocks(markdown: string): React.ReactNode[] {
  const lines = markdown.split("\n");
  const nodes: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    if (/^(-{3,}|\*{3,})$/.test(trimmed)) {
      nodes.push(<hr key={`hr-${i}`} className="my-3 border-[#e5e5e8] dark:border-[#2a2a32]" />);
      i++;
      continue;
    }

    const headingMatch = /^(#{1,6})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const cls =
        level === 1
          ? "text-[18px] font-bold mt-3 mb-1.5"
          : level === 2
            ? "text-[16px] font-semibold mt-2.5 mb-1"
            : "text-[14.5px] font-semibold mt-2 mb-1";
      const HeadingTag = `h${level}` as "h1" | "h2" | "h3" | "h4" | "h5" | "h6";
      nodes.push(
        <HeadingTag key={`h-${i}`} className={cls}>
          {renderInline(headingMatch[2])}
        </HeadingTag>
      );
      i++;
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i++;
      }
      nodes.push(
        <blockquote
          key={`bq-${i}`}
          className="my-2 pl-3 border-l-2 border-[#d1d5db] dark:border-[#3f3f46] text-[#525252] dark:text-[#a1a1aa] italic"
        >
          {renderInline(quoteLines.join(" "))}
        </blockquote>
      );
      continue;
    }

    if (trimmed.startsWith("|") && i + 1 < lines.length && /^\|?[\s:-]+\|/.test(lines[i + 1].trim())) {
      const parseRow = (r: string) =>
        r
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const headers = parseRow(lines[i]);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        rows.push(parseRow(lines[i]));
        i++;
      }
      nodes.push(
        <div key={`tbl-${i}`} className="my-2.5 overflow-x-auto rounded-lg border border-[#e5e5e8] dark:border-[#2a2a32]">
          <table className="w-full text-left text-[13px] border-collapse">
            <thead className="bg-[#f3f4f6] dark:bg-[#1c1c22]">
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi} className="px-3 py-1.5 font-semibold border-b border-[#e5e5e8] dark:border-[#2a2a32]">
                    {renderInline(h)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, ri) => (
                <tr key={ri} className="border-b last:border-b-0 border-[#e5e5e8] dark:border-[#2a2a32]">
                  {row.map((cell, ci) => (
                    <td key={ci} className="px-3 py-1.5">
                      {renderInline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    if (/^[-*]\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*]\s+/, ""));
        i++;
      }
      nodes.push(
        <ul key={`ul-${i}`} className="my-1.5 pl-5 list-disc space-y-1">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>
      );
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items: string[] = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i++;
      }
      nodes.push(
        <ol key={`ol-${i}`} className="my-1.5 pl-5 list-decimal space-y-1">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>
      );
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(#{1,6}\s+|[-*]\s+|\d+\.\s+|>\s?|(-{3,}|\*{3,})$|\|)/.test(lines[i].trim())
    ) {
      paraLines.push(lines[i]);
      i++;
    }
    nodes.push(
      <p key={`p-${i}`} className="my-1.5 leading-[1.6]">
        {renderInline(paraLines.join("\n"))}
      </p>
    );
  }

  return nodes;
}

export function MarkdownRenderer({ content }: { content: string }) {
  const segments = content.split(/(```[a-zA-Z0-9_+-]*\n[\s\S]*?(?:```|$))/g);

  return (
    <div className="space-y-1 break-words">
      {segments.map((seg, idx) => {
        if (!seg) return null;
        const fenceMatch = /^```([a-zA-Z0-9_+-]*)\n([\s\S]*?)(?:```)?$/.exec(seg);
        if (fenceMatch) {
          return <CodeBlock key={idx} language={fenceMatch[1]} code={fenceMatch[2].replace(/\n$/, "")} />;
        }
        return <React.Fragment key={idx}>{renderMarkdownBlocks(seg)}</React.Fragment>;
      })}
    </div>
  );
}
