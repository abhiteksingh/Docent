export default function SourceText({ text }) {
  if (!text) {
    return <p className="italic text-zinc-500">No excerpt text available.</p>;
  }

  let normalized = text.replace(/([^\n])\s*[•●▪]\s*/g, "$1\n• ");

  normalized = normalized.replace(/([.!?])\s+(\d{1,2}\.\s+)/g, "$1\n\n$2");

  const lines = normalized.split("\n");

  const elements = [];
  let currentParagraph = [];

  const flushParagraph = (keyPrefix) => {
    if (currentParagraph.length > 0) {
      const textBlock = currentParagraph.join(" ").trim();
      if (textBlock) {
        elements.push(
          <p key={`${keyPrefix}-${elements.length}`} className="leading-relaxed [overflow-wrap:anywhere]">
            {textBlock}
          </p>
        );
      }
      currentParagraph = [];
    }
  };

  lines.forEach((line, idx) => {
    const trimmed = line.trim();
    if (!trimmed) {
      flushParagraph(`para-${idx}`);
      return;
    }

    const bulletMatch = trimmed.match(/^([•●▪]|[-*](?=\s))\s*(.+)/);
    if (bulletMatch) {
      flushParagraph(`pre-bullet-${idx}`);
      elements.push(
        <div key={`bullet-${idx}`} className="flex items-start gap-2 pl-1 py-0.5">
          <span className="text-zinc-400 select-none text-xs leading-relaxed">{bulletMatch[1]}</span>
          <span className="flex-1 min-w-0 leading-relaxed [overflow-wrap:anywhere]">{bulletMatch[2]}</span>
        </div>
      );
      return;
    }

    const numberedMatch = trimmed.match(/^(\d{1,2}(?:\.\d+)*\.?|\bStep\s+\d+:?)\s+(.+)/i);
    if (numberedMatch) {
      flushParagraph(`pre-num-${idx}`);
      elements.push(
        <div key={`num-${idx}`} className="flex items-start gap-2 pl-1 py-1">
          <span className="font-semibold text-zinc-400 select-none text-xs leading-relaxed shrink-0">
            {numberedMatch[1]}
          </span>
          <span className="flex-1 min-w-0 leading-relaxed font-medium [overflow-wrap:anywhere]">{numberedMatch[2]}</span>
        </div>
      );
      return;
    }

    currentParagraph.push(trimmed);
  });

  flushParagraph("final");

  return elements;
}
