import json
import logging
from typing import List, Tuple, Optional, Dict, Any, TYPE_CHECKING
from fastapi.concurrency import run_in_threadpool
from backend.app.services.search_utils import SimpleBM25, reciprocal_rank_fusion
from backend.app.config.workspace_registry import RetrievalConfig
from backend.app.workspaces.base import BaseWorkspace

if TYPE_CHECKING:
    from backend.app.services.vector_service import PineconeVectorService
else:
    PineconeVectorService = Any

logger = logging.getLogger(__name__)
WHOLE_FILE_CHARS = 8000
SEARCH_CHARS = 8000
LABEL_CHARS = 50

def _source_page(value):
    try:
        number = float(value)
        return str(int(number)) if number > 0 and number.is_integer() else ""
    except (TypeError, ValueError, OverflowError):
        return ""

class RetrievalService:
    async def retrieve_context(
        self,
        chat_id: str,
        question: str,
        page: Optional[int],
        chunks_json: Optional[str],
        vector_service: Optional[PineconeVectorService],
        config: RetrievalConfig,
        raw_text: Optional[str] = None,
        strict_evidence: bool = False,
    ) -> Tuple[str, List[dict], Dict[str, Any]]:
        if config.retrieval_granularity.upper() == "DOCUMENT":
            logger.info(f"Retrieving whole document context for session {chat_id}")
            try:
                pages = json.loads(chunks_json) if chunks_json else []
            except (TypeError, ValueError):
                pages = []
            has_page_metadata = bool(pages) and all(_source_page(p.get("page")) for p in pages)
            if page is not None:
                pages = [p for p in pages if _source_page(page) and _source_page(p.get("page")) == _source_page(page)]
            all_references = [{"page": int(_source_page(p.get("page"))) if _source_page(p.get("page")) else None, "filename": p.get("filename", ""),
                          "source_id": p.get("source_id", ""),
                          "text": p.get("parent", p.get("child", ""))} for p in pages
                              if p.get("parent", p.get("child", ""))]
            references = []
            blocks = []
            for ref in all_references:
                location = f", Page {ref['page']}" if ref["page"] is not None else ""
                label = f"[Source: {ref['filename']}, {ref['source_id']}{location}]\n"
                low, high = 0, len(ref["text"])
                while low < high:
                    middle = (low + high + 1) // 2
                    candidate = "\n\n".join(blocks + [label + ref["text"][:middle]])
                    page_attribute = ",".join(map(str, sorted({p["page"] for p in references + [ref] if p["page"] is not None})))
                    if len(BaseWorkspace.sanitize_untrusted_text(candidate)) + len(page_attribute) <= 30000:
                        low = middle
                    else:
                        high = middle - 1
                excerpt = ref["text"][:low]
                if not excerpt:
                    break
                references.append({**ref, "text": excerpt})
                blocks.append(label + excerpt)
                if len(excerpt) < len(ref["text"]):
                    break
            context = "\n\n".join(blocks)
            full_scan = (page is None and bool(references or raw_text)
                         and (bool(references) or len(BaseWorkspace.sanitize_untrusted_text(raw_text or "")) <= 30000)
                         and len(references) == len(all_references)
                         and all(a["text"] == b["text"] for a, b in zip(references, all_references)))
            searched_pages = sorted({p["page"] for p in references if p["page"] is not None})
            search_meta = {
                "is_full_scan": full_scan,
                "searched_pages": searched_pages,
                "retrieval_status": "ambiguous" if page is not None and not references and not has_page_metadata else "no_match" if page is not None and not references else "matched"
            }
            return context or (raw_text or "" if page is None and not pages else ""), references, search_meta

        if chunks_json:
            try:
                chunks = json.loads(chunks_json)
            except Exception:
                chunks = []
        else:
            chunks = []

        filter_dict = {"page": int(page)} if page is not None else None

        scan_passages = {
            (c.get("parent") or c.get("child") or "",
             c.get("filename", ""), _source_page(c.get("page")), c.get("source_id", ""))
            for c in chunks
        }
        sizes = {}
        for text, filename, number, source_id in scan_passages:
            if page is not None and number != _source_page(page):
                continue
            size = len(BaseWorkspace.sanitize_untrusted_text(text or "")) + len(filename or "") + len(source_id or "") + LABEL_CHARS
            sizes[text] = sizes.get(text, 0) + size
        fits = sum(sizes.values()) <= WHOLE_FILE_CHARS

        full_scan_triggered = False
        dense_failed = False
        ambiguous_sources = False
        ranked_sources = {}
        if chunks and fits and page is None:
            full_scan_triggered = True
            fused_texts = list(dict.fromkeys(c.get("parent", c.get("child", "")) for c in chunks))
            dense_docs = []
        else:
            dense_docs = []
            if vector_service is not None:
                try:
                    raw_dense_docs = await vector_service.similarity_search(chat_id, question, k=config.top_k, filter=filter_dict)
                    if page is not None:
                        raw_dense_docs = [(doc, score) for doc, score in raw_dense_docs
                                          if _source_page(doc.metadata.get("page")) == _source_page(page)]
                    threshold = config.similarity_threshold
                    dense_docs = [(doc, score) for doc, score in raw_dense_docs
                                  if score >= threshold and (page is None or _source_page(doc.metadata.get("page")) == _source_page(page))]
                    if not dense_docs and raw_dense_docs:
                        dense_docs = raw_dense_docs[:config.top_k]
                except Exception as e:
                    dense_failed = True
                    logger.error("Vector search failed for chat %s (%s)", chat_id, type(e).__name__)

            if chunks:
                filtered_chunks = [c for c in chunks if _source_page(page) and _source_page(c.get("page")) == _source_page(page)] if page is not None else chunks
                child_texts = [c["child"] for c in filtered_chunks]
                if child_texts:
                    def _compute_bm25(texts: List[str], query: str, k: int) -> List[Tuple[str, float]]:
                        bm25 = SimpleBM25(list(dict.fromkeys(texts)) if strict_evidence else texts)
                        results = bm25.search(query, k=k)
                        return [(doc, score) for doc, score in results if score > 0.0]

                    sparse_child_results = await run_in_threadpool(_compute_bm25, child_texts, question, config.top_k)

                    sparse_source_results = []
                    for child_text, score in sparse_child_results:
                        matches = [c for c in filtered_chunks if c["child"] == child_text]
                        for match in matches:
                            identity = (match["parent"], str(match.get("filename") or ""),
                                        _source_page(match.get("page")), str(match.get("source_id") or ""))
                            if not any(existing == identity for existing, _ in sparse_source_results):
                                sparse_source_results.append((identity, score))
                else:
                    sparse_source_results = []
            else:
                sparse_source_results = []

            dense_source_results = []
            for doc, score in dense_docs:
                identity = (doc.page_content, str(doc.metadata.get("filename") or ""),
                            _source_page(doc.metadata.get("page")), str(doc.metadata.get("source_id") or ""))
                if not any(existing == identity for existing, _ in dense_source_results):
                    dense_source_results.append((identity, score))

            dense_weight = 0.5 if config.weight_override is None else config.weight_override
            sparse_weight = 1.0 - dense_weight

            fused_sources = reciprocal_rank_fusion(
                dense_results=dense_source_results,
                sparse_results=sparse_source_results,
                rrf_k=config.rrf_k,
                top_k=len(dense_source_results) + len(sparse_source_results),
                dense_weight=dense_weight,
                sparse_weight=sparse_weight
            )
            for text, filename, page_number, source_id in fused_sources:
                ranked_sources.setdefault(text, []).append((filename, page_number, source_id))
            found = list(ranked_sources)

            opening = None
            if config.enable_overview_fallback:
                scoped = [c for c in chunks if page is None or _source_page(c.get("page")) == _source_page(page)]
                passages = list(dict.fromkeys(c["parent"] for c in scoped))
                if not found and not dense_failed:
                    found = passages
                elif found and page is None and passages:
                    opening = passages[0]

            fused_texts = []
            room = SEARCH_CHARS - sizes.get(opening, 0)
            for text in found:
                size = 0 if text == opening else sizes.get(text, len(text) + LABEL_CHARS)
                if len(fused_texts) < config.top_k and (size <= room or not fused_texts):
                    fused_texts.append(text)
                    room -= size
            if opening and opening not in fused_texts:
                fused_texts.append(opening)

        citations = []
        formatted_context_blocks = []
        deferred_sources = []
        most_passages = len(scan_passages) if full_scan_triggered else max(config.top_k, len(fused_texts))

        def add_strict_passage(text, filename, page_num, source_id):
            passage_id = f"P{len(citations) + 1}"
            citations.append({"page": page_num, "filename": filename,
                              "source_id": source_id,
                              "text": text, "passage_id": passage_id})
            formatted_context_blocks.append(f"[Passage {passage_id}] [Source: {filename}, {source_id}, Page {page_num}]\n{text}")

        for text in fused_texts:
            page_num = None
            filename = ""
            if strict_evidence:
                local_matches = [c for c in chunks if c["parent"] == text
                                 and (page is None or c.get("page") == page)]
                dense_matches = [doc for doc, _ in dense_docs if doc.page_content == text]
                ordered_sources = []
                for filename_value, page_value, source_id in (
                    ranked_sources.get(text, [])
                    + [(doc.metadata.get("filename"), doc.metadata.get("page"), doc.metadata.get("source_id", "")) for doc in dense_matches]
                    + [(c.get("filename"), c.get("page"), c.get("source_id", "")) for c in local_matches]
                ):
                    try:
                        page_value = int(float(page_value))
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if not source_id:
                        same_location = [c for c in local_matches if c.get("filename") == filename_value
                                         and str(c.get("page")) == str(page_value)]
                        possible_ids = {str(c.get("source_id") or "") for c in same_location}
                        if possible_ids == {""} and len(same_location) > 1:
                            ambiguous_sources = True
                            continue
                        if len(possible_ids) > 1:
                            continue
                        if possible_ids:
                            source_id = possible_ids.pop()
                    source = (str(filename_value), page_value, str(source_id or ""))
                    if filename_value and page_value > 0 and source not in ordered_sources:
                        ordered_sources.append(source)
                if ordered_sources and len(citations) < most_passages:
                    filename_value, page_value, source_id = ordered_sources[0]
                    add_strict_passage(text, filename_value, page_value, source_id)
                    deferred_sources.extend((text, name, number, identity) for name, number, identity in ordered_sources[1:])
                continue
            dense_match = next(
                (doc for doc, _ in dense_docs if doc.page_content == text),
                None
            )
            if dense_match:
                page_num = dense_match.metadata.get("page")
                filename = dense_match.metadata.get("filename", "")
                source_id = dense_match.metadata.get("source_id", "")
            else:
                source_id = ""
                sparse_match = next(
                    (c for c in chunks if c["parent"] == text
                     and (page is None or c.get("page") == page)),
                    None
                )
                if sparse_match:
                    page_num = sparse_match.get("page")
                    filename = sparse_match.get("filename", "")
                    source_id = sparse_match.get("source_id", "")

            if ranked_sources.get(text):
                filename, page_num, source_id = ranked_sources[text][0]

            page_num = int(_source_page(page_num)) if _source_page(page_num) else None

            citation = {
                "page": page_num,
                "filename": filename,
                "source_id": source_id,
                "text": text
            }
            citations.append(citation)
            source_label = f"[Source: {filename or 'Document'}{f', Page {page_num}' if page_num is not None else ''}]"
            formatted_context_blocks.append(f"{source_label}\n{text}")
            for chunk in chunks:
                if page is not None and chunk.get("page") != page:
                    continue
                chunk_text = chunk.get("parent")
                if chunk_text != text or not chunk.get("source_id"):
                    continue
                other_page = _source_page(chunk.get("page"))
                other = {"page": int(other_page) if other_page else None, "filename": chunk.get("filename", ""),
                         "source_id": chunk["source_id"], "text": text}
                if any((c.get("source_id"), c.get("filename"), c.get("page"), c.get("text")) ==
                       (other["source_id"], other["filename"], other["page"], other["text"]) for c in citations):
                    continue
                citations.append(other)
                location = f", Page {other['page']}" if other["page"] is not None else ""
                formatted_context_blocks.append(f"[Source: {other['filename']}, {other['source_id']}{location}]\n{text}")

        for text, filename, page_num, source_id in deferred_sources:
            if len(citations) >= most_passages:
                break
            add_strict_passage(text, filename, page_num, source_id)

        unique_citations = []
        seen_cit_keys = set()
        for cit in citations:
            key = cit["passage_id"] if strict_evidence else (cit.get("source_id", ""), cit.get("filename", ""), cit.get("page"), cit.get("text"))
            if key not in seen_cit_keys:
                seen_cit_keys.add(key)
                unique_citations.append(cit)

        unique_citations.sort(key=lambda c: (c.get("filename", ""), c.get("page") or 0))

        context = "\n\n".join(formatted_context_blocks)

        sent = {(c["text"], c.get("filename") or "", _source_page(c.get("page")), c.get("source_id") or "") for c in unique_citations}
        all_sent = page is None and bool(sent) and all(
            (text, filename or "", number, source_id or "") in sent
            for text, filename, number, source_id in scan_passages if text and text.strip()
        )

        if all_sent:
            all_pages = sorted({int(value) for c in chunks if (value := _source_page(c.get("page")))}) if chunks else sorted({c["page"] for c in unique_citations if c.get("page") is not None})
            search_meta = {
                "is_full_scan": True,
                "searched_pages": all_pages,
            }
        else:
            searched_pages = sorted({cit["page"] for cit in unique_citations if cit.get("page") is not None})
            search_meta = {
                "is_full_scan": False,
                "searched_pages": searched_pages,
            }

        search_meta["retrieval_status"] = (
            "full_scan" if full_scan_triggered and unique_citations else "matched" if unique_citations else "ambiguous" if ambiguous_sources or (page is not None and any(not _source_page(c.get("page")) for c in chunks)) else "unavailable" if dense_failed else "no_match"
        )
        search_meta["limited_full_scan"] = bool(chunks) and page is None and not search_meta["is_full_scan"]
        return context, unique_citations, search_meta
