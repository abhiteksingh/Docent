import re
import sqlite3
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.app.workspaces.base import BaseWorkspace
from backend.app.workspaces.spreadsheet_analytics.engine import MONTH_NAME, MONTHS, has_unclear_dates, is_empty, is_label_column, read_dates, read_numbers

MAX_RESULT_ROWS = 50
ALL_ROWS = 100_000
MAX_SECONDS = 2
MAX_SQL_LENGTH = 10_000
MAX_VALUE_LENGTH = 1_000_000
MAX_NAME_LENGTH = 100
MAX_COLUMNS = 1_900
DATE_SHAPE = r'\d[^\w]+\d|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|\d{8}'
UNIT_SYMBOLS = r'[$€£%]'
PERIOD_SHAPE = r'0*(?:month|week|wk|w|quarter|qtr|q|day|d)0*|0:0(?::0)?'
NUMBERS_ONLY = 'sum, avg and median only work on number columns'


class QueryError(Exception):
    pass


@dataclass
class Column:
    table: str
    name: str
    label: str
    kind: str = 'text'
    is_label: bool = False
    units: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    unclear: bool = False
    ordered: bool = False
    circular: bool = False
    capitals: List[str] = field(default_factory=list)
    mixed: bool = False
    empty: int = 0
    date_format: str = ''
    examples: List[str] = field(default_factory=list)
    more_values: bool = False

    @property
    def quoted(self) -> str:
        return quote(self.name)


@dataclass
class Result:
    columns: List[str]
    rows: List[tuple]
    more: bool
    tables: List[str]
    used: List[Column]


class Total:
    average = False

    def __init__(self):
        self.total, self.count = Decimal(0), 0

    def add(self, value: Any, sign: int) -> None:
        if value is None:
            return
        if not isinstance(value, (int, float)):
            raise ValueError(NUMBERS_ONLY)
        self.total += sign * (Decimal(int(value)) if float(value).is_integer() else Decimal(f'{value:.15g}'))
        self.count += sign

    def step(self, value: Any) -> None:
        self.add(value, 1)

    def inverse(self, value: Any) -> None:
        self.add(value, -1)

    def value(self) -> Optional[float]:
        if not self.count:
            return None
        return float(self.total / self.count if self.average else self.total)

    finalize = value


class Average(Total):
    average = True


class Median:
    def __init__(self):
        self.values = []

    def step(self, value: Any) -> None:
        if value is None:
            return
        if not isinstance(value, (int, float)):
            raise ValueError(NUMBERS_ONLY)
        self.values.append(value)

    def finalize(self) -> Optional[float]:
        return statistics.median(self.values) if self.values else None


def without_zero(first: Any, *others: Any) -> Any:
    found = first if first is not None else next((value for value in others if value is not None), None)
    return None if first is None and found == 0 else found


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def unique_name(name: str, taken: Set[str]) -> str:
    candidate, number = name, 2
    while candidate.casefold() in taken:
        candidate, number = f'{name}_{number}', number + 1
    taken.add(candidate.casefold())
    return candidate


def table_name(table: Dict[str, Any], taken: Set[str]) -> str:
    source = table.get('sheet') or table['filename'].rsplit('.', 1)[0]
    name = re.sub(r'\W+', '_', source).strip('_')[:MAX_NAME_LENGTH] or 'Sheet'
    return unique_name(f'Sheet_{name}' if name.casefold().startswith('sqlite') else name, taken)


def column_name(label: str, taken: Set[str]) -> str:
    name = BaseWorkspace.sanitize_untrusted_text(' '.join(label.replace('\0', ' ').split()))
    return unique_name(name[:MAX_NAME_LENGTH] or 'Column', taken)


def mostly(some: int, every: int) -> bool:
    return every > 0 and some * 5 >= every * 4


def holds_numbers(numbers: Dict[str, float], counts: Counter) -> bool:
    if any(cell[0] == '0' and re.fullmatch(r'0\d+', cell) or abs(number) >= 2 ** 53 for cell, number in numbers.items()):
        return False
    if mostly(sum(counts[cell] for cell in numbers if len(cell) >= 13 and re.fullmatch(r'\d{13,}', cell)), counts.total()):
        return False
    return mostly(sum(counts[cell] for cell in numbers), counts.total())


@lru_cache(maxsize=10_000)
def order_key(text: str) -> Tuple[str, tuple, str]:
    text = text.casefold()
    parts = re.findall(rf'{MONTH_NAME}|(\d+)', text[:MAX_NAME_LENGTH])
    numbers = [int(number) for *_, number in parts if number]
    years = [number for number in numbers if 1900 <= number < 2100]
    months = [MONTHS.index(name) for name, *_ in parts if name]
    shape = re.sub(r'[^\w:]+|_', '', re.sub(r'\d+', '0', re.sub(MONTH_NAME, 'month', text)))
    if not years and re.fullmatch('0?(?:quarter|qtr|q)0+', shape):
        numbers.sort(reverse=True)
    key = (*years, *months, *(number for number in numbers if number not in years))
    return shape, key, '' if re.fullmatch(PERIOD_SHAPE, shape) else text


def has_order(cells: List[str]) -> bool:
    patterns = {re.sub(r'\d+', '0', cell) for cell in cells}
    return len({shape for shape, _, _ in map(order_key, patterns)}) == 1 and all(key for _, key, _ in map(order_key, patterns))


def starts_again(cells: List[str]) -> bool:
    if order_key(cells[0])[2]:
        return False
    keys = list(dict.fromkeys(map(order_key, cells)))
    if any(rest or len(key) != 1 or ':' in shape for shape, key, rest in keys):
        return False
    return sum(later < earlier for earlier, later in zip(keys, keys[1:])) == 1 and keys[-1] < keys[0]


def keep_decimals(sql: str) -> str:
    def fix(match: re.Match) -> str:
        return '*1.0/' if match[0] == '/' else match[0]
    skipped = r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|--[^\n]*|/\*.*?\*/|(?:\+\s*2|-\s*1)\s*\)\s*/(?=\s*3(?![\d.]))"""
    return re.sub(rf'{skipped}|/', fix, sql, flags=re.DOTALL)


def read_days(counts: Counter, heading: str) -> Optional[Dict[str, str]]:
    written = [cell for cell in counts if re.search(r'\d', cell)]
    if not mostly(sum(counts[cell] for cell in written), counts.total()):
        return None
    if not all(re.search(DATE_SHAPE, cell, re.IGNORECASE) for cell in written):
        return None
    dates = read_dates(written, with_times=True, column=heading)
    if not dates or not dates[1]:
        return None
    days = {}
    for cell, key in dates[0].items():
        days[cell] = '-'.join(f'{part:02d}' for part in key[:3])
        if len(key) > 3:
            hour, minute, second = key[3]
            days[cell] += f' {hour:02d}:{minute:02d}:' + f'{second:09.6f}'.rstrip('0').rstrip('.')
    return days


class Sheets:
    def __init__(self, rows: List[dict], tables: List[Dict[str, Any]]):
        self.tables: Dict[str, Dict[str, Any]] = {}
        self.columns: List[Column] = []
        self._pages: Dict[int, str] = {}
        self._db = sqlite3.connect(':memory:', check_same_thread=False)
        self._db.create_collation('IN_ORDER', self._compare)
        self._mismatch = ''
        taken: Set[str] = set()
        for table in tables:
            self._load(table_name(table, taken), table, rows[table['start']:table['end']])
        self._pages = dict(self._db.execute('SELECT rootpage, name FROM sqlite_schema'))
        self._lock_down()

    def close(self) -> None:
        self._db.close()

    def _compare(self, first: str, second: str) -> int:
        key, other = order_key(first), order_key(second)
        if key[0] != other[0] and first and second:
            self._mismatch = f"{first[:40]} can't be put in order with {second[:40]}, so write both in the same way"
        return (key > other) - (key < other)

    def _load(self, name: str, table: Dict[str, Any], rows: List[dict]) -> None:
        labels = [label for label in rows[0] if label != '_row_num']
        self.tables[name] = {**table, 'rows': len(rows), 'columns_left_out': len(labels[MAX_COLUMNS:])}
        taken = {'rowid', 'oid', '_rowid_'}
        columns, values = [], [[row['_row_num'] for row in rows]]
        for label in labels[:MAX_COLUMNS]:
            column = Column(table=name, name=column_name(label, taken), label=label)
            values.append(self._read_column(column, [None if is_empty(row.get(label)) else str(row[label]).strip() for row in rows]))
            columns.append(column)
        self.columns += columns
        fields = ', '.join(f"{column.quoted} COLLATE {'IN_ORDER' if column.ordered else 'NOCASE'}" for column in columns)
        places = ', '.join(['rowid', *(column.quoted for column in columns)])
        self._db.execute(f'CREATE TABLE {quote(name)} ({fields})')
        self._db.executemany(f"INSERT INTO {quote(name)} ({places}) VALUES ({', '.join('?' * len(values))})", zip(*values))

    @staticmethod
    def _read_column(column: Column, cells: List[Optional[str]]) -> List[Any]:
        written = Counter(cell for cell in cells if cell is not None)
        counts = Counter({cell: count for cell, count in written.items() if cell.casefold() != 'none'})
        distinct = list(counts)
        column.empty = len(cells) - counts.total()
        numbers = read_numbers(distinct)
        values: Dict[str, Any] = {}
        if holds_numbers(numbers, counts):
            column.kind, values = 'number', numbers
            column.is_label = is_label_column(column.label, list(numbers.values()))
            column.units = sorted({symbol for cell in distinct for symbol in re.findall(UNIT_SYMBOLS, cell)})
        elif days := read_days(counts, column.label):
            column.kind, values = 'date', days
            column.date_format = 'YYYY-MM-DD HH:MM:SS'[:max(map(len, days.values()))]
        elif any(re.search(DATE_SHAPE, cell, re.IGNORECASE) for cell in distinct) and (
                has_unclear_dates(distinct) or all(re.fullmatch(rf'{MONTH_NAME}\W+\d\d', cell, re.IGNORECASE) for cell in distinct) and not read_dates(distinct)):
            column.unclear = True
        else:
            column.ordered = has_order(distinct)
            if not column.ordered or order_key(distinct[0])[2]:
                counts, distinct, column.empty = written, list(written), len(cells) - written.total()
                column.ordered = has_order(distinct)
            column.circular = column.ordered and starts_again(distinct)
            column.mixed = len(numbers) < len(distinct) and sum(counts[cell] for cell in numbers) * 5 > counts.total()
        shown = distinct if column.kind == 'text' and len(distinct) <= 12 else distinct[:3]
        column.examples = [' '.join(cell.split())[:40] for cell in shown]
        column.more_values = len(distinct) > len(shown)
        if column.kind == 'text':
            first: Dict[str, str] = {}
            column.capitals = next(([first[cell.casefold()], cell] for cell in distinct if first.setdefault(cell.casefold(), cell) != cell), [])
            return [cell if cell in counts else None for cell in cells]
        column.skipped = [cell for cell in cells if cell in counts and cell not in values]
        return [values.get(cell) for cell in cells]

    def _lock_down(self) -> None:
        for name, kind in (('sum', Total), ('total', Total), ('avg', Average)):
            self._db.create_window_function(name, 1, kind)
        self._db.create_aggregate('median', 1, Median)
        self._db.create_function('without_zero', -1, without_zero, deterministic=True)
        self._db.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
        self._db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        self._db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_LENGTH)
        self._db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_LENGTH)
        self._db.set_authorizer(self._allow)

    def _allow(self, action: int, first: Optional[str], *_: Any) -> int:
        allowed = action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION) or action == sqlite3.SQLITE_READ and first in self.tables
        return sqlite3.SQLITE_OK if allowed else sqlite3.SQLITE_DENY

    def _reads(self, sql: str) -> Tuple[List[str], List[Column]]:
        opened, places = {}, set()
        for _, step, first, second, *_ in self._db.execute(f'EXPLAIN {sql}'):
            if step == 'OpenRead':
                opened[first] = self._pages[second]
            elif step == 'Column' and first in opened:
                places.add((opened[first], second))
        used = []
        for name in self.tables:
            used += [column for place, column in enumerate(c for c in self.columns if c.table == name) if (name, place) in places]
        return [name for name in self.tables if name in opened.values()], used

    def run(self, sql: Any, limit: int = MAX_RESULT_ROWS) -> Result:
        if not isinstance(sql, str) or not sql.strip():
            raise QueryError('the query is empty')
        sql, self._mismatch = keep_decimals(sql), ''
        end = time.monotonic() + MAX_SECONDS
        self._db.set_progress_handler(lambda: time.monotonic() > end, 10_000)
        try:
            tables, used = self._reads(sql)
            cursor = self._db.execute(sql)
            if cursor.description is None:
                raise QueryError('only SELECT queries can be used')
            rows = cursor.fetchmany(limit + 1)
            names = [column[0] for column in cursor.description]
            cursor.close()
            if self._mismatch and re.search(r'[<>]|\bbetween\b', sql.replace('<>', ''), re.IGNORECASE):
                raise QueryError(self._mismatch)
        except (sqlite3.Error, sqlite3.Warning, UnicodeError, OverflowError) as error:
            message = str(error)
            if 'interrupted' in message:
                message = 'the query took too long'
            elif 'user-defined aggregate' in message:
                message = NUMBERS_ONLY
            raise QueryError(message or type(error).__name__) from error
        return Result(columns=names, rows=rows[:limit], more=len(rows) > limit, tables=tables, used=used)

    def fills_with_zero(self, sql: str, result: Result) -> bool:
        without = re.sub(r'\b(?:coalesce|ifnull)(?=\s*\()', 'without_zero', sql, flags=re.IGNORECASE)
        try:
            return without != sql and self.run(without).rows != result.rows
        except QueryError:
            return True

    def count_new(self, queries: List[str], earlier: List[str]) -> int:
        try:
            seen = [(result.rows, result.used, result.tables) for result in map(self.run, earlier)]
            return sum((result.rows, result.used, result.tables) not in seen for result in map(self.run, queries))
        except QueryError:
            return 0

    def rows_behind(self, sql: str, claims: Any, tables: List[str]) -> Dict[str, List[int]]:
        named = {table.casefold(): table for table in self.tables}
        try:
            rows, parts = {}, []
            for claim in claims if isinstance(claims, list) else []:
                table, where = named[str(claim['table']).casefold()], str(claim.get('where') or '').strip()
                found = self.run(f'SELECT rowid FROM {quote(table)}' + (f' WHERE {where}' if where else ''), ALL_ROWS).rows
                rows[table] = [row[0] for row in found]
                if where:
                    parts.append(f"{quote(table)} AS (SELECT * FROM main.{quote(table)} WHERE rowid IN ({','.join(map(str, rows[table]))}))")
            if set(rows) != set(tables) or not all(rows.values()):
                return {}
            if parts:
                own_parts = re.match(r'\s*WITH\b', sql, re.IGNORECASE)
                again = f"WITH {', '.join(parts)}" + (f', {sql[own_parts.end():]}' if own_parts else f' {sql}')
                self._db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_VALUE_LENGTH)
                if self.run(again, ALL_ROWS).rows != self.run(sql, ALL_ROWS).rows:
                    return {}
            return rows
        except (QueryError, KeyError, TypeError, AttributeError):
            return {}
        finally:
            self._db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_LENGTH)

    def describe(self, limit: int = 6000) -> str:
        limit -= 40
        parts = []
        for place, (name, table) in enumerate(self.tables.items()):
            share = (limit - sum(len(part) + 2 for part in parts)) // (len(self.tables) - place)
            parts.append(self._describe_table(name, table, share))
        kept = []
        for part in parts:
            if sum(len(other) + 2 for other in kept) + len(part) > limit:
                kept.append(f'{len(parts) - len(kept)} more tables, not listed')
                break
            kept.append(part)
        return '\n\n'.join(kept)

    def _describe_table(self, name: str, table: Dict[str, Any], limit: int) -> str:
        source = f"{table['filename']} → {table['sheet']}" if table.get('sheet') else table['filename']
        source = BaseWorkspace.sanitize_untrusted_text(' '.join(source.split()))[:MAX_NAME_LENGTH]
        heading = f"Table {quote(name)}, {table['rows']:,} rows, from {source}"
        if table['columns_left_out']:
            heading += f". The last {table['columns_left_out']:,} columns weren't loaded"
        columns = [column for column in self.columns if column.table == name]
        lines = [self._describe_column(column) for column in columns]
        if len(heading) + sum(len(line) + 1 for line in lines) > limit:
            lines = [f'  {column.quoted} ({column.kind})' for column in columns]
        room = limit - len(heading) - 30
        shown = []
        for line in lines:
            room -= len(line) + 1
            if room < 0:
                shown.append(f'  and {len(lines) - len(shown):,} more columns')
                break
            shown.append(line)
        return '\n'.join([heading, *shown])

    @staticmethod
    def _describe_column(column: Column) -> str:
        kind = column.kind
        if kind == 'number':
            kind += f", shown in {' and '.join(column.units)}" if column.units else ', no unit shown'
            kind += ', stored as a plain number'
        elif kind == 'date':
            kind += f', stored as {column.date_format}'
        elif column.unclear:
            kind += ', dates in an unclear order'
        elif column.ordered:
            kind += ', sorts by the months and numbers in it'
        elif column.mixed:
            kind += ', mixes numbers and words'
        empty = ', some empty' if column.empty else ''
        examples = BaseWorkspace.sanitize_untrusted_text(', '.join(column.examples))
        return f"  {column.quoted} ({kind}{empty}): written as {examples or 'nothing'}{', ...' if column.more_values else ''}"
