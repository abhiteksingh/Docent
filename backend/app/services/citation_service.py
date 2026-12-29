import json
import re
from typing import Any

from backend.app.services.search_utils import plain_text


_CITATION_TAG = re.compile(r"<citation_ids\s*>(.*?)</citation_ids\s*>", re.IGNORECASE | re.DOTALL)
_SOURCE_MARK = re.compile(r'\s?(?:【[^】]*】|[(\[]\s*"?P\d+"?(?:\s*[,;]\s*"?P\d+"?)*\s*[)\]])')
_CITATION_START = re.compile(r"<citation_ids", re.IGNORECASE)
_MAX_LABELED_CONTEXT_CHARS = 30_000


def label_contract_passages(context: str, passages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    labelled = []
    positions = []
    deferred = []
    seen_sources = set()
    for passage in passages:
        text = passage.get("text") or ""
        if not text or text not in context:
            continue
        source_id = passage.get("source_id") or ""
        filename = passage.get("filename") or ""
        page = passage.get("page")
        identity = (source_id, filename, page, text)
        if identity in seen_sources:
            continue
        seen_sources.add(identity)
        start = context.index(text)
        end = start + len(text)
        overlaps = any(start < other_end and other_start < end for other_start, other_end, _ in positions)
        ambiguous_text = context.count(text) != 1 or sum(p.get("text") == text for p in passages) != 1
        if overlaps or ambiguous_text:
            where = f", Page {page}" if page is not None else ""
            own = next((head + text for head in (f"[Source: {filename or 'Document'}, {source_id}{where}]\n",
                                                 f"[Source: {filename or 'Document'}{where}]\n") if head + text in context), None)
            if own and context.count(own) == 1 and (context + "\n\n").count(own + "\n\n") == 1:
                start = context.index(own) + len(own) - len(text)
                if all(start != other_start for other_start, _, _ in positions):
                    passage_id = f"P{len(labelled) + 1}"
                    positions.append((start, start + len(text), passage_id))
                    labelled.append({**passage, "passage_id": passage_id})
                    continue
            if not source_id and (not filename or sum(
                (p.get("filename") or "") == filename and p.get("page") == page and p.get("text") == text
                for p in passages
            ) > 1):
                continue
            passage_id = f"P{len(labelled) + 1}"
            location = f", Page {page}" if page is not None else ""
            block = f"[Passage {passage_id}] [Source: {filename or 'Document'}, {source_id}{location}]\n{text}"
            label_size = sum(len(f"[Passage {item[2]}]\n") for item in positions)
            if len(context) + label_size + sum(len(item) + 2 for item in deferred) + len(block) + 2 > _MAX_LABELED_CONTEXT_CHARS:
                continue
            labelled.append({**passage, "passage_id": passage_id})
            deferred.append(block)
            continue
        passage_id = f"P{len(labelled) + 1}"
        positions.append((start, end, passage_id))
        labelled.append({**passage, "passage_id": passage_id})
    for start, _, passage_id in sorted(positions, reverse=True):
        context = context[:start] + f"[Passage {passage_id}]\n" + context[start:]
    if deferred:
        context += "\n\n" + "\n\n".join(deferred)
    return context, labelled


def strip_unmatched_page_markers(answer: str, passages: list[dict[str, Any]]) -> str:
    if len(passages) != 1:
        return re.sub(r"\[p\.(\d+)\]", "", answer, flags=re.IGNORECASE)
    return re.sub(
        r"\[p\.(\d+)\]",
        lambda marker: marker.group(0) if sum(p.get("page") == int(marker.group(1)) for p in passages) == 1 else "",
        answer,
        flags=re.IGNORECASE,
    )


def resolve_answer_citations(answer: str, passages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    matches = list(_CITATION_TAG.finditer(answer))
    ids = []
    for match in matches if len(matches) == len(_CITATION_START.findall(answer)) else []:
        try:
            value = json.loads(match.group(1))
            if isinstance(value, list) and all(isinstance(item, str) for item in value):
                ids += value
        except (ValueError, TypeError):
            pass

    clean = _CITATION_TAG.sub("", answer)

    def read_mark(match):
        marked = re.findall(r"P\d+", match.group(0))
        if any(plain_text(match.group(0)) in text or any(re.search(rf"\b{item}\b", text) for item in marked) for text in file_texts):
            return match.group(0)
        if not _CITATION_START.search(answer):
            ids.extend(marked)
        return ""

    file_texts = [plain_text(passage.get("text") or "") for passage in passages]
    clean = _SOURCE_MARK.sub(read_mark, clean)
    unclosed = _CITATION_START.search(clean)
    if unclosed:
        clean = clean[:unclosed.start()]
    else:
        lower = clean.lower()
        for index in range(len(clean)):
            suffix = lower[index:]
            if len(suffix) >= 2 and "<citation_ids".startswith(suffix):
                clean = clean[:index]
                break
    by_id = {}
    ambiguous_ids = set()
    for passage in passages:
        passage_id = passage.get("passage_id")
        if not isinstance(passage_id, str) or not passage_id:
            continue
        if passage_id in by_id:
            ambiguous_ids.add(passage_id)
        else:
            by_id[passage_id] = passage
    selected = []
    seen = set()
    for passage_id in ids:
        if passage_id in by_id and passage_id not in ambiguous_ids and passage_id not in seen:
            selected.append(by_id[passage_id])
            seen.add(passage_id)
    return clean.strip(), selected
