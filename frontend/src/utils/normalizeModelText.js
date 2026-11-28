export function normalizeModelText(text) {
  if (!text) return "";
  return String(text)
    .replace(/[^\S\r\n]/g, " ")
    .replace(/[\u2010\u2011]/g, "-");
}
