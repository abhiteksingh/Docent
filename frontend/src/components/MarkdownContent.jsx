import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { normalizeModelText } from "../utils/normalizeModelText";

const CITATION_SPLIT_RE = /(\[p\.\d+\])/g;
const CITATION_MATCH_RE = /^\[p\.(\d+)\]$/;

function transformMdastNode(node, inLink = false) {
  if (!node || !Array.isArray(node.children)) {
    return;
  }

  const nextChildren = [];
  const nextInLink = inLink || node.type === "link";

  for (const child of node.children) {
    if (child.type === "code" || child.type === "inlineCode") {
      nextChildren.push(child);
      continue;
    }

    if (child.type === "text") {
      const normalized = normalizeModelText(child.value);

      if (nextInLink) {
        nextChildren.push({ ...child, value: normalized });
        continue;
      }

      const parts = normalized.split(CITATION_SPLIT_RE);
      for (const part of parts) {
        if (!part) continue;
        const match = part.match(CITATION_MATCH_RE);
        if (match) {
          const page = parseInt(match[1], 10);
          nextChildren.push({
            type: "citation",
            data: {
              hName: "citation-badge",
              hProperties: {
                page,
                label: part,
              },
            },
          });
        } else {
          nextChildren.push({ type: "text", value: part });
        }
      }
      continue;
    }

    transformMdastNode(child, nextInLink);
    nextChildren.push(child);
  }

  node.children = nextChildren;
}

function remarkNormalizeAndCitations() {
  return (tree) => {
    transformMdastNode(tree, false);
  };
}

export default function MarkdownContent({ content, citations = [], onSelectCitation }) {
  const components = {
    p: ({ children }) => (
      <p className="my-1.5 first:mt-0 last:mb-0">{children}</p>
    ),
    ul: ({ children }) => (
      <ul className="list-disc pl-4 my-1.5 space-y-1">{children}</ul>
    ),
    ol: ({ children }) => (
      <ol className="list-decimal pl-4 my-1.5 space-y-1">{children}</ol>
    ),
    li: ({ children }) => <li>{children}</li>,
    strong: ({ children }) => (
      <strong className="font-semibold text-inherit">{children}</strong>
    ),
    table: ({ children }) => (
      <div className="overflow-x-auto max-w-full my-2 [overflow-wrap:normal]">
        <table className="w-full border-collapse text-left border border-zinc-200">{children}</table>
      </div>
    ),
    th: ({ children }) => (
      <th className="px-2.5 py-1.5 font-semibold border whitespace-nowrap bg-zinc-100 border-zinc-200 text-zinc-800">{children}</th>
    ),
    td: ({ children }) => (
      <td className="px-2.5 py-1.5 border border-zinc-200 text-zinc-700">{children}</td>
    ),
    pre: ({ children }) => (
      <pre className="overflow-x-auto max-w-full my-2 p-2.5 rounded-lg font-mono [overflow-wrap:normal] bg-zinc-100 border border-zinc-200 text-zinc-800">{children}</pre>
    ),
    code: ({ className, children, ...props }) => (
      <code className={`font-mono ${className || ""}`} {...props}>
        {children}
      </code>
    ),
    a: ({ href, children }) => {
      if (!href) {
        return <span>{children}</span>;
      }
      return (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className="underline hover:opacity-80"
        >
          {children}
        </a>
      );
    },
    img: ({ alt }) => (
      <span className="italic opacity-80">{alt || "Image"}</span>
    ),
    "citation-badge": ({ page, label }) => {
      const pageNum = parseInt(page, 10);
      const matches = (citations || []).filter((citation) => Number(citation.page) === pageNum);
      if (matches.length !== 1 || !matches[0].text) {
        return <span>{label}</span>;
      }
      return (
        <button
          type="button"
          onClick={() =>
            onSelectCitation && onSelectCitation(matches[0])
          }
          className="inline-flex items-center mx-1"
          title={`Jump to Page ${pageNum}`}
        >
          {label}
        </button>
      );
    },
  };

  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkNormalizeAndCitations]}
      components={components}
    >
      {content}
    </ReactMarkdown>
  );
}
