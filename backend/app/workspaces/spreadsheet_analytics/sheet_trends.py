import math
import re
from typing import Any, Dict, List

from backend.app.workspaces.spreadsheet_analytics.engine import analyze_spreadsheet_data
from backend.app.workspaces.spreadsheet_analytics.sheet_reply import Reply, currency_note, doubts, file_label, loaded_columns, missing_note, one_line, plain, unsure_order
from backend.app.workspaces.spreadsheet_analytics.sheet_sql import ALL_ROWS, QueryError, Sheets, quote

TRENDS_TOOL = {
    'type': 'function',
    'function': {
        'name': 'find_trends',
        'description': "Finds the unusual values in a sheet, and how its main number changed over time. Use it for general questions about trends, outliers or odd values. "
                       'For the trend of a chosen column or group, use query_sheets and group by the date instead.',
        'parameters': {
            'type': 'object',
            'properties': {
                'missing': {'type': 'array', 'items': {'type': 'string'}, 'description': "Facts the question needs that aren't in the sheets. Empty if nothing is missing."},
                'table': {'type': 'string'},
                'where': {'type': 'string', 'description': 'An SQL WHERE condition for the rows the question is about. Empty for every row.'}},
            'required': ['missing', 'table', 'where']}}}


def format_number(value: float) -> str:
    if abs(value) < 1e-9:
        return '0.00'
    if abs(value) >= 1:
        return f'{value:,.2f}'
    whole, decimals = f'{value:.{3 - math.floor(math.log10(abs(value)))}f}'.split('.')
    return f"{whole}.{decimals.rstrip('0').ljust(2, '0')}"


def describe_trend(rows: List[Dict[str, Any]], metrics: Dict[str, Any]) -> str:
    points, target = metrics['trend'], metrics['target_metric']
    if not target:
        return "I can't show a trend, because the only numbers here look like IDs."
    if metrics['trend_type'] not in ('date', 'unclear'):
        return "I can't show a trend over time, because there are no dates I can compare."
    column, step = re.fullmatch(r'Grouped by (.*?)(?: \(by (Month|Year)\))?', metrics['trend_label'], re.DOTALL).groups()
    if metrics['trend_type'] == 'unclear':
        return f"I left out the trend, because I can't be sure of the order of '{plain(column)}'. Dates that start with the year, such as 2026-03-15, work."
    undated = sum(row[column] is None and isinstance(row[target], (int, float)) for row in rows)
    left_out = f" {undated:,} rows have no date, so they aren't in the trend." if undated > 1 else " 1 row has no date, so it isn't in the trend." if undated else ''

    def extreme(value):
        found = [plain(point['label']) for point in points if point['y'] == value]
        return f"{format_number(value)} ({', '.join(found[:3])}{', ...' if len(found) > 3 else ''})"
    values = [point['y'] for point in points]
    return (f"Trend: total '{plain(target)}' by {(step or 'date').lower()} went from {format_number(values[0])} ({plain(points[0]['label'])}) "
            f"to {format_number(values[-1])} ({plain(points[-1]['label'])}). "
            f"The highest was {extreme(max(values))} and the lowest was {extreme(min(values))}.{left_out}")


def describe_unusual_values(metrics: Dict[str, Any]) -> str:
    if not metrics['variables']:
        return "There aren't enough numbers to check for unusual values."
    columns: Dict[str, List[Dict[str, Any]]] = {}
    for item in metrics['outliers']:
        columns.setdefault(item['column'], []).append(item)
    if not columns:
        return "No unusual values found. I can't check columns where most values are the same, or with fewer than 4 numbers."
    lines = []
    for column, items in columns.items():
        total = items[0]['total_outliers']
        more = f', and {total - len(items):,} more' if total > len(items) else ''
        shown = ', '.join(f"row {item['row']}: {format_number(item['value'])}" for item in items)
        lines.append(f"- '{plain(column)}': {total:,} found ({shown}{more}). Usual range: {format_number(items[0]['lower_bound'])} to {format_number(items[0]['upper_bound'])}.")
    return 'Unusual values, far from the rest of their column:\n' + '\n'.join(lines)


def whole(value: Any) -> Any:
    return int(value) if isinstance(value, float) and value.is_integer() else value


def write_trends(sheets: Sheets, args: Dict[str, Any], done: List[str]) -> Reply:
    missing = missing_note(args)
    asked, where = one_line(args.get('table')).strip('"').casefold(), str(args.get('where') or '').strip()
    table = next((name for name in sheets.tables if name.casefold() == asked), None)
    try:
        if table is None:
            raise QueryError(f'there is no table {asked}')
        condition = f' WHERE {where}' if where else ''
        sql = f'SELECT rowid FROM {quote(table)}{condition}'
        if sql in done:
            return Reply([], missing=missing)
        found = sheets.run(sql, ALL_ROWS)
        columns = [column for column in sheets.columns if column.table == table]
        values = sheets.run(f"SELECT rowid, {', '.join(column.quoted for column in columns)} FROM {quote(table)}{condition}", ALL_ROWS).rows
    except QueryError as error:
        return Reply([], missing=missing, errors=[f'find_trends on {asked} where {where}\nfailed: {error}'], unanswered=1, columns=loaded_columns(sheets))
    label = file_label(sheets, table)
    chosen = f' where {plain(where)}' if where else ''
    unsure = unsure_order(sql, found)
    if unsure:
        return Reply([unsure], missing=missing, done=[sql])
    if not values:
        return Reply([f'No rows match{chosen} in {label}.'], missing=missing, done=[sql])
    kept = [{'_row_num': row[0], **{column.label: whole(value) for column, value in zip(columns, row[1:])}} for row in values]
    metrics = analyze_spreadsheet_data(structured_rows=kept)
    measured = {metrics['target_metric'], *(variable['name'] for variable in metrics['variables'])}
    warnings = [*(note for column in columns if column.label in measured for note in currency_note([column])), *doubts(sql, found)]
    checked = f"I checked {'the 1 row' if len(kept) == 1 else f'all {len(kept):,} rows'}{chosen} in {label}."
    return Reply([*dict.fromkeys(warnings), describe_unusual_values(metrics), describe_trend(kept, metrics), checked], missing=missing, done=[sql])
