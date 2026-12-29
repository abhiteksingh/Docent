import re
import io
import math
import csv
from datetime import datetime
from typing import List, Dict, Any, Tuple, Optional
import numpy as np

def is_id_or_temporal_column(col_name: str) -> bool:
    s = re.sub(r'[\s_\-]+', ' ', re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', col_name)).strip().lower()
    id_temporal_keywords = {
        'id', 'code', 'key', 'zip', 'year', 'yr', 'date', 'month', 'day',
        'quarter', 'time', 'phone', 'ssn', 'row', 'index', 'num', 'number',
        'guid', 'uuid', 'postal'
    }
    if re.search(r'\b(number|num|no)\.? of\b', s):
        return False
    if re.search(r'\bper\b', s):
        return False
    return any(t in id_temporal_keywords for t in s.split()) or bool(re.search(r'\bno\.?$', s))

CALENDAR_NUMBERS = {'year': (1900, 2100), 'yr': (1900, 2100), 'quarter': (1, 4), 'month': (1, 12), 'day': (1, 31)}

def is_label_column(col_name: str, values: List[float]) -> bool:
    last_word = re.split(r'[\s_\-]+', col_name.strip())[-1]
    if not is_id_or_temporal_column(col_name) or not is_id_or_temporal_column(last_word):
        return False
    word = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', last_word).lower().split()[-1]
    if word in CALENDAR_NUMBERS:
        low, high = CALENDAR_NUMBERS[word]
        return all(value.is_integer() and low <= value <= high for value in values)
    return word != 'time'

def short_number(value: float) -> float:
    return round(value, 2) if abs(value) >= 1 else float(f'{value:.4g}')

def try_parse_numeric(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(val) else None
    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "nan", "n/a", "-", ""):
        return None
    clean = re.sub(r'[\$,\s€£]', '', s)
    clean = re.sub(r'^\((\d.*|\.\d.*)\)$', r'-\1', clean)
    if clean.endswith('%'):
        clean = clean[:-1]
    try:
        number = float(clean)
    except ValueError:
        return None
    return number if math.isfinite(number) else None

def read_numbers(cells: List[str]) -> Dict[str, float]:
    decimal_comma = [cell for cell in cells if ',' in cell and re.search(r'\d,(\d{1,2}|\d{4,})(?![\d,])|\.\d{3},\d', cell)]
    decimal_point = any('.' in cell and re.search(r'\d\.(\d{1,2}|\d{4,})(?![\d.])|,\d{3}\.\d', cell) for cell in cells)
    unreadable = set(decimal_comma) if decimal_point else set()
    numbers = {}
    for cell in cells:
        if not re.fullmatch(r'[\d\s.,$€£%()+\-_eE]+', cell):
            continue
        text = cell.replace('.', '').replace(',', '.') if decimal_comma and not decimal_point else cell
        number = None if cell in unreadable else try_parse_numeric(text)
        if number is not None:
            numbers[cell] = number
    return numbers

def calculate_iqr_outliers(col_name: str, values_with_rows: List[Tuple[int, float]]) -> List[Dict[str, Any]]:
    if len(values_with_rows) < 4:
        return []
    vals = [v for _, v in values_with_rows]
    std = float(np.std(vals))
    if std == 0.0:
        return []
    q1 = float(np.percentile(vals, 25))
    q3 = float(np.percentile(vals, 75))
    iqr = q3 - q1
    if iqr == 0.0:
        return []
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr

    outliers = []
    total_outliers_count = 0
    for r_idx, v in values_with_rows:
        if v < lower or v > upper:
            total_outliers_count += 1
            if len(outliers) < 5:
                effective_lower = max(0.0, lower) if min(vals) >= 0 else lower
                outliers.append({
                    "row": r_idx,
                    "page": (r_idx - 2) // 30 + 1,
                    "column": col_name,
                    "value": short_number(v),
                    "lower_bound": short_number(effective_lower),
                    "upper_bound": short_number(upper),
                    "description": f"Value {v:,.2f} deviates from expected bounds [{effective_lower:,.2f}, {upper:,.2f}] (Q1={q1:,.2f}, Q3={q3:,.2f})"
                })
    for o in outliers:
        o["total_outliers"] = total_outliers_count
    return outliers

def parse_rows_from_raw_text(raw_text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    row_pattern = re.compile(r'^\[(?:(?P<sheet>.*?) - )?Row\s+(?P<row>\d+)\]\s+(?P<content>.*)$')

    rows: List[Dict[str, Any]] = []
    columns_seen: List[str] = []

    for line in lines:
        m = row_pattern.match(line)
        if m:
            row_idx = int(m.group("row"))
            content = m.group("content")
            row_dict = {"_row_num": row_idx}
            parts = content.split(" | ")
            for p in parts:
                if ":" in p:
                    col, val = p.split(":", 1)
                    col = col.strip()
                    val = val.strip()
                    row_dict[col] = val
                    if col not in columns_seen:
                        columns_seen.append(col)
            rows.append(row_dict)

    if not rows and lines:
        try:
            reader = csv.reader(io.StringIO(raw_text))
            raw_rows = list(reader)
            if len(raw_rows) > 1:
                headers = [h.strip() or f"Column_{idx+1}" for idx, h in enumerate(raw_rows[0])]
                columns_seen = headers
                for r_idx, r in enumerate(raw_rows[1:], start=2):
                    row_dict = {"_row_num": r_idx}
                    for h_idx, h in enumerate(headers):
                        if h_idx < len(r):
                            row_dict[h] = r[h_idx].strip()
                    rows.append(row_dict)
        except Exception:
            pass

    return rows, columns_seen

def compact_rows(numbers: List[int]) -> str:
    ranges: List[List[int]] = []
    for number in sorted(set(numbers)):
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    return ','.join(str(start) if start == end else f'{start}-{end}' for start, end in ranges)

def is_empty(value: Any) -> bool:
    return value is None or str(value).strip().lower() in ('', 'null', 'nan', 'n/a', '-')

def has_unclear_dates(cells: List[str]) -> bool:
    numbers = [cell for cell in cells if try_parse_numeric(cell) is not None]
    return (any(re.search(r'\d[-/.]\d+[-/.]\d', cell) for cell in cells) and all(re.fullmatch(r'(19|20)\d\d', number) for number in numbers)
            and not read_dates(cells))

MONTHS = ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec')
MONTH_NAME = r'\b(' + '|'.join(MONTHS) + r')(uary|ruary|ch|il|e|y|ust|t|tember|ober|ember)?\b'
DATE_FORMATS = (
    '%Y-%m-%d', '%Y%m%d', '%m-%d-%Y', '%d-%m-%Y', '%m-%d-%y', '%d-%m-%y', '%d-%b-%Y', '%d-%b-%y', '%b-%d-%Y',
    '%Y-%m', '%b-%Y', '%b-%y', '%Y')

def read_day(value: str) -> Optional[tuple]:
    text = re.sub(r'[\s,./-]+', '-', re.sub(MONTH_NAME, r'\1', value.lower())).strip('-')
    if text in MONTHS:
        return 0, MONTHS.index(text) + 1
    try:
        date = datetime.strptime(f'2000-{text}', '%Y-%b-%d')
    except ValueError:
        return None
    return 0, date.month, date.day

def reads_as_days(texts: List[str], column: str = '') -> Optional[bool]:
    days = [read_day(text) for text in texts]
    if not all(day and len(day) == 3 for day in days):
        return False
    in_order = days == sorted(days)
    try:
        months = [(date.year, date.month) for date in (datetime.strptime(text, '%b-%y') for text in texts)]
    except ValueError:
        return in_order or None
    distinct = sorted(set(months))
    gap = max(((after[0] - before[0]) * 12 + after[1] - before[1] for before, after in zip(distinct, distinct[1:])), default=0)
    by_year = months == sorted(months)
    if gap <= 3 and (by_year or len({year for year, _ in months}) <= 20) or gap < 12 and by_year and not in_order:
        return False
    if in_order and not by_year:
        return True
    return False if re.search(r'month\b', column, re.IGNORECASE) else None

def read_dates(values: List[str], with_times: bool = False, column: str = '') -> Optional[Tuple[Dict[str, tuple], bool]]:
    texts, times, zones = {}, {}, set()
    for value in values:
        day, hour, minute, second, half, zone = re.fullmatch(
            r'(.*?)(?:(?:T|\s+)(\d{1,2}):(\d\d)(?::(\d\d(?:\.\d+)?))?\s*([ap]m)?\s*(Z|[+-]\d\d:?\d\d)?)?', value, re.DOTALL | re.IGNORECASE).groups()
        day = re.sub(MONTH_NAME, r'\1', re.sub(r'\.0$', '', day).lower())
        texts[value] = re.sub(r'[\s,./-]+', '-', day).strip('-')
        if hour:
            hours = int(hour) % 12 + (12 if half.lower() == 'pm' else 0) if half else int(hour)
            times[value] = (hours, int(minute), float(second or 0))
        zones.add(zone)
    if len(zones) > 1:
        return None
    by_day = False if times else reads_as_days([texts[value] for value in values], column)
    if by_day is None:
        return None
    if by_day:
        return {value: read_day(text) for value, text in texts.items()}, False

    readings = []
    for date_format in DATE_FORMATS:
        try:
            found = {text: datetime.strptime(text, date_format) for text in set(texts.values())}
        except ValueError:
            continue
        if not all(1900 <= date.year < 2100 for date in found.values()):
            continue
        years = [date.year for date in found.values()]
        if '%y' in date_format and max(years) - min(years) > 50:
            return None
        size = 3 if '%d' in date_format else 1 if date_format == '%Y' else 2
        readings.append({text: (date.year, date.month, date.day)[:size] for text, date in found.items()})
    if readings:
        if any(reading != readings[0] for reading in readings):
            return None
        keys = {value: readings[0][text] for value, text in texts.items()}
        if times and (with_times or len(set(keys.values())) == 1 and len(keys) <= 30):
            keys = {value: (*key, times.get(value, (0, 0, 0))) for value, key in keys.items()}
        return keys, True

    keys, kinds = {}, set()
    for value, text in texts.items():
        years = [int(year) for year in re.findall(r'\b(?:19|20)\d\d\b', text)]
        name = re.sub(r'\b(?:19|20)\d\d\b', '', text).strip('-') if years else text
        numbered = re.fullmatch(r'([a-z-]+)(\d{1,4})|()(\d{1,2})', name)
        if name in MONTHS:
            kind, number = 'month', MONTHS.index(name) + 1
        elif numbered:
            kind, number = numbered[1] or '', int(numbered[2] or numbered[4])
        elif 1 <= len(years) <= 2:
            kind, number = f'{name} year', years[-1]
        else:
            return None
        kinds.add((kind, len(years)))
        keys[value] = (years[0] if years else 0, number)
    if len(kinds) != 1:
        return None
    order = [keys[value] for value in values]
    if not any(years for _, years in kinds) and order != sorted(order) and not all(1900 <= number < 2100 for _, number in order):
        return None
    return keys, False

def compute_trend_series(
    rows: List[Dict[str, Any]],
    columns_seen: List[str],
    target_metric: str,
    amounts: List[Optional[float]],
    continuous_cols: List[str]
) -> Tuple[List[Dict[str, Any]], str, str]:
    target_vals = [amount for amount in amounts if amount is not None]
    if not target_vals:
        return [], "row_order", "No Data"

    date_keywords = {"date", "year", "yr", "month", "quarter", "day", "period", "timestamp"}
    candidates, dated, unclear = [], [], []
    for c in columns_seen:
        if c == target_metric or c == "_row_num":
            continue
        tokens = [t.lower() for t in re.split(r'[\s_\-]+', c) if t]
        if any(k in date_keywords for k in tokens) and 'per' not in tokens:
            candidates.append(c)
            continue
        sample_vals = [str(r.get(c, "")).strip() for r in rows[:30] if r.get(c) is not None]
        if sample_vals and sum(bool(re.search(r'^\d{4}[-/]\d{1,2}[-/]\d{1,2}', v)) for v in sample_vals) >= max(1, len(sample_vals) * 0.6):
            dated.append(c)

    candidates += dated
    for date_col in candidates:
        values = [str(r.get(date_col) if r.get(date_col) is not None else "").strip() for r in rows]
        if not any(values):
            continue
        read = read_dates([v for v in values if v], column=date_col)
        if read is None:
            unclear.append(date_col)
            continue
        keys, are_dates = read

        step = ""
        if are_dates:
            many = len(keys) > 30
            years, months = (len({key[:size] for key in keys.values()}) for size in (1, 2))
            if not many and 2 <= years <= 10:
                step = "Year"
            elif 2 <= months <= (30 if many else 20):
                step = "Month"
            elif many and years >= 2:
                step = "Year"
            size = {"Year": 1, "Month": 2}.get(step, 4)
            keys = {value: key[:size] for value, key in keys.items()}

        groups: Dict[tuple, float] = {}
        labels: Dict[tuple, str] = {}
        for value, num_v in zip(values, amounts):
            if value and num_v is not None:
                key = keys[value]
                groups[key] = groups.get(key, 0.0) + num_v
                labels[key] = '-'.join(f'{part:02d}' for part in key) if are_dates and len(key) <= 3 else value

        if len(groups) >= 2:
            trend_points = [{"x": labels[k], "y": short_number(groups[k]), "label": labels[k]} for k in sorted(groups)]
            return trend_points, "date", f"Grouped by {date_col}{f' (by {step})' if step else ''}"

    if unclear:
        return [], "unclear", f"Grouped by {unclear[0]}"

    cat_col = None
    for c in columns_seen:
        if c == target_metric or c == "_row_num" or c in continuous_cols or c in candidates:
            continue
        vals = [str(r.get(c, "")).strip() for r in rows if r.get(c) is not None and str(r.get(c, "")).strip() != ""]
        unique_vals = set(vals)
        if 2 <= len(unique_vals) <= 20:
            cat_col = c
            break

    if cat_col:
        groups: Dict[str, float] = {}
        for r, num_v in zip(rows, amounts):
            raw_c = r.get(cat_col)
            if raw_c is not None and num_v is not None:
                k = str(raw_c).strip()
                if k:
                    groups[k] = groups.get(k, 0.0) + num_v

        if len(groups) >= 2:
            sorted_items = sorted(groups.items(), key=lambda x: abs(x[1]), reverse=True)[:15]
            trend_points = [
                {"x": k, "y": round(v, 2), "label": str(k)}
                for k, v in sorted_items
            ]
            return trend_points, "category", f"Grouped by {cat_col}"

    trend_points = [
        {"x": idx, "y": round(float(v), 2), "label": f"Row {idx}"}
        for idx, v in enumerate(target_vals[:50], start=1)
    ]
    return trend_points, "row_order", "Row Order (Sequential)"

def analyze_spreadsheet_data(raw_text: str = "", structured_rows: Optional[List[dict]] = None) -> Dict[str, Any]:
    if structured_rows is not None and len(structured_rows) > 0:
        rows = structured_rows
        columns_seen = [k for k in rows[0].keys() if k != "_row_num"]
    else:
        rows, columns_seen = parse_rows_from_raw_text(raw_text)

    if not rows:
        return {
            "variables": [],
            "outliers": [],
            "target_metric": "",
            "baseline_total": 0.0,
            "summary_stats": {},
            "trend": [],
            "trend_type": "row_order",
            "trend_label": "No Data"
        }

    col_data_raw: Dict[str, List[Optional[float]]] = {}
    col_data_with_rows: Dict[str, List[Tuple[int, float]]] = {}
    for col in columns_seen:
        col_data_raw[col] = []
        col_data_with_rows[col] = []
        cells = [None if r.get(col) is None else str(r[col]).strip() for r in rows]
        numbers = read_numbers(list(dict.fromkeys(cell for cell in cells if cell is not None)))
        for r, cell in zip(rows, cells):
            num_v = numbers.get(cell)
            col_data_raw[col].append(num_v)
            if num_v is not None:
                col_data_with_rows[col].append((r["_row_num"], num_v))

    continuous_cols: List[str] = []
    summary_stats: Dict[str, Any] = {}
    for col in columns_seen:
        non_empty = [v for v in col_data_raw[col] if v is not None]
        if len(non_empty) >= max(3, int(len(rows) * 0.7)):
            continuous_cols.append(col)
            vals = non_empty
            summary_stats[col] = {
                "min": round(float(np.min(vals)), 2),
                "max": round(float(np.max(vals)), 2),
                "mean": round(float(np.mean(vals)), 2),
                "sum": round(float(np.sum(vals)), 2),
                "std": round(float(np.std(vals)), 2),
                "count": len(vals)
            }

    def priority(col):
        vals = [v for v in col_data_raw[col] if v is not None]
        span = max(vals) - min(vals) + 1
        in_order = vals in (sorted(vals), sorted(vals, reverse=True))
        counts_up = (span == len(vals) or in_order and span <= 10 * len(vals)) and len(vals) >= 10 and all(v.is_integer() for v in vals) and len(set(vals)) == len(vals)
        return not counts_up, not is_id_or_temporal_column(col), max(vals) > min(vals), abs(sum(vals))

    usable = continuous_cols or [c for c in columns_seen if col_data_with_rows[c]]
    amounts = [c for c in usable if not is_label_column(c, [v for v in col_data_raw[c] if v is not None])]
    if amounts:
        target_metric = max(amounts, key=priority)
    else:
        target_metric = "" if usable or not columns_seen else columns_seen[0]

    all_outliers: List[Dict[str, Any]] = []
    total_outliers = 0
    for col in continuous_cols:
        col_outliers = calculate_iqr_outliers(col, col_data_with_rows[col])
        if col_outliers:
            total_outliers += col_outliers[0]["total_outliers"]
            all_outliers.extend(col_outliers)

    target_vals = [v for v in col_data_raw.get(target_metric, []) if v is not None]
    if target_vals:
        baseline_total = round(float(np.sum(target_vals)), 2)
        trend, trend_type, trend_label = compute_trend_series(
            rows, columns_seen, target_metric, col_data_raw[target_metric], continuous_cols
        )
    else:
        baseline_total = 0.0
        trend = []
        trend_type = "row_order"
        trend_label = "No Data"

    variables = []
    for col in continuous_cols:
        c_stats = summary_stats[col]
        unit = "$" if any(term in col.lower() for term in ["price", "cost", "revenue", "sales", "profit", "amount"]) else ""
        variables.append({
            "name": col,
            "value": c_stats["mean"],
            "min": c_stats["min"],
            "max": c_stats["max"],
            "sum": c_stats["sum"],
            "unit": unit
        })

    return {
        "variables": variables,
        "outliers": all_outliers,
        "total_outliers": total_outliers,
        "target_metric": target_metric,
        "baseline_total": baseline_total,
        "summary_stats": summary_stats,
        "trend": trend,
        "trend_type": trend_type,
        "trend_label": trend_label
    }
