import fitz  # PyMuPDF
import numpy as np
import cv2
import logging
import zipfile
import io
import csv
import xml.etree.ElementTree as ET
from typing import Any
from datetime import datetime, date, time
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from langchain_text_splitters import RecursiveCharacterTextSplitter
from backend.app.config.settings import settings
from backend.app.config.workspace_registry import IngestionConfig

logger = logging.getLogger(__name__)

def process_doc_pages(doc) -> list[dict]:
    """Synchronous function to process PDF pages and run OCR fallback."""
    pages_data = []
    ocr = None
    ocr_pages_count = 0
    
    for idx, page in enumerate(doc):
        text = page.get_text()
        if text.strip():
            pages_data.append({"page": idx + 1, "text": text})
        else:
            ocr_pages_count += 1
            if ocr_pages_count > 10:
                raise HTTPException(
                    status_code=400,
                    detail="This scanned document exceeds the maximum limit of 10 pages for OCR processing."
                )
            if ocr is None:
                from rapidocr_onnxruntime import RapidOCR
                ocr = RapidOCR()
            zoom = 2
            mat = fitz.Matrix(zoom, zoom)
            try:
                pix = page.get_pixmap(matrix=mat)
                img_bytes = pix.tobytes("png")
                nparr = np.frombuffer(img_bytes, np.uint8)
                img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                result, _ = ocr(img)
                if result:
                    page_text = "\n".join([line[1] for line in result])
                    pages_data.append({"page": idx + 1, "text": page_text})
            except Exception as ocr_err:
                logger.error(f"Failed to OCR page {idx+1}: {ocr_err}")
    return pages_data

MAX_DECOMPRESSED_TOTAL_BYTES = 50 * 1024 * 1024       # 50 MB total uncompressed
MAX_DECOMPRESSED_FILE_BYTES = 20 * 1024 * 1024        # 20 MB max single uncompressed file inside zip
MAX_ZIP_COMPRESSION_RATIO = 100.0                      # Max compression ratio (100:1)
_XML_SCAN_CHUNK_SIZE = 64 * 1024                       # 64 KB streaming scan chunk
_XML_FORBIDDEN_SIGNATURES = (
    b"<!DOCTYPE",
    b"<!ENTITY",
    "<!DOCTYPE".encode("utf-16-le"),
    "<!DOCTYPE".encode("utf-16-be"),
    "<!ENTITY".encode("utf-16-le"),
    "<!ENTITY".encode("utf-16-be"),
)

def validate_zip_archive(content_bytes: bytes, file_type: str = "archive") -> None:
    """
    Validates zip archives (DOCX, PPTX, XLSX) against zip-bomb Denial of Service
    and XML DTD/entity expansion attacks:
    1. Total uncompressed size limit (50 MB)
    2. Single uncompressed file size limit (20 MB)
    3. Compression ratio threshold (>100:1)
    4. Disallowed <!DOCTYPE / <!ENTITY declarations in .xml/.rels entries
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as z:
            total_unpacked = 0
            compressed_size = len(content_bytes)
            for info in z.infolist():
                if info.file_size > MAX_DECOMPRESSED_FILE_BYTES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Single entry inside {file_type} exceeds maximum {MAX_DECOMPRESSED_FILE_BYTES // (1024 * 1024)} MB limit."
                    )
                total_unpacked += info.file_size
                if total_unpacked > MAX_DECOMPRESSED_TOTAL_BYTES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Decompressed {file_type} size exceeds the {MAX_DECOMPRESSED_TOTAL_BYTES // (1024 * 1024)} MB limit."
                    )
            if compressed_size > 0:
                ratio = total_unpacked / compressed_size
                if total_unpacked > 1 * 1024 * 1024 and ratio > MAX_ZIP_COMPRESSION_RATIO:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Compression ratio ({ratio:.1f}:1) for {file_type} exceeds safe threshold of {int(MAX_ZIP_COMPRESSION_RATIO)}:1 (possible zip bomb)."
                    )

            total_streamed = 0
            for info in z.infolist():
                if not info.filename.lower().endswith((".xml", ".rels")):
                    continue
                entry_streamed = 0
                tail = b""
                with z.open(info, "r") as entry:
                    while True:
                        chunk = entry.read(_XML_SCAN_CHUNK_SIZE)
                        if not chunk:
                            break
                        entry_streamed += len(chunk)
                        total_streamed += len(chunk)
                        if entry_streamed > MAX_DECOMPRESSED_FILE_BYTES or total_streamed > MAX_DECOMPRESSED_TOTAL_BYTES:
                            raise HTTPException(
                                status_code=400,
                                detail=f"Decompressed {file_type} size exceeds the {MAX_DECOMPRESSED_TOTAL_BYTES // (1024 * 1024)} MB limit."
                            )
                        combined = tail + chunk
                        for sig in _XML_FORBIDDEN_SIGNATURES:
                            if sig in combined:
                                raise HTTPException(
                                    status_code=400,
                                    detail="Disallowed XML entity declaration or DOCTYPE detected in Office document."
                                )
                        tail = combined[-17:]
    except HTTPException:
        raise
    except zipfile.BadZipFile:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid or corrupted {file_type} zip archive."
        )

def extract_docx_pages(content_bytes: bytes) -> list[dict]:
    validate_zip_archive(content_bytes, file_type="Word document")
    try:
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as docx:
            xml_content = docx.read('word/document.xml')
            root = ET.fromstring(xml_content)
            namespaces = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            text_runs = root.findall('.//w:t', namespaces)
            full_text = ' '.join([node.text for node in text_runs if node.text])
            
            # Segment text into page chunks (~2500 chars per page)
            pages = []
            chunk_size = 2500
            for idx in range(0, len(full_text), chunk_size):
                pages.append({
                    "page": (idx // chunk_size) + 1,
                    "text": full_text[idx:idx + chunk_size]
                })
            return pages
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"DOCX parser error: {e}")
        return [{"page": 1, "text": content_bytes.decode('utf-8', errors='ignore')[:3000]}]

def extract_pptx_pages(content_bytes: bytes) -> list[dict]:
    validate_zip_archive(content_bytes, file_type="PowerPoint presentation")
    try:
        pages = []
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as pptx:
            slide_files = sorted([f for f in pptx.namelist() if f.startswith('ppt/slides/slide')])
            for idx, slide_file in enumerate(slide_files):
                xml_content = pptx.read(slide_file)
                root = ET.fromstring(xml_content)
                namespaces = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}
                slide_text = " ".join([node.text for node in root.findall('.//a:t', namespaces) if node.text])
                pages.append({
                    "page": idx + 1,
                    "text": slide_text if slide_text.strip() else f"[Empty Slide {idx+1}]"
                })
        return pages
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"PPTX parser error: {e}")
        return [{"page": 1, "text": "[Error parsing slide deck]"}]

def normalize_and_dedup_headers(raw_headers: list[Any]) -> list[str]:
    headers = []
    seen = {}
    for idx, h in enumerate(raw_headers):
        val = str(h).strip().lstrip('\ufeff') if h is not None else ""
        if not val or val.lower().startswith("unnamed"):
            val = f"Column_{idx + 1}"
        count = seen.get(val.lower(), 0)
        seen[val.lower()] = count + 1
        if count > 0:
            val = f"{val}_{count + 1}"
        headers.append(val)
    return headers

def _extract_xlsx_internal(content_bytes: bytes) -> tuple[list[dict], list[dict], int]:
    if len(content_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds maximum 20 MB limit.")
    try:
        # Zip-bomb protection: verify decompressed stream size before openpyxl touches it
        validate_zip_archive(content_bytes, file_type="spreadsheet")

        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content_bytes), read_only=True, data_only=True)
        serialized_rows = []
        structured_rows = []
        MAX_TOTAL_ROWS = 50_000
        total_rows_read = 0
        total_file_rows = 0

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_iter = ws.iter_rows(values_only=True)
            try:
                raw_header_row = next(rows_iter)
            except StopIteration:
                continue

            if not raw_header_row or not any(raw_header_row):
                continue

            headers = normalize_and_dedup_headers(list(raw_header_row))
            sheet_prefix = f"[{sheet_name} - Row " if len(wb.sheetnames) > 1 else "[Row "

            for row_idx, row in enumerate(rows_iter, start=2):
                if not any(v is not None for v in row):
                    continue
                total_file_rows += 1
                if total_rows_read >= MAX_TOTAL_ROWS:
                    break
                cell_strs = []
                row_dict = {"_row_num": row_idx}
                for h_idx, h in enumerate(headers):
                    if h_idx < len(row):
                        v = row[h_idx]
                        if v is not None:
                            if isinstance(v, (datetime, date)):
                                if hasattr(v, "time") and v.time() == time.min:
                                    str_val = v.strftime("%Y-%m-%d")
                                elif isinstance(v, date) and not isinstance(v, datetime):
                                    str_val = v.isoformat()
                                else:
                                    str_val = v.isoformat()
                            elif hasattr(v, "isoformat"):
                                str_val = v.isoformat()
                            elif isinstance(v, float) and v.is_integer():
                                str_val = str(int(v))
                            else:
                                str_val = str(v).strip()
                            if str_val:
                                cell_strs.append(f"{h}: {str_val}")
                            row_dict[h] = str_val
                        else:
                            row_dict[h] = None
                    else:
                        row_dict[h] = None
                if cell_strs:
                    serialized_rows.append(f"{sheet_prefix}{row_idx}] " + " | ".join(cell_strs))
                else:
                    serialized_rows.append(f"{sheet_prefix}{row_idx}] [Empty Row]")
                structured_rows.append(row_dict)
                total_rows_read += 1

        wb.close()

        if not serialized_rows:
            return [{"page": 1, "text": "[Empty spreadsheet]"}], [], 0

        pages = []
        rows_per_page = 30
        for p_idx in range(0, len(serialized_rows), rows_per_page):
            chunk = serialized_rows[p_idx:p_idx + rows_per_page]
            pages.append({
                "page": (p_idx // rows_per_page) + 1,
                "text": "\n".join(chunk)
            })
        return pages, structured_rows, total_file_rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"XLSX parser error: {e}")
        return [{"page": 1, "text": f"[Error parsing spreadsheet rows: {e}]"}], [], 0

def extract_xlsx_pages(content_bytes: bytes) -> list[dict]:
    pages, _, _ = _extract_xlsx_internal(content_bytes)
    return pages

def _extract_csv_internal(content_bytes: bytes) -> tuple[list[dict], list[dict], int]:
    if len(content_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds maximum 20 MB limit.")
    try:
        try:
            text = content_bytes.decode('utf-8-sig')
        except UnicodeDecodeError:
            try:
                text = content_bytes.decode('utf-8')
            except UnicodeDecodeError:
                text = content_bytes.decode('latin-1', errors='ignore')
        if text.startswith('\ufeff'):
            text = text[1:]

        sample = text[:8192]
        delimiter = ','
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=[',', ';', '\t', '|'])
            delimiter = dialect.delimiter
        except Exception:
            for d in [',', ';', '\t', '|']:
                if d in sample:
                    delimiter = d
                    break

        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        raw_rows = []
        for row in reader:
            if any(cell.strip() for cell in row):
                raw_rows.append(row)

        if not raw_rows:
            return [{"page": 1, "text": "[Empty CSV document]"}], [], 0

        raw_headers = raw_rows[0]
        headers = normalize_and_dedup_headers(raw_headers)
        data_rows = raw_rows[1:]
        total_file_rows = len(data_rows)

        # Handle 1-row CSV gracefully
        if not data_rows:
            return [{"page": 1, "text": f"[Row 1] " + " | ".join(headers)}], [], 0

        MAX_ROWS = 50_000
        ingested_rows = data_rows[:MAX_ROWS] if len(data_rows) > MAX_ROWS else data_rows

        serialized_rows = []
        structured_rows = []
        for idx, row in enumerate(ingested_rows):
            excel_row_num = idx + 2
            cell_strs = []
            row_dict = {"_row_num": excel_row_num}
            for h_idx, h in enumerate(headers):
                cell_val = row[h_idx].strip() if h_idx < len(row) else ""
                if cell_val != "":
                    cell_strs.append(f"{h}: {cell_val}")
                    row_dict[h] = cell_val
                else:
                    row_dict[h] = None
            if cell_strs:
                serialized_rows.append(f"[Row {excel_row_num}] " + " | ".join(cell_strs))
            else:
                serialized_rows.append(f"[Row {excel_row_num}] [Empty Row]")
            structured_rows.append(row_dict)

        pages = []
        rows_per_page = 30
        for p_idx in range(0, len(serialized_rows), rows_per_page):
            chunk = serialized_rows[p_idx:p_idx + rows_per_page]
            pages.append({
                "page": (p_idx // rows_per_page) + 1,
                "text": "\n".join(chunk)
            })
        return pages if pages else [{"page": 1, "text": "[Empty CSV document]"}], structured_rows, total_file_rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"CSV parser error: {e}")
        return [{"page": 1, "text": f"[Error parsing CSV: {e}]"}], [], 0

def extract_csv_pages(content_bytes: bytes) -> list[dict]:
    pages, _, _ = _extract_csv_internal(content_bytes)
    return pages

def extract_txt_pages(content_bytes: bytes) -> list[dict]:
    try:
        full_text = content_bytes.decode('utf-8', errors='ignore')
        pages = []
        chunk_size = 2500
        for idx in range(0, len(full_text), chunk_size):
            pages.append({
                "page": (idx // chunk_size) + 1,
                "text": full_text[idx:idx + chunk_size]
            })
        return pages
    except Exception as e:
        logger.error(f"Text decoding failed: {e}")
        return [{"page": 1, "text": ""}]

async def extract_file_text(files: list[tuple[str, bytes]]) -> list[dict]:
    """Universal text parser routing ingestion based on file extension from (filename, bytes) tuples."""
    all_pages = []
    
    for item in files:
        if not isinstance(item, tuple) or len(item) != 2:
            logger.warning(f"Skipping malformed file payload: {item}")
            continue

        raw_filename, file_bytes = item
        filename = (raw_filename or "unnamed_document.txt").strip().lower()
        display_name = raw_filename or "unnamed_document.txt"
        
        logger.info(f"Ingesting file: {filename}, size: {len(file_bytes)} bytes")
        
        pages_data = []
        try:
            # Route depending on formats
            if filename.endswith(".pdf"):
                try:
                    doc = fitz.open(stream=file_bytes, filetype="pdf")
                    page_count = len(doc)
                    if page_count > 100:
                        doc.close()
                        logger.warning(f"PDF {filename} exceeds 100 page limit. Skipping.")
                        continue
                    pages_data = await run_in_threadpool(process_doc_pages, doc)
                    doc.close()
                except Exception as pdf_err:
                    logger.error(f"Failed to parse PDF {filename}: {pdf_err}")
                    continue
            elif filename.endswith(".docx"):
                pages_data = await run_in_threadpool(extract_docx_pages, file_bytes)
            elif filename.endswith(".pptx"):
                pages_data = await run_in_threadpool(extract_pptx_pages, file_bytes)
            elif filename.endswith(".xlsx"):
                pages_data = await run_in_threadpool(extract_xlsx_pages, file_bytes)
            elif filename.endswith(".csv"):
                pages_data = await run_in_threadpool(extract_csv_pages, file_bytes)
            else:
                # Fallback for plain text, markdown, json, extensionless, etc.
                pages_data = await run_in_threadpool(extract_txt_pages, file_bytes)
                
            for p in pages_data:
                p["filename"] = display_name
            all_pages.extend(pages_data)
        except Exception as file_err:
            logger.error(f"Unexpected error processing {filename}: {file_err}")
            continue
            
    return all_pages

async def extract_spreadsheet_payload(files: list[tuple[str, bytes]]) -> tuple[list[dict], list[dict], int]:
    """
    Extracts serialized RAG pages, structured row records, and total row count
    specifically for spreadsheet analytics.
    """
    all_pages = []
    all_structured_rows = []
    total_rows = 0

    for item in files:
        if not isinstance(item, tuple) or len(item) != 2:
            logger.warning(f"Skipping malformed file payload: {item}")
            continue

        raw_filename, file_bytes = item
        filename = (raw_filename or "unnamed_spreadsheet.csv").strip().lower()
        display_name = raw_filename or "unnamed_spreadsheet.csv"

        logger.info(f"Ingesting spreadsheet payload: {filename}, size: {len(file_bytes)} bytes")

        try:
            if filename.endswith(".xlsx"):
                pages, rows, count = await run_in_threadpool(_extract_xlsx_internal, file_bytes)
            elif filename.endswith(".csv"):
                pages, rows, count = await run_in_threadpool(_extract_csv_internal, file_bytes)
            else:
                pages = await run_in_threadpool(extract_txt_pages, file_bytes)
                rows = []
                count = 0

            for p in pages:
                p["filename"] = display_name
            all_pages.extend(pages)
            all_structured_rows.extend(rows)
            total_rows += count
        except Exception as sheet_err:
            logger.error(f"Error parsing spreadsheet {filename}: {sheet_err}")
            raise sheet_err

    return all_pages, all_structured_rows, total_rows

def extract_topic_header(text: str) -> str:
    import re
    # Match date patterns (e.g. 1/23/2026 26) inside strings to strip them out
    date_slide_pattern = re.compile(r'\b\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}(\s+\d+)?\b')
    
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    if not lines:
        return "Concept Node"
        
    # Match strings that consist entirely of metadata like page numbers, dates, times or separator lines
    metadata_pattern = re.compile(
        r'^(\d{1,4}[/\-.]\d{1,4}[/\-.]\d{2,4}(\s+\d+)?|'
        r'\d{1,2}:\d{2}(\s*[aApP][mM])?|'
        r'page\s*\d+|'
        r'\d+|'
        r'slide\s*\d+|'
        r'[.\-\s_#*]+)$',
        re.IGNORECASE
    )
    
    clean_candidates = []
    for line in lines:
        cleaned_line = date_slide_pattern.sub('', line).strip()
        if metadata_pattern.match(line) or not cleaned_line or len(cleaned_line) < 3:
            continue
        # Skip orphaned mid-sentence fragments starting with a lowercase character
        if cleaned_line[0].islower():
            continue
        clean_candidates.append(cleaned_line)
        
    # Look for strong heading candidates first (e.g. "2. TERM", "Section 4", or ALL-CAPS titles)
    topic_line = None
    for cand in clean_candidates:
        if re.match(r'^\d+(\.\d+)*\s+[A-Z]', cand) or (cand.isupper() and len(cand) < 60):
            topic_line = cand
            break
        if len(cand) <= 60 and not cand.endswith('.'):
            topic_line = cand
            break
            
    if not topic_line and clean_candidates:
        topic_line = clean_candidates[0]
        
    if not topic_line:
        for line in lines:
            cleaned = date_slide_pattern.sub('', line).strip()
            if cleaned and not metadata_pattern.match(line):
                if cleaned[0].islower():
                    topic_line = "Reference Excerpt"
                else:
                    topic_line = cleaned
                break
                
    if not topic_line:
        return "Concept Node"
        
    # Collapse consecutive spaces
    topic_line = re.sub(r'\s+', ' ', topic_line).strip()
    
    if len(topic_line) > 60:
        return topic_line[:57] + "..."
    return topic_line

def split_parent_child_by_page(pages: list[dict], config: IngestionConfig = None) -> list[dict]:
    p_size = config.parent_chunk_size if config else settings.parent_chunk_size
    p_overlap = config.parent_chunk_overlap if config else settings.parent_chunk_overlap
    c_size = config.child_chunk_size if config else settings.child_chunk_size
    c_overlap = config.child_chunk_overlap if config else settings.child_chunk_overlap

    sentence_separators = ["\n\n", "\n", ". ", "? ", "! ", " ", ""]
    parent_splitter = RecursiveCharacterTextSplitter(
        chunk_size=p_size,
        chunk_overlap=p_overlap,
        separators=sentence_separators,
        keep_separator="end",
    )
    child_splitter = RecursiveCharacterTextSplitter(
        chunk_size=c_size,
        chunk_overlap=c_overlap,
        separators=sentence_separators,
        keep_separator="end",
    )
    chunk_mappings = []
    for page_data in pages:
        page_num = page_data["page"]
        page_text = page_data["text"]
        parent_chunks = parent_splitter.split_text(page_text)
        for parent_chunk in parent_chunks:
            child_chunks = child_splitter.split_text(parent_chunk)
            for child_chunk in child_chunks:
                chunk_mappings.append({
                    "child": child_chunk,
                    "parent": parent_chunk,
                    "page": page_num,
                    "filename": page_data.get("filename", "")
                })
    return chunk_mappings
