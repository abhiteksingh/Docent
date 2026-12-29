import fitz
import re
import numpy as np
import logging
import zipfile
import io
import os
import csv
import posixpath
import xml.etree.ElementTree as ET
from typing import Any
from datetime import datetime, date, time
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from langchain_text_splitters import RecursiveCharacterTextSplitter
from backend.app.config.workspace_registry import IngestionConfig

logger = logging.getLogger(__name__)

_SPECIAL_SPACES = dict.fromkeys([0xA0, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000], " ")

class DocumentExtractionError(Exception):
    pass

class FileProblem(DocumentExtractionError):
    pass

class UploadRefused(HTTPException):
    pass

def shown_name(filename: str) -> str:
    return f"“{os.path.basename(filename)[:120]}”"

def unreadable_file(filename: str) -> str:
    return f"{shown_name(filename)} couldn't be read. Try saving a fresh copy."


def process_doc_pages(doc, warnings=None) -> list[dict]:
    pages_data = []
    skipped = []

    for idx, page in enumerate(doc):
        text = page.get_text().replace("\u00ad", "-")
        if text.strip():
            pages_data.append({"page": idx + 1, "text": text})
            if warnings is not None and page.get_image_info():
                warnings.append(f"Page {idx + 1}: pictures weren't read, so any text in them is missing.")
        else:
            pix = page.get_pixmap()
            pixels = np.frombuffer(pix.samples, np.uint8).reshape(-1, pix.n)
            if (pixels != pixels[0]).any():
                skipped.append(f"Page {idx + 1}: no text was found. It may be a scan or a picture.")
    if skipped and not pages_data:
        raise FileProblem("has no text Docent can read. If it's a scan, try a PDF where you can select the text.")
    if warnings is not None:
        warnings.extend(skipped)
    return pages_data

MAX_DECOMPRESSED_TOTAL_BYTES = 50 * 1024 * 1024
MAX_DECOMPRESSED_FILE_BYTES = 20 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100.0
_XML_SCAN_CHUNK_SIZE = 64 * 1024
_XML_FORBIDDEN_SIGNATURES = (
    b"<!DOCTYPE",
    b"<!ENTITY",
    "<!DOCTYPE".encode("utf-16-le"),
    "<!DOCTYPE".encode("utf-16-be"),
    "<!ENTITY".encode("utf-16-le"),
    "<!ENTITY".encode("utf-16-be"),
)

def damaged_file(name: str, kind: str) -> UploadRefused:
    return UploadRefused(400, f"{name} isn't a working {kind} file. Try saving a fresh copy.")

def validate_zip_archive(content_bytes: bytes, file_type: str = "This file", kind: str = "Office") -> None:
    too_much_data = UploadRefused(400, f"{file_type} holds too much data. Try splitting it.")
    damaged = damaged_file(file_type, kind)
    try:
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as z:
            total_unpacked = 0
            compressed_size = len(content_bytes)
            for info in z.infolist():
                if info.file_size > MAX_DECOMPRESSED_FILE_BYTES:
                    raise too_much_data
                total_unpacked += info.file_size
                if total_unpacked > MAX_DECOMPRESSED_TOTAL_BYTES:
                    raise too_much_data
            if compressed_size > 0:
                ratio = total_unpacked / compressed_size
                if total_unpacked > 1 * 1024 * 1024 and ratio > MAX_ZIP_COMPRESSION_RATIO:
                    raise UploadRefused(400, f"{file_type} can't be opened safely. Try saving a fresh copy.")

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
                            raise too_much_data
                        combined = tail + chunk
                        for sig in _XML_FORBIDDEN_SIGNATURES:
                            if sig in combined:
                                raise damaged
                        tail = combined[-17:]
    except HTTPException:
        raise
    except zipfile.BadZipFile:
        raise damaged from None

def extract_docx_pages(content_bytes: bytes, warnings=None) -> list[dict]:
    validate_zip_archive(content_bytes, file_type="Word document")
    try:
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as docx:
            xml_content = docx.read('word/document.xml')
            root = ET.fromstring(xml_content)
            mc_ns = 'http://schemas.openxmlformats.org/markup-compatibility/2006'
            has_alternatives = False
            for alternate in root.iter(f'{{{mc_ns}}}AlternateContent'):
                branches = list(alternate)
                has_alternatives = True
                word_text = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'
                selected = next((branch for branch in branches if branch.tag == f'{{{mc_ns}}}Choice' and any(node.text and node.text.strip() for node in branch.iter(word_text))), None)
                if selected is None:
                    selected = next((branch for branch in branches if branch.tag == f'{{{mc_ns}}}Fallback'), None)
                if selected is None and branches:
                    selected = branches[0]
                for branch in branches:
                    if branch is not selected:
                        alternate.remove(branch)
            namespaces = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            word_ns = namespaces['w']
            paragraph_tag = f'{{{word_ns}}}p'
            text_tag = f'{{{word_ns}}}t'
            tab_tag = f'{{{word_ns}}}tab'
            break_tags = {f'{{{word_ns}}}br', f'{{{word_ns}}}cr'}
            property_tags = {f'{{{word_ns}}}pPr', f'{{{word_ns}}}rPr'}

            def paragraph_text(node):
                parts = []
                for child in node:
                    if child.tag == paragraph_tag or child.tag in property_tags:
                        continue
                    if child.tag == text_tag:
                        parts.append(child.text or '')
                    elif child.tag == tab_tag:
                        parts.append('\t')
                    elif child.tag in break_tags:
                        parts.append('\n')
                    else:
                        parts.append(paragraph_text(child))
                return ''.join(parts)

            full_text = '\n'.join(paragraph_text(p) for p in root.iter(paragraph_tag))
            if warnings is not None:
                if has_alternatives:
                    warnings.append('Some text boxes or shapes may not have been read.')
                if any(n.startswith('word/media/') for n in docx.namelist()) or root.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip') or root.findall('.//{urn:schemas-microsoft-com:vml}imagedata'):
                    warnings.append("Pictures weren't read, so any text in them is missing.")
                if any(n.startswith(('word/header', 'word/footer')) and n.endswith('.xml') for n in docx.namelist()):
                    warnings.append("Headers and footers weren't read.")
                for part, label in (('footnotes', 'Footnotes'), ('endnotes', 'Endnotes'), ('comments', 'Comments')):
                    if f'word/{part}.xml' in docx.namelist() and any(node.text and node.text.strip() for node in ET.fromstring(docx.read(f'word/{part}.xml')).iter(text_tag)):
                        warnings.append(f"{label} weren't read.")

            return _text_sections(full_text)
    except HTTPException:
        raise
    except Exception as e:
        logger.error("DOCX parser error (%s)", type(e).__name__)
        raise DocumentExtractionError("Invalid Word document") from e

def _text_sections(text: str) -> list[dict]:
    sections = re.findall(r"(?s).{1,2500}(?:(?<=\n)|\Z)|.{1,2500}(?<=\s)|.{1,2500}", text)
    return [{"page": number, "text": section} for number, section in enumerate(sections, 1)]

def extract_pptx_pages(content_bytes: bytes, warnings=None) -> list[dict]:
    validate_zip_archive(content_bytes, file_type="PowerPoint presentation")
    try:
        pages = []
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as pptx:
            if warnings is not None:
                if any(name.startswith('ppt/notesSlides/notesSlide') and name.endswith('.xml') for name in pptx.namelist()):
                    warnings.append("Speaker notes weren't read.")
                if any(name.startswith('ppt/charts/chart') and name.endswith('.xml') for name in pptx.namelist()):
                    warnings.append('Charts may not have been read.')
            presentation = ET.fromstring(pptx.read('ppt/presentation.xml'))
            rels = ET.fromstring(pptx.read('ppt/_rels/presentation.xml.rels'))
            rel_ns = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
            pres_ns = 'http://schemas.openxmlformats.org/presentationml/2006/main'
            targets = {r.get('Id'): r.get('Target') for r in rels if r.get('Type', '').endswith('/slide') and r.get('TargetMode') != 'External'}
            slide_files = []
            for slide in presentation.findall(f'./{{{pres_ns}}}sldIdLst/{{{pres_ns}}}sldId'):
                target = targets.get(slide.get(f'{{{rel_ns}}}id'))
                if not target:
                    raise DocumentExtractionError('Missing slide relationship')
                path = posixpath.normpath(posixpath.join('ppt', target.lstrip('/'))) if not target.startswith('/') else posixpath.normpath(target.lstrip('/'))
                if not path.startswith('ppt/slides/') or path not in pptx.namelist():
                    raise DocumentExtractionError('Invalid slide relationship')
                slide_files.append(path)
            for idx, slide_file in enumerate(slide_files):
                xml_content = pptx.read(slide_file)
                root = ET.fromstring(xml_content)
                namespaces = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main'}
                slide_text = " ".join([node.text for node in root.findall('.//a:t', namespaces) if node.text])
                if not slide_text.strip() and warnings is not None:
                    warnings.append(f"Slide {idx + 1}: no text was found.")
                if warnings is not None and (root.findall('.//{http://schemas.openxmlformats.org/presentationml/2006/main}pic') or root.findall('.//{http://schemas.openxmlformats.org/drawingml/2006/main}blip')):
                    warnings.append(f"Slide {idx + 1}: pictures weren't read, so any text in them is missing.")
                pages.append({
                    "page": idx + 1,
                    "text": slide_text
                })
        return pages
    except HTTPException:
        raise
    except Exception as e:
        logger.error("PPTX parser error (%s)", type(e).__name__)
        raise DocumentExtractionError("Invalid presentation") from e

def normalize_and_dedup_headers(raw_headers: list[Any]) -> list[str]:
    headers = []
    seen = {'_row_num'}
    next_suffix = {}
    for idx, h in enumerate(raw_headers):
        val = str(h).strip().lstrip('\ufeff') if h is not None else ""
        if not val or val.lower().startswith("unnamed"):
            val = f"Column_{idx + 1}"
        candidate = val
        suffix = next_suffix.get(val.lower(), 2)
        while candidate.lower() in seen:
            candidate = f"{val}_{suffix}"
            suffix += 1
        next_suffix[val.lower()] = suffix
        seen.add(candidate.lower())
        headers.append(candidate)
    return headers

def _inspect_xlsx_cells(wb, ws) -> tuple[int, int, int, int]:
    cell_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}c'
    row_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row'
    value_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v'
    formula_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}f'
    inline_string_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}is'
    text_tag = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t'
    count = 0
    max_row = 0
    max_column = 0
    populated_rows = 0
    row_has_data = False
    row_number = 0
    previous_column = 0

    with wb._archive.open(ws._worksheet_path) as source:
        events = ET.iterparse(source, events=('start', 'end'))
        _, root = next(events)
        for event, element in events:
            if event == 'start' and element.tag == row_tag:
                row_has_data = False
                row_number = int(element.get('r', row_number + 1))
                previous_column = 0
                continue
            if event != 'end':
                continue
            if element.tag == cell_tag:
                reference = element.get('r', '')
                column = 0
                index = 0
                while index < len(reference) and reference[index].isalpha():
                    column = column * 26 + ord(reference[index].upper()) - ord('A') + 1
                    index += 1
                row = reference[index:]
                if not reference:
                    column = previous_column + 1
                    row = str(row_number)
                previous_column = column
                has_value = (element.find(value_tag) is not None and element.find(value_tag).text is not None)
                has_formula = element.find(formula_tag) is not None
                inline_string = element.find(inline_string_tag)
                has_inline_text = inline_string is not None and any(node.text for node in inline_string.iter(text_tag))
                if has_value or has_formula or has_inline_text:
                    row_has_data = True
                    if row.isdigit() and column:
                        cell_row = int(row)
                        max_row = max(max_row, cell_row)
                        max_column = max(max_column, column)
                        if ws.max_row is not None and ws.max_column is not None and (cell_row > ws.max_row or column > ws.max_column):
                            count += 1
                element.clear()
            elif element.tag == row_tag:
                if row_has_data:
                    populated_rows += 1
                row_has_data = False
                root.clear()
    return count, max_row, max_column, populated_rows

def _extract_xlsx_internal(content_bytes: bytes, warnings=None, row_limits=None, table_sources=None) -> tuple[list[dict], list[dict], int]:
    if len(content_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds maximum 20 MB limit.")
    wb = None
    formula_wb = None
    try:
        validate_zip_archive(content_bytes, file_type="spreadsheet")

        if warnings is not None:
            with zipfile.ZipFile(io.BytesIO(content_bytes)) as archive:
                if any(name.startswith('xl/media/') and not name.endswith('/') for name in archive.namelist()):
                    warnings.append("Pictures weren't read, so any text in them is missing.")

        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content_bytes), read_only=True, data_only=True)
        formula_wb = openpyxl.load_workbook(io.BytesIO(content_bytes), read_only=True, data_only=False)
        serialized_rows = []
        structured_rows = []
        MAX_TOTAL_ROWS = 50_000
        MAX_SHEET_ITERATION_ROWS = 100_000
        MAX_SHEET_ITERATION_CELLS = 1_000_000
        total_rows_read = 0
        total_file_rows = 0
        iteration_cells = 0

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            outside_dimension_cells, actual_max_row, actual_max_column, populated_rows = _inspect_xlsx_cells(wb, ws)
            if not actual_max_row or not actual_max_column:
                if warnings is not None:
                    warnings.append(f"Sheet {sheet_name}: no rows were found.")
                continue

            max_row = actual_max_row
            sheet_cells = max_row * actual_max_column
            if max_row > MAX_SHEET_ITERATION_ROWS or iteration_cells + sheet_cells > MAX_SHEET_ITERATION_CELLS:
                if warnings is not None:
                    if outside_dimension_cells:
                        warnings.append(f"Sheet {sheet_name}: cells not read because they are outside the sheet's saved area: {outside_dimension_cells}. Saving the file again in Excel may fix this.")
                    warnings.append(f"Sheet {sheet_name}: this sheet is too big, so it wasn't read.")
                continue
            iteration_cells += sheet_cells

            rows_iter = ws.iter_rows(max_row=max_row, max_col=actual_max_column, values_only=True)
            formula_rows = formula_wb[sheet_name].iter_rows(max_row=max_row, max_col=actual_max_column)
            formula_header = next(formula_rows, ())
            uncached_formulas = 0
            try:
                raw_header_row = next(rows_iter)
            except StopIteration:
                if warnings is not None:
                    warnings.append(f"Sheet {sheet_name}: no rows were found.")
                continue

            uncached_formulas += sum(1 for i, cell in enumerate(formula_header) if cell.data_type == 'f' and (i >= len(raw_header_row) or raw_header_row[i] is None))

            if not raw_header_row or not any(value is not None and str(value).strip() for value in raw_header_row):
                if warnings is not None:
                    warnings.append(f"Sheet {sheet_name}: nothing was read because the first row has no column names. Add them and upload again.")
                    if outside_dimension_cells:
                        warnings.append(f"Sheet {sheet_name}: cells not read because they are outside the sheet's saved area: {outside_dimension_cells}. Saving the file again in Excel may fix this.")
                    if uncached_formulas:
                        warnings.append(f"Sheet {sheet_name}: formulas not read because they have no saved result: {uncached_formulas}. Open the file in Excel, save it and upload it again.")
                continue

            headers = normalize_and_dedup_headers(list(raw_header_row))
            total_file_rows += max(0, populated_rows - 1)
            sheet_prefix = f"[{sheet_name} - Row " if len(wb.sheetnames) > 1 else "[Row "
            sheet_start = total_rows_read
            capped = False

            for row_idx, row in enumerate(rows_iter, start=2):
                formula_row = next(formula_rows, ())
                uncached_formulas += sum(1 for i, cell in enumerate(formula_row) if cell.data_type == 'f' and (i >= len(row) or row[i] is None))
                if not any(v is not None for v in row):
                    continue
                if total_rows_read >= MAX_TOTAL_ROWS:
                    capped = True
                    if row_limits is not None:
                        row_limits['is_capped'] = True
                    continue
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

            if table_sources is not None and total_rows_read > sheet_start:
                table_sources.append({'sheet': sheet_name, 'start': sheet_start, 'end': total_rows_read})
            if total_rows_read == sheet_start and warnings is not None:
                warnings.append(f"Sheet {sheet_name}: no rows were found.")
            if capped and warnings is not None:
                warnings.append(f"Sheet {sheet_name}: only the first 50,000 rows were read.")
            if uncached_formulas and warnings is not None:
                warnings.append(f"Sheet {sheet_name}: formulas not read because they have no saved result: {uncached_formulas}. Open the file in Excel, save it and upload it again.")

        if not serialized_rows:
            return [], [], 0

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
        logger.error("XLSX parser error (%s)", type(e).__name__)
        raise DocumentExtractionError("Invalid spreadsheet") from e
    finally:
        if formula_wb is not None:
            formula_wb.close()
        if wb is not None:
            wb.close()

def extract_xlsx_pages(content_bytes: bytes, warnings=None) -> list[dict]:
    pages, _, _ = _extract_xlsx_internal(content_bytes, warnings)
    return pages

def decode_text(content_bytes: bytes) -> str:
    return content_bytes.decode('utf-16' if content_bytes.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')

def _extract_csv_internal(content_bytes: bytes, warnings=None, row_limits=None) -> tuple[list[dict], list[dict], int]:
    if len(content_bytes) > 20 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds maximum 20 MB limit.")
    try:
        text = decode_text(content_bytes)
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
        row_number = 0
        while True:
            try:
                row = next(reader)
            except StopIteration:
                break
            row_number += 1
            if any(cell.strip() for cell in row):
                raw_rows.append((row_number, row))

        if not raw_rows:
            return [], [], 0

        raw_headers = raw_rows[0][1]
        headers = normalize_and_dedup_headers(raw_headers)
        data_rows = raw_rows[1:]
        total_file_rows = len(data_rows)
        if row_limits is not None and total_file_rows > 50_000:
            row_limits['is_capped'] = True
        if warnings is not None and any(len(row) > len(headers) for _, row in data_rows):
            warnings.append("Some rows are longer than the header row, so their extra cells weren't read.")
        if warnings is not None and total_file_rows > 50_000:
            warnings.append('Only the first 50,000 rows were read.')

        if not data_rows:
            return [{"page": 1, "text": f"[Row {raw_rows[0][0]}] " + " | ".join(headers)}], [], 0

        MAX_ROWS = 50_000
        ingested_rows = data_rows[:MAX_ROWS] if len(data_rows) > MAX_ROWS else data_rows

        serialized_rows = []
        structured_rows = []
        for excel_row_num, row in ingested_rows:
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
        return pages, structured_rows, total_file_rows
    except HTTPException:
        raise
    except Exception as e:
        logger.error("CSV parser error (%s)", type(e).__name__)
        raise DocumentExtractionError("Invalid CSV") from e

def extract_csv_pages(content_bytes: bytes, warnings=None) -> list[dict]:
    pages, _, _ = _extract_csv_internal(content_bytes, warnings)
    return pages

def extract_txt_pages(content_bytes: bytes) -> list[dict]:
    try:
        full_text = decode_text(content_bytes)
        return _text_sections(full_text)
    except Exception as e:
        logger.error("Text decoding failed (%s)", type(e).__name__)
        return [{"page": 1, "text": ""}]

async def extract_file_text(files: list[tuple[str, bytes]], warnings=None) -> list[dict]:
    all_pages = []

    for file_index, item in enumerate(files, start=1):
        if not isinstance(item, tuple) or len(item) != 2:
            raise DocumentExtractionError(f"File {file_index} couldn't be read.")

        raw_filename, file_bytes = item
        filename = (raw_filename or "unnamed_document.txt").strip().lower()
        display_name = raw_filename or "unnamed_document.txt"

        logger.info("Ingesting file (%s bytes)", len(file_bytes))

        pages_data = []
        file_warnings = []
        try:
            if filename.endswith(".pdf"):
                try:
                    doc = fitz.open(stream=file_bytes, filetype="pdf")
                    try:
                        page_count = len(doc)
                        if page_count > 100:
                            logger.warning("Skipping PDF over the 100-page limit (%s pages)", page_count)
                            raise DocumentExtractionError("PDF exceeds page limit")
                        pages_data = await run_in_threadpool(process_doc_pages, doc, file_warnings)
                    finally:
                        doc.close()
                except FileProblem:
                    raise
                except Exception as pdf_err:
                    logger.error("Failed to parse PDF (%s)", type(pdf_err).__name__)
                    raise DocumentExtractionError("PDF extraction failed") from pdf_err
            elif filename.endswith(".docx"):
                pages_data = await run_in_threadpool(extract_docx_pages, file_bytes, file_warnings)
            elif filename.endswith(".pptx"):
                pages_data = await run_in_threadpool(extract_pptx_pages, file_bytes, file_warnings)
            elif filename.endswith(".xlsx"):
                pages_data = await run_in_threadpool(extract_xlsx_pages, file_bytes, file_warnings)
            elif filename.endswith(".csv"):
                pages_data = await run_in_threadpool(extract_csv_pages, file_bytes, file_warnings)
            else:
                pages_data = await run_in_threadpool(extract_txt_pages, file_bytes)

            if not pages_data or not any(p.get("text", "").strip() for p in pages_data):
                raise FileProblem("has no readable text.")
            if warnings is not None:
                warnings.extend(f"File {file_index} ({display_name[:120]}): {item}" for item in file_warnings)
            for p in pages_data:
                p["text"] = p["text"].translate(_SPECIAL_SPACES)
                p["filename"] = display_name
                p["source_id"] = f"file-{file_index}"
            all_pages.extend(pages_data)
        except FileProblem as file_err:
            raise DocumentExtractionError(f"{shown_name(display_name)} {file_err}") from file_err
        except Exception as file_err:
            logger.error("Unexpected error processing document (%s)", type(file_err).__name__)
            raise DocumentExtractionError(unreadable_file(display_name)) from file_err

    return all_pages

async def extract_spreadsheet_payload(files: list[tuple[str, bytes]], warnings=None, row_limits=None, table_sources=None) -> tuple[list[dict], list[dict], int]:
    all_pages = []
    all_structured_rows = []
    total_rows = 0

    for file_index, item in enumerate(files, start=1):
        if not isinstance(item, tuple) or len(item) != 2:
            raise DocumentExtractionError(f"File {file_index} couldn't be read.")

        raw_filename, file_bytes = item
        filename = (raw_filename or "unnamed_spreadsheet.csv").strip().lower()
        display_name = raw_filename or "unnamed_spreadsheet.csv"

        logger.info("Ingesting spreadsheet payload (%s bytes)", len(file_bytes))
        file_warnings = []
        file_sources = []

        try:
            if filename.endswith(".xlsx"):
                pages, rows, count = await run_in_threadpool(_extract_xlsx_internal, file_bytes, file_warnings, row_limits, file_sources if table_sources is not None else None)
            elif filename.endswith(".csv"):
                pages, rows, count = await run_in_threadpool(_extract_csv_internal, file_bytes, file_warnings, row_limits)
                if table_sources is not None and rows:
                    file_sources.append({'sheet': None, 'start': 0, 'end': len(rows)})
            else:
                pages = await run_in_threadpool(extract_txt_pages, file_bytes)
                rows = []
                count = 0

            if not pages or not any(p.get("text", "").strip() for p in pages):
                raise FileProblem("has no readable text.")
            if warnings is not None:
                warnings.extend(f"File {file_index} ({display_name[:120]}): {item}" for item in file_warnings)
            if table_sources is not None:
                for source in file_sources:
                    table_sources.append({**source, 'file_index': file_index, 'filename': display_name, 'start': source['start'] + len(all_structured_rows), 'end': source['end'] + len(all_structured_rows)})
            for p in pages:
                p["filename"] = display_name
                p["source_id"] = f"file-{file_index}"
            all_pages.extend(pages)
            all_structured_rows.extend(rows)
            total_rows += count
        except FileProblem as file_err:
            raise DocumentExtractionError(f"{shown_name(display_name)} {file_err}") from file_err
        except Exception as sheet_err:
            logger.error("Error parsing spreadsheet (%s)", type(sheet_err).__name__)
            raise DocumentExtractionError(unreadable_file(display_name)) from sheet_err

    return all_pages, all_structured_rows, total_rows

def split_parent_child_by_page(pages: list[dict], config: IngestionConfig) -> list[dict]:
    p_size = config.parent_chunk_size
    p_overlap = config.parent_chunk_overlap
    c_size = config.child_chunk_size
    c_overlap = config.child_chunk_overlap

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
                    "filename": page_data.get("filename", ""),
                    "source_id": page_data.get("source_id", "")
                })
    return chunk_mappings
