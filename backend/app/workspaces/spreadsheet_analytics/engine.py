import re
import io
import csv
from typing import List, Dict, Any, Tuple, Optional
import numpy as np

def is_id_or_temporal_column(col_name: str) -> bool:
    """
    Identifies ID, code, key, index, or temporal columns using whole-word tokenization.
    Splits on CamelCase, underscores, hyphens, and whitespace.
    """
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', col_name)
    tokens = [t.lower() for t in re.split(r'[\s_\-]+', s) if t]
    id_temporal_keywords = {
        'id', 'code', 'key', 'zip', 'year', 'date', 'month', 'day',
        'quarter', 'time', 'phone', 'ssn', 'row', 'index', 'num', 'number',
        'guid', 'uuid', 'postal'
    }
    return any(t in id_temporal_keywords for t in tokens)

def try_parse_numeric(val: Any) -> Optional[float]:
    """Converts strings with currency, commas, or percentages to float."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ("none", "null", "nan", "n/a", "-", ""):
        return None
    clean = re.sub(r'[\$,\s€£]', '', s)
    if clean.endswith('%'):
        try:
            return float(clean[:-1])
        except ValueError:
            return None
    try:
        return float(clean)
    except ValueError:
        return None

def calculate_iqr_outliers(col_name: str, values_with_rows: List[Tuple[int, float]]) -> List[Dict[str, Any]]:
    """
    Calculates statistical outliers using IQR bounds (Q1 - 1.5 IQR, Q3 + 1.5 IQR).
    Skips columns with 0 variance. Caps output at 5 outliers per column.
    """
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
                    "value": round(v, 2),
                    "lower_bound": round(effective_lower, 2),
                    "upper_bound": round(upper, 2),
                    "description": f"Value {v:,.2f} deviates from expected bounds [{effective_lower:,.2f}, {upper:,.2f}] (Q1={q1:,.2f}, Q3={q3:,.2f})"
                })
    for o in outliers:
        o["total_outliers"] = total_outliers_count
    return outliers

def _rankdata_average(arr: np.ndarray) -> np.ndarray:
    """Computes 1-based average ranks for ties, matching scipy.stats.spearmanr."""
    n = len(arr)
    order = np.argsort(arr, kind="mergesort")
    sorted_arr = arr[order]
    ranks = np.empty(n, dtype=float)
    i = 0
    while i < n:
        j = i + 1
        while j < n and sorted_arr[j] == sorted_arr[i]:
            j += 1
        avg_rank = 0.5 * (i + 1 + j)
        ranks[order[i:j]] = avg_rank
        i = j
    return ranks

def compute_pearson_correlations(col_data: Dict[str, List[Optional[float]]]) -> Dict[str, List[Dict[str, Any]]]:
    """
    Computes pairwise Pearson and Spearman rank correlation coefficients across all continuous numeric columns.
    Guards against zero-variance columns. Returns sorted correlations per column.
    """
    numeric_cols = [c for c, vals in col_data.items() if any(v is not None for v in vals)]
    correlations = {}

    valid_cols = {}
    for c in numeric_cols:
        vals = [v for v in col_data[c] if v is not None]
        if len(vals) >= 3 and float(np.std(vals)) > 0:
            valid_cols[c] = col_data[c]

    for target_col in valid_cols:
        correlations[target_col] = []
        for other_col in valid_cols:
            if target_col == other_col:
                continue
            pairs = [(v1, v2) for v1, v2 in zip(valid_cols[target_col], valid_cols[other_col]) if v1 is not None and v2 is not None]
            if len(pairs) >= 3:
                x = np.array([p[0] for p in pairs])
                y = np.array([p[1] for p in pairs])
                if np.std(x) > 0 and np.std(y) > 0:
                    r = float(np.corrcoef(x, y)[0, 1])
                    rx = _rankdata_average(x)
                    ry = _rankdata_average(y)
                    spearman_r = float(np.corrcoef(rx, ry)[0, 1]) if (np.std(rx) > 0 and np.std(ry) > 0) else 0.0
                    if not np.isnan(r):
                        correlations[target_col].append({
                            "column": other_col,
                            "r": round(r, 4),
                            "spearman_r": round(spearman_r, 4) if not np.isnan(spearman_r) else None,
                            "direction": "none" if abs(r) < 0.05 else ("positive" if r >= 0 else "inverse")
                        })
        correlations[target_col].sort(key=lambda item: abs(item["r"]), reverse=True)
    return correlations

def resolve_column_name(col_name: str, available_cols: List[str]) -> Optional[str]:
    """Resolves column name case-insensitively and ignoring underscores/spaces."""
    if not col_name:
        return None
    if col_name in available_cols:
        return col_name
    lower_map = {c.lower(): c for c in available_cols}
    if col_name.lower() in lower_map:
        return lower_map[col_name.lower()]
    norm = lambda s: re.sub(r'[\s_\-]+', '', s.lower())
    norm_map = {norm(c): c for c in available_cols}
    if norm(col_name) in norm_map:
        return norm_map[norm(col_name)]
    return None

def parse_rows_from_raw_text(raw_text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    Parses serialized spreadsheet rows ([Row X] Col1: Val1 | ...) into a list of row dicts.
    Also handles CSV / tab fallback strings.
    """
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

def evaluate_query(
    rows: List[Dict[str, Any]],
    metric: str,
    op: str = "sum",
    filters: Optional[List[Dict[str, Any]]] = None,
    group_by: Optional[str] = None
) -> Dict[str, Any]:
    """
    Evaluates arbitrary range filters, comparison filters, and aggregations deterministically in Python.
    Supports scalar operations and group_by aggregations.
    Note on 'between': The 'between' filter is INCLUSIVE of both bounds (v_min <= x <= v_max).
    """
    if not rows:
        norm_op = str(op or "sum").lower().strip()
        zero_res = {} if group_by else (None if norm_op in ("mean", "average", "avg", "min", "max") else 0.0)
        return {
            "result": zero_res,
            "row_count": 0,
            "metric": metric,
            "op": op,
            "group_by": group_by
        }

    available_cols = [k for k in rows[0].keys() if k != "_row_num"]
    resolved_metric = resolve_column_name(metric, available_cols)
    if not resolved_metric:
        return {
            "error": f"Column '{metric}' not found.",
            "available_columns": available_cols,
            "result": {} if group_by else 0.0,
            "row_count": 0
        }

    resolved_group_by = resolve_column_name(group_by, available_cols) if group_by else None

    # Normalize filters input: can be a list of filter dicts, a single filter dict, or {col: val} mapping
    norm_filters: List[Dict[str, Any]] = []
    if isinstance(filters, dict):
        if "col" in filters or "column" in filters:
            norm_filters.append(filters)
        else:
            for k, v in filters.items():
                if isinstance(v, dict):
                    if "$ne" in v: norm_filters.append({"col": k, "op": "!=", "val": v["$ne"]})
                    elif "$gt" in v: norm_filters.append({"col": k, "op": ">", "val": v["$gt"]})
                    elif "$gte" in v: norm_filters.append({"col": k, "op": ">=", "val": v["$gte"]})
                    elif "$lt" in v: norm_filters.append({"col": k, "op": "<", "val": v["$lt"]})
                    elif "$lte" in v: norm_filters.append({"col": k, "op": "<=", "val": v["$lte"]})
                    elif "$eq" in v: norm_filters.append({"col": k, "op": "=", "val": v["$eq"]})
                    else:
                        norm_filters.append({"col": k, "op": v.get("op") or v.get("operator") or "=", "val": v.get("val") if "val" in v else v.get("value")})
                else:
                    norm_filters.append({"col": k, "op": "=", "val": v})
    elif isinstance(filters, list):
        norm_filters = filters

    # Resolve filter column names
    resolved_filters = []
    if norm_filters:
        for f in norm_filters:
            if not isinstance(f, dict):
                continue
            f_col = f.get("col") or f.get("column")
            res_col = resolve_column_name(f_col, available_cols)
            if not res_col:
                return {
                    "error": f"Filter column '{f_col}' not found.",
                    "available_columns": available_cols,
                    "result": {} if group_by else 0.0,
                    "row_count": 0
                }
            f_val = f.get("val") if "val" in f else f.get("value")
            raw_op = str(f.get("op") or f.get("operator") or "=").strip().lower()
            if raw_op in ("=", "==", "eq", "equal", "equals"):
                f_op = "="
            elif raw_op in ("!=", "<>", "ne", "neq", "not_equal", "not_equals", "not equal"):
                f_op = "!="
            elif raw_op in (">", "gt", "greater_than", "greater than"):
                f_op = ">"
            elif raw_op in ("<", "lt", "less_than", "less than"):
                f_op = "<"
            elif raw_op in (">=", "gte", "greater_than_or_equal", "greater than or equal"):
                f_op = ">="
            elif raw_op in ("<=", "lte", "less_than_or_equal", "less than or equal"):
                f_op = "<="
            else:
                f_op = raw_op
            resolved_filters.append({**f, "col": res_col, "val": f_val, "op": f_op})

    filtered_pairs: List[Tuple[str, float]] = []
    all_matched_groups: set[str] = set()

    for r in rows:
        match = True
        if resolved_filters:
            for f in resolved_filters:
                col = f.get("col")
                f_op = f.get("op", "=")
                val = f.get("val")
                if col not in r or r[col] is None or r[col] == "":
                    match = False
                    break
                row_val = r[col]
                if f_op == "=" and str(row_val).lower() != str(val).lower():
                    match = False
                    break
                elif f_op == "!=" and str(row_val).lower() == str(val).lower():
                    match = False
                    break
                elif f_op in (">", "<", ">=", "<="):
                    num_r = try_parse_numeric(row_val)
                    num_v = try_parse_numeric(val)
                    if num_r is not None and num_v is not None:
                        if f_op == ">" and not (num_r > num_v): match = False; break
                        if f_op == "<" and not (num_r < num_v): match = False; break
                        if f_op == ">=" and not (num_r >= num_v): match = False; break
                        if f_op == "<=" and not (num_r <= num_v): match = False; break
                    else:
                        str_r = str(row_val).strip()
                        str_v = str(val).strip()
                        if f_op == ">" and not (str_r > str_v): match = False; break
                        if f_op == "<" and not (str_r < str_v): match = False; break
                        if f_op == ">=" and not (str_r >= str_v): match = False; break
                        if f_op == "<=" and not (str_r <= str_v): match = False; break
                elif f_op == "between" and isinstance(val, (list, tuple)) and len(val) == 2:
                    num_r = try_parse_numeric(row_val)
                    num_v0 = try_parse_numeric(val[0])
                    num_v1 = try_parse_numeric(val[1])
                    if num_r is not None and num_v0 is not None and num_v1 is not None:
                        v_min = min(num_v0, num_v1)
                        v_max = max(num_v0, num_v1)
                        # 'between' includes both ends: v_min <= num_r <= v_max
                        if not (v_min <= num_r <= v_max): match = False; break
                    else:
                        str_r = str(row_val).strip()
                        v_min = min(str(val[0]).strip(), str(val[1]).strip())
                        v_max = max(str(val[0]).strip(), str(val[1]).strip())
                        if not (v_min <= str_r <= v_max): match = False; break
                elif f_op == "in" and isinstance(val, list):
                    str_vals = [str(x).lower() for x in val]
                    if str(row_val).lower() not in str_vals: match = False; break
        if match:
            group_key = str(r.get(resolved_group_by, "(Blank)")).strip() if resolved_group_by else "__all__"
            if not group_key or group_key.lower() == "none":
                group_key = "(Blank)"
            if resolved_group_by:
                all_matched_groups.add(group_key)

            raw_metric_val = r.get(resolved_metric)
            num_metric_val = try_parse_numeric(raw_metric_val)
            norm_op = str(op or "sum").lower().strip()

            if num_metric_val is not None:
                filtered_pairs.append((group_key, num_metric_val))
            elif norm_op in ("count", "rows") and raw_metric_val is not None and str(raw_metric_val).strip() != "":
                filtered_pairs.append((group_key, 1.0))

    def _calc_op(values: List[float], operation: str) -> Optional[float]:
        norm_op = str(operation or "sum").lower().strip()
        if not values:
            if norm_op in ("mean", "average", "avg", "min", "max"):
                return None
            return 0.0
        if norm_op in ("sum", "total"):
            return sum(values)
        if norm_op in ("mean", "average", "avg"):
            return sum(values) / len(values)
        if norm_op == "min":
            return min(values)
        if norm_op == "max":
            return max(values)
        if norm_op in ("count", "rows"):
            return float(len(values))
        return sum(values)

    if not filtered_pairs and not all_matched_groups:
        norm_op = str(op or "sum").lower().strip()
        zero_res = {} if group_by else (None if norm_op in ("mean", "average", "avg", "min", "max") else 0.0)
        return {
            "result": zero_res,
            "row_count": 0,
            "metric": resolved_metric,
            "op": op,
            "group_by": resolved_group_by
        }

    if resolved_group_by:
        groups: Dict[str, List[float]] = {g: [] for g in all_matched_groups}
        for g_key, v in filtered_pairs:
            groups.setdefault(g_key, []).append(v)
        grouped_results = {}
        for g, vals in groups.items():
            calc_val = _calc_op(vals, op)
            grouped_results[g] = round(calc_val, 4) if calc_val is not None else None
        return {
            "result": grouped_results,
            "row_count": len(filtered_pairs),
            "metric": resolved_metric,
            "op": op,
            "group_by": resolved_group_by
        }
    else:
        vals = [v for _, v in filtered_pairs]
        res = _calc_op(vals, op)
        return {
            "result": round(res, 4) if res is not None else None,
            "row_count": len(filtered_pairs),
            "metric": resolved_metric,
            "op": op,
            "group_by": None
        }

def compute_trend_series(
    rows: List[Dict[str, Any]],
    columns_seen: List[str],
    target_metric: str,
    target_vals: List[float],
    continuous_cols: List[str]
) -> Tuple[List[Dict[str, Any]], str, str]:
    """
    Computes trend series:
    1. Group by year/date if a date column exists.
    2. Group by category if a categorical column exists.
    3. Group by sequential row order honestly if neither exists.
    Returns: (trend_points, trend_type, trend_label)
    """
    if not target_vals or not rows:
        return [], "row_order", "No Data"

    # 1. Check for Date / Year column
    date_keywords = {"date", "year", "month", "quarter", "day", "period", "timestamp"}
    date_col = None
    for c in columns_seen:
        if c == target_metric or c == "_row_num":
            continue
        tokens = [t.lower() for t in re.split(r'[\s_\-]+', c) if t]
        if any(k in date_keywords for k in tokens):
            date_col = c
            break

    if not date_col:
        for c in columns_seen:
            if c == target_metric or c == "_row_num":
                continue
            sample_vals = [str(r.get(c, "")).strip() for r in rows[:30] if r.get(c) is not None]
            if sample_vals and sum(bool(re.search(r'^\d{4}[-/]\d{1,2}[-/]\d{1,2}|^\d{4}$', v)) for v in sample_vals) >= max(1, len(sample_vals) * 0.6):
                date_col = c
                break

    if date_col:
        raw_date_vals = [
            str(r.get(date_col, "")).strip()
            for r in rows
            if r.get(date_col) is not None and str(r.get(date_col, "")).strip() != ""
        ]
        unique_dates = set(raw_date_vals)

        # Helper to extract date rollup key
        def _get_rollup_key(raw_val: Any, level: str) -> Optional[str]:
            s = str(raw_val).strip()
            if not s:
                return None
            if level == "year":
                m = re.search(r'\b(19\d\d|20\d\d)\b', s)
                return m.group(1) if m else s
            elif level == "month":
                m1 = re.search(r'\b(19\d\d|20\d\d)[-/](\d{1,2})\b', s)
                if m1:
                    return f"{m1.group(1)}-{int(m1.group(2)):02d}"
                m2 = re.search(r'\b(\d{1,2})[-/](19\d\d|20\d\d)\b', s)
                if m2:
                    return f"{m2.group(2)}-{int(m2.group(1)):02d}"
                m_y = re.search(r'\b(19\d\d|20\d\d)\b', s)
                return m_y.group(1) if m_y else s
            return s

        year_keys = {_get_rollup_key(d, "year") for d in unique_dates if _get_rollup_key(d, "year")}
        month_keys = {_get_rollup_key(d, "month") for d in unique_dates if _get_rollup_key(d, "month")}

        # If too many points (> 30), group by month (or by year if months > 30)
        if len(unique_dates) > 30:
            if len(month_keys) >= 2 and len(month_keys) <= 30:
                rollup_level = "month"
            else:
                rollup_level = "year"
        else:
            if len(year_keys) >= 2 and len(year_keys) <= 10:
                rollup_level = "year"
            elif len(month_keys) >= 2 and len(month_keys) <= 20:
                rollup_level = "month"
            else:
                rollup_level = "day"

        groups: Dict[str, float] = {}
        for r in rows:
            raw_d = r.get(date_col)
            raw_v = r.get(target_metric)
            num_v = try_parse_numeric(raw_v)
            if raw_d is not None and num_v is not None:
                key = _get_rollup_key(raw_d, rollup_level)
                if key:
                    groups[key] = groups.get(key, 0.0) + num_v

        if len(groups) >= 2:
            sorted_keys = sorted(groups.keys())
            trend_points = [
                {"x": k, "y": round(groups[k], 2), "label": str(k)}
                for k in sorted_keys
            ]
            label_suffix = f" (by {rollup_level.capitalize()})" if rollup_level in ("month", "year") else ""
            return trend_points, "date", f"Grouped by {date_col}{label_suffix}"

    # 2. Check for Categorical column
    cat_col = None
    for c in columns_seen:
        if c == target_metric or c == "_row_num" or c in continuous_cols:
            continue
        vals = [str(r.get(c, "")).strip() for r in rows if r.get(c) is not None and str(r.get(c, "")).strip() != ""]
        unique_vals = set(vals)
        if 2 <= len(unique_vals) <= 20:
            cat_col = c
            break

    if cat_col:
        groups: Dict[str, float] = {}
        for r in rows:
            raw_c = r.get(cat_col)
            raw_v = r.get(target_metric)
            num_v = try_parse_numeric(raw_v)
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

    # 3. Honest row order fallback
    trend_points = [
        {"x": idx, "y": round(float(v), 2), "label": f"Row {idx}"}
        for idx, v in enumerate(target_vals[:50], start=1)
    ]
    return trend_points, "row_order", "Row Order (Sequential)"

def analyze_spreadsheet_data(raw_text: str = "", structured_rows: Optional[List[dict]] = None) -> Dict[str, Any]:
    """
    Parses spreadsheet rows (or uses pre-extracted structured records), profiles continuous columns,
    computes IQR outliers, and calculates complete Pearson correlation matrices once at upload.
    """
    if structured_rows is not None and len(structured_rows) > 0:
        rows = structured_rows
        columns_seen = [k for k in rows[0].keys() if k != "_row_num"]
    else:
        rows, columns_seen = parse_rows_from_raw_text(raw_text)

    if not rows:
        return {
            "variables": [],
            "outliers": [],
            "forecast": {},
            "target_metric": "",
            "baseline_total": 0.0,
            "summary_stats": {},
            "correlations": {},
            "distribution": {"bins": [], "min": 0.0, "max": 0.0},
            "trend": [],
            "trend_type": "row_order",
            "trend_label": "No Data"
        }

    # Extract column data and parse numbers
    col_data_raw: Dict[str, List[Optional[float]]] = {}
    col_data_with_rows: Dict[str, List[Tuple[int, float]]] = {}
    for col in columns_seen:
        col_data_raw[col] = []
        col_data_with_rows[col] = []
        for r in rows:
            raw_v = r.get(col)
            num_v = try_parse_numeric(raw_v)
            col_data_raw[col].append(num_v)
            if num_v is not None:
                col_data_with_rows[col].append((r["_row_num"], num_v))

    # Identify continuous numeric columns (at least 70% numeric)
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

    # Select Primary Target Metric: highest magnitude non-ID continuous column
    non_id_cols = [c for c in continuous_cols if not is_id_or_temporal_column(c) and summary_stats[c]["std"] > 0]
    if non_id_cols:
        target_metric = max(non_id_cols, key=lambda c: abs(summary_stats[c]["sum"]))
    elif continuous_cols:
        target_metric = continuous_cols[0]
    else:
        target_metric = columns_seen[0] if columns_seen else "Values"

    # Compute IQR Outliers across continuous columns
    all_outliers: List[Dict[str, Any]] = []
    total_outliers = 0
    for col in continuous_cols:
        col_outliers = calculate_iqr_outliers(col, col_data_with_rows[col])
        if col_outliers:
            total_outliers += col_outliers[0]["total_outliers"]
            all_outliers.extend(col_outliers)

    # Compute Pearson & Spearman Correlation Matrix
    correlations = compute_pearson_correlations(col_data_raw)

    # Distribution & Trend for Primary Target
    target_vals = [v for v in col_data_raw.get(target_metric, []) if v is not None]
    if target_vals:
        baseline_total = round(float(np.sum(target_vals)), 2)
        hist_vals = target_vals
        clipped_above_count = 0
        upper_fence_val = None
        if len(target_vals) >= 4:
            q1 = float(np.percentile(target_vals, 25))
            q3 = float(np.percentile(target_vals, 75))
            iqr = q3 - q1
            if iqr > 0:
                upper_fence = q3 + 1.5 * iqr
                if max(target_vals) > upper_fence:
                    in_range = [v for v in target_vals if v <= upper_fence]
                    if in_range:
                        hist_vals = in_range
                        clipped_above_count = len(target_vals) - len(in_range)
                        upper_fence_val = round(float(upper_fence), 2)

        counts, edges = np.histogram(hist_vals, bins=10)
        distribution = {
            "bins": [
                {
                    "bin_start": round(float(edges[i]), 2),
                    "bin_end": round(float(edges[i+1]), 2),
                    "count": int(counts[i])
                }
                for i in range(len(counts))
            ],
            "min": round(float(edges[0]), 2),
            "max": round(float(edges[-1]), 2),
            "clipped_above_count": clipped_above_count,
            "upper_fence": upper_fence_val,
        }
        trend, trend_type, trend_label = compute_trend_series(
            rows, columns_seen, target_metric, target_vals, continuous_cols
        )
    else:
        baseline_total = 0.0
        distribution = {"bins": [], "min": 0.0, "max": 0.0}
        trend = []
        trend_type = "row_order"
        trend_label = "No Data"

    # Map variables for sidebar controls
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

    forecast = {
        "metric": target_metric,
        "baseline": baseline_total,
        "optimistic": round(baseline_total * 1.10, 2),
        "pessimistic": round(baseline_total * 0.90, 2)
    }

    return {
        "variables": variables,
        "outliers": all_outliers,
        "total_outliers": total_outliers,
        "forecast": forecast,
        "target_metric": target_metric,
        "baseline_total": baseline_total,
        "summary_stats": summary_stats,
        "correlations": correlations,
        "distribution": distribution,
        "trend": trend,
        "trend_type": trend_type,
        "trend_label": trend_label,
        "column_profiles": profile_column_types(rows, columns_seen)
    }

def profile_column_types(rows: List[Dict[str, Any]], columns_seen: List[str]) -> List[Dict[str, Any]]:
    """
    Profiles each column's type ('number', 'date', or 'category') and date format.
    """
    profiles = []
    date_keywords = {"date", "year", "month", "quarter", "day", "period", "timestamp", "time"}

    for col in columns_seen:
        if col == "_row_num":
            continue
        sample_vals = [
            r[col] for r in rows[:100] 
            if col in r and r[col] is not None and str(r[col]).strip() != ""
        ]
        if not sample_vals:
            profiles.append({
                "name": col,
                "type": "category",
                "format": None,
                "details": "empty"
            })
            continue

        # 1. Test for Date pattern
        date_formats_matched = []
        for v in sample_vals:
            s_v = str(v).strip()
            if re.match(r'^\d{4}[-/]\d{1,2}[-/]\d{1,2}$', s_v):
                date_formats_matched.append("YYYY-MM-DD")
            elif re.match(r'^\d{1,2}/\d{1,2}/\d{4}$', s_v):
                date_formats_matched.append("MM/DD/YYYY")
            elif re.match(r'^\d{1,2}-\d{1,2}-\d{4}$', s_v):
                date_formats_matched.append("DD-MM-YYYY")
            elif re.match(r'^\d{4}$', s_v) and any(k in col.lower() for k in ("year", "yr", "date")):
                date_formats_matched.append("YYYY")

        tokens = [t.lower() for t in re.split(r'[\s_\-]+', col) if t]
        is_date_col = (len(date_formats_matched) >= len(sample_vals) * 0.5) or (
            any(k in date_keywords for k in tokens) and len(date_formats_matched) > 0
        )

        if is_date_col and date_formats_matched:
            from collections import Counter
            common_fmt = Counter(date_formats_matched).most_common(1)[0][0]
            profiles.append({
                "name": col,
                "type": "date",
                "format": common_fmt,
                "details": f"format: {common_fmt}"
            })
            continue

        # 2. Test for Numeric
        num_vals = []
        for v in sample_vals:
            parsed = try_parse_numeric(v)
            if parsed is not None:
                num_vals.append(parsed)

        if len(num_vals) >= len(sample_vals) * 0.7:
            min_v = min(num_vals)
            max_v = max(num_vals)
            profiles.append({
                "name": col,
                "type": "number",
                "format": None,
                "details": f"range: {min_v:g} to {max_v:g}" if num_vals else "numeric"
            })
            continue

        # 3. Categorical
        unique_samples = list(dict.fromkeys(str(v).strip() for v in sample_vals[:20]))[:6]
        profiles.append({
            "name": col,
            "type": "category",
            "format": None,
            "details": f"sample values: {', '.join(unique_samples)}"
        })

    return profiles

def compute_sensitivity_analysis(variables: List[dict], target_metric: str = "", correlations: dict = None) -> Tuple[List[dict], float]:
    """
    Authentic Key Drivers calculation: returns Pearson correlation ranking
    for the primary metric instead of fake Tornado swing percentages.
    """
    if correlations and target_metric in correlations:
        primary_corrs = correlations[target_metric]
    else:
        primary_corrs = []

    # Format for UI compatibility with existing frontend state
    tornado_results = []
    for item in primary_corrs:
        r_val = item["r"]
        tornado_results.append({
            "variable": item["column"],
            "base_val": r_val,
            "low_outcome": round(-abs(r_val), 2),
            "high_outcome": round(abs(r_val), 2),
            "swing_range": round(abs(r_val), 2),
            "r": r_val,
            "direction": item.get("direction", "positive")
        })

    # Return baseline outcome from variables
    target_var = next((v for v in variables if v.get("name") == target_metric), None)
    base_outcome = target_var.get("sum", 0.0) if target_var else (variables[0].get("sum", 0.0) if variables else 0.0)

    return tornado_results, float(base_outcome)

def run_monte_carlo(variables: List[dict], distribution: dict = None, iterations: int = 50) -> List[float]:
    """
    Returns authentic target data distribution points instead of random Gaussian noise.
    """
    if distribution and distribution.get("bins"):
        points = []
        for b in distribution["bins"]:
            # Place mid-points of non-empty bins
            if b["count"] > 0:
                mid = (b["bin_start"] + b["bin_end"]) / 2.0
                points.extend([round(mid, 2)] * min(b["count"], 5))
        if points:
            return sorted(points)

    if variables:
        val = float(variables[0].get("value", 100.0))
        return [round(val * factor, 2) for factor in np.linspace(0.8, 1.2, 50)]

    return []

def solve_goal_seek(variables: List[dict], base_outcome: float, target_var: str, target_outcome: float) -> Optional[float]:
    """
    Deterministic multiplier / scaling solver for what-if goals.
    Calculates exact required scaling multiplier without fake iterations.
    """
    if base_outcome == 0.0:
        return None
    multiplier = target_outcome / base_outcome
    return round(multiplier, 4)
