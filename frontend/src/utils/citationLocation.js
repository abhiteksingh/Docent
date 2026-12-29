export function citationLocation(citation) {
  if (citation.type === "rows") {
    const [from, to] = citation.rows.split("-");
    if (citation.rows.includes(",")) return `${citation.count.toLocaleString()} rows`;
    return to ? `Rows ${from} to ${to}` : `Row ${from}`;
  }
  const name = (citation.filename || "").toLowerCase();
  const page = citation.page;
  if (page == null || page === "") return "Location unavailable";
  if (name.endsWith(".pptx")) return `Slide ${page}`;
  if (/\.(csv|xlsx)$/.test(name)) return `Spreadsheet section ${page}`;
  if (/\.(txt|md|docx)$/.test(name)) return `Text section ${page}`;
  return `Page ${page}`;
}

export const sourceText = (citation) => (citation.text || "").trim().replace(/^["“]|["”]$/g, "");
