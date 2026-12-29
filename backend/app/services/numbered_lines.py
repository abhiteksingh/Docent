import re
from typing import Any, Collection, List

LEFT_OUT = "[...]"
MAX_BESIDE = 150
_PIECE = re.compile(r".{1,1000}(?:\s|$)|.{1,1000}")

def split_lines(pages: List[dict]) -> List[dict]:
    lines = []
    labels, names = {}, {}
    for page in pages:
        source, name = page.get("source_id") or page.get("filename"), page.get("filename") or ""
        if source not in labels:
            names[name] = names.get(name, 0) + 1
            labels[source] = name if names[name] == 1 else f"{name} ({names[name]})"
        for printed in (page.get("text") or "").splitlines():
            for piece in _PIECE.findall(printed):
                if piece.strip():
                    lines.append({"text": " ".join(piece.split()), "page": page.get("page"), "filename": labels[source]})
    return lines if len(labels) > 1 else [{**line, "filename": ""} for line in lines]

def first_lines(lines: List[dict], limit: int) -> List[int]:
    picked = []
    for position, line in enumerate(lines):
        limit -= len(line["text"]) + 1
        if limit < 0:
            break
        picked.append(position)
    return picked

def number_lines(lines: List[dict], picked: List[int]) -> str:
    result = []
    for position, previous in zip(picked, [-1] + picked):
        if position != previous + 1:
            result.append(LEFT_OUT)
        if lines[position]["filename"] and (previous < 0 or lines[position]["filename"] != lines[previous]["filename"]):
            result.append(f"[File: {lines[position]['filename']}]")
        result.append(f"{position + 1}: {lines[position]['text']}")
    if picked and picked[-1] != len(lines) - 1:
        result.append(LEFT_OUT)
    return "\n".join(result)

def chosen_lines(numbers: Any, picked: Collection[int]) -> List[int]:
    numbers = [str(number).strip() for number in (numbers if isinstance(numbers, list) else [numbers])]
    if not all(re.fullmatch(r"[0-9]{1,6}", number) and int(number) - 1 in picked for number in numbers):
        return []
    return sorted({int(number) - 1 for number in numbers})

def joined_lines(positions: List[int], lines: List[dict]) -> List[List[int]]:
    parts = []
    for position in positions:
        if parts and position == parts[-1][-1] + 1 and all(lines[position][key] == lines[position - 1][key] for key in ("filename", "page")):
            parts[-1].append(position)
        else:
            parts.append([position])
    return parts

def shown_lines(positions: List[int], lines: List[dict]) -> List[dict]:
    def beside(position, inside):
        same_file = 0 <= position < len(lines) and lines[position]["filename"] == lines[inside]["filename"]
        return lines[position]["text"] if same_file else ""

    return [
        {**lines[part[0]], "text": " ".join(lines[position]["text"] for position in part),
         "before": beside(part[0] - 1, part[0])[-MAX_BESIDE:], "after": beside(part[-1] + 1, part[-1])[:MAX_BESIDE]}
        for part in joined_lines(positions, lines)
    ]
