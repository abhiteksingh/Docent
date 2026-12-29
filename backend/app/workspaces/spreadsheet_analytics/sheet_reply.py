import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.app.workspaces.spreadsheet_analytics.engine import compact_rows
from backend.app.workspaces.spreadsheet_analytics.sheet_sql import MAX_RESULT_ROWS, Column, QueryError, Result, Sheets

MAX_QUERIES = 8
MAX_SHOWN_COLUMNS = 20
MAX_NOTE_LENGTH = 300
MAX_LISTED_TABLES = 3
ZERO_NOTE = "Missing values were counted as 0 here. If any of them is really unknown, this answer may be wrong."

QUERY_TOOL = {
    'type': 'function',
    'function': {
        'name': 'query_sheets',
        'description': 'Runs read-only SQLite queries on the sheets. Use it for every question whose answer comes from the rows.',
        'parameters': {
            'type': 'object',
            'properties': {
                'missing': {
                    'type': 'array', 'items': {'type': 'string'},
                    'description': 'Facts the answer needs that neither a column nor the question gives, such as a rate, a target or a fact about the business. '
                                   'Check this first and never invent one. Empty if nothing is missing.'},
                'unit_asked': {
                    'type': 'string',
                    'description': "The currency or unit of measure the question names for the answer, in the user's words, such as 'yen' or 'miles'. "
                                   'Percent is not one. Empty if it names none.'},
                'choices': {
                    'type': 'string',
                    'description': "Anything you did that the question didn't say and that changes the answer, in a few plain words, such as "
                                   "'discounts taken off' or 'used the paid amount, not the full amount'. Empty if there are none."},
                'meaning': {
                    'type': 'string',
                    'description': 'One short sentence for the user: what you worked out, from which columns, and how you read any word that could mean two things.'},
                'queries': {
                    'type': 'array',
                    'description': 'One SELECT for each part of the question. If something is missing, only the closest figure the sheet does have.',
                    'items': {
                        'type': 'object',
                        'properties': {
                            'sql': {'type': 'string'},
                            'rows': {
                                'type': 'array', 'description': 'The rows the result is based on, for each table used.',
                                'items': {
                                    'type': 'object',
                                    'properties': {'table': {'type': 'string'}, 'where': {'type': 'string', 'description': 'The WHERE condition alone. Empty for every row.'}},
                                    'required': ['table', 'where']}}},
                        'required': ['sql', 'rows']}}},
            'required': ['missing', 'unit_asked', 'choices', 'meaning', 'queries']}}}

QUERY_RULES = """- Finish the maths in SQL, so the result is the final answer and not only the numbers behind it.
- Use the plain reading of the question. Don't subtract, exclude or adjust anything the user didn't ask for.
- Read only the columns the answer needs, and never *. Put column names in double quotes.
- When two columns could fit, use the one whose name is closest to the user's words.
- If the sheets can answer only part of the question, still query that part and name what the rest needs in missing.
- Give results short, plain names that are true for the values in them. Return the name and the value that answer the question, not only one.
- In a formula, one empty cell makes the whole result empty. Use coalesce(x, 0) only where empty plainly means none, such as nothing paid or no discount. Where the value is just not known, such as a cost, leave that row out. Never use it inside avg, median, min or max.
- Dividing always keeps the decimals. For whole units, such as full boxes, use floor().
- If several share the highest, lowest or last place, return all of them.
- median(x) is available, and rowid is the row number in Excel."""


@dataclass
class Reply:
    parts: List[str]
    missing: List[str] = field(default_factory=list)
    sources: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    done: List[str] = field(default_factory=list)
    unanswered: int = 0
    columns: str = ''

    @property
    def text(self) -> str:
        failed = [f"I couldn't work {'out part of this' if self.done else 'this out'}. Please try asking it another way."] if self.unanswered else []
        return '\n\n'.join([*self.missing, *self.parts, *failed, *([self.columns] if self.columns and not self.done else [])])

    def add(self, other: 'Reply') -> 'Reply':
        return Reply(
            parts=self.parts + other.parts, missing=self.missing + other.missing,
            sources=self.sources + [source for source in other.sources if source not in self.sources],
            errors=self.errors + other.errors, done=self.done + other.done, unanswered=self.unanswered + other.unanswered, columns=self.columns or other.columns)


def one_line(value: Any, limit: int = MAX_NOTE_LENGTH) -> str:
    text = ' '.join(value.split()) if isinstance(value, str) else ''
    return text if len(text) <= limit else text[:limit] + '…'


def plain(value: Any) -> str:
    return re.sub(r'([\\`*_\[\]<>|~])', r'\\\1', one_line(str(value), 200))


def show(value: Any, copied: Optional[Column] = None) -> str:
    if value is None:
        return 'empty'
    if not isinstance(value, (int, float)):
        return plain(value)
    if abs(value) < 1e-9:
        return '0'
    if float(value).is_integer():
        return f'{value:.0f}' if copied and (copied.is_label or abs(value) < 10_000) else f'{value:,.0f}'
    return f'{value:,.2f}' if abs(value) >= 1 else f'{value:.4g}'


def show_result(result: Result) -> str:
    names = [name.replace('_', ' ') for name in result.columns]
    copied = [next((column for column in result.used if name.casefold() == column.label.replace('_', ' ').casefold() and column.kind == 'number' and not column.units), None)
              for name in names]
    rows = [[show(value, column) for value, column in zip(row, copied)] for row in result.rows]
    names = [plain(name) for name in names]
    if len(rows) == 1:
        lines = [f'**{name}: {value}**' for name, value in zip(names, rows[0])][:MAX_SHOWN_COLUMNS]
        text = lines[0] if len(lines) == 1 else '\n'.join(f'- {line}' for line in lines)
    else:
        table = [names, ['---'] * len(names), *rows]
        text = '\n'.join(f"| {' | '.join(line[:MAX_SHOWN_COLUMNS])} |" for line in table)
    if result.more:
        text += f'\n\nOnly the first {MAX_RESULT_ROWS} rows are shown.'
    if len(names) > MAX_SHOWN_COLUMNS:
        text += f'\n\nOnly the first {MAX_SHOWN_COLUMNS} columns are shown.'
    return text


def mention(column: Column) -> str:
    name = re.escape(column.quoted) + (rf'|\b{re.escape(column.name)}\b' if column.name.isidentifier() else '')
    return rf'(?:(?:"[^"]+"|\w+)\.)?(?:{name})'


def only_shown(sql: str, column: Column) -> bool:
    uses = len(re.findall(mention(column), sql, re.IGNORECASE))
    copies = len(re.findall(rf'(?:\bselect|,)\s*{mention(column)}(?=\s*,|\s+from\b)', sql, re.IGNORECASE))
    return uses == copies and not re.search(r'\border\s+by\b|\bover\b|\bwith\b|\(\s*select\b', sql, re.IGNORECASE)


def unsure_order(sql: str, result: Result) -> Optional[str]:
    for column in result.used:
        if column.unclear and not only_shown(sql, column):
            return f'I can\'t be sure of the time order in "{plain(column.label)}", so I haven\'t answered this. Dates that start with the year, such as 2026-03-15, work.'
    return None


def currency_note(columns: List[Column]) -> List[str]:
    shown = {symbol: column.label for column in columns for symbol in column.units if symbol != '%'}
    if len(shown) < 2:
        return []
    return [f"These figures mix {' and '.join(sorted(shown))} ({', '.join(plain(label) for label in dict.fromkeys(shown.values()))}). "
            "I haven't converted anything, so please don't rely on totals or comparisons."]


def doubts(sql: str, result: Result) -> List[str]:
    found = currency_note(result.used)
    for column in result.used:
        used = mention(column)
        if column.circular and re.search(r'\border\s+by\b|\b(?:min|max|between|over)\b|[<>]', sql, re.IGNORECASE):
            found.append(f'"{plain(column.label)}" has no year and starts again in your sheet. I treated it as one year.')
        if column.capitals and not only_shown(sql, column):
            found.append(f'"{plain(column.label)}" has values that differ only in capitals, such as {" and ".join(map(plain, column.capitals))}. I treated them as the same.')
        maths = rf'[*/+-]\s*(?:(?:coalesce|ifnull|abs|round)\s*\(\s*)*{used}|{used}\s*(?:,\s*0\s*\)\s*)?[*/+%-]|\bcast\s*\((?:\s*\w+\s*\()*\s*{used}'
        if column.kind == 'text' and re.search(maths, sql, re.IGNORECASE):
            found.append(f'"{plain(column.label)}" holds text. Any cell that isn\'t a plain number may have counted as 0, so please check this answer.')
    return found


def unit_note(asked: Any, question: str, used: List[Column]) -> Optional[str]:
    unit = one_line(asked, 40)
    if not unit or unit.casefold() not in question.casefold() or re.fullmatch(r'%|per ?cent(age)?', unit, re.IGNORECASE):
        return None
    symbols = sorted({symbol for column in used for symbol in column.units} - {'%'})
    if symbols == [unit]:
        return None
    if symbols:
        return f"Your sheet shows these figures in {' and '.join(symbols)}. I haven't converted anything."
    return f"Your sheet doesn't say what unit these figures are in, so I can't confirm they are in {plain(unit)}."


def skipped_note(column: Column, zeros: bool) -> str:
    kind, count = 'number' if column.kind == 'number' else 'date', len(column.skipped)
    examples = ', '.join(f'"{plain(cell)[:40]}"' for cell in list(dict.fromkeys(column.skipped))[:3])
    if count == 1:
        return f'The column "{plain(column.label)}" has 1 cell that isn\'t a {kind} ({examples})' + ('.' if zeros else ', so it couldn\'t be counted.')
    return f'The column "{plain(column.label)}" has {count:,} cells that aren\'t {kind}s ({examples})' + ('.' if zeros else ', so they couldn\'t be counted.')


def file_label(sheets: Sheets, table: str) -> str:
    source = sheets.tables[table]
    same_name = any(other['filename'] == source['filename'] and other['file_index'] != source['file_index'] for other in sheets.tables.values())
    label = f"{source['filename']} → {source['sheet']}" if source.get('sheet') else source['filename']
    return plain(label) + (f" (file {source['file_index']})" if same_name else '')


def loaded_columns(sheets: Sheets) -> str:
    lines = []
    for table in list(sheets.tables)[:MAX_LISTED_TABLES]:
        names = [plain(column.label) for column in sheets.columns if column.table == table]
        lines.append(f"- {file_label(sheets, table)}: {', '.join(names[:MAX_SHOWN_COLUMNS])}{' and more' if len(names) > MAX_SHOWN_COLUMNS else ''}")
    if len(sheets.tables) > MAX_LISTED_TABLES:
        lines.append(f'- and {len(sheets.tables) - MAX_LISTED_TABLES:,} more sheets')
    return 'Here is what your data has:\n' + '\n'.join(lines)


def missing_note(args: Dict[str, Any]) -> List[str]:
    missing = args.get('missing') if isinstance(args.get('missing'), list) else [args.get('missing')]
    missing = [plain(item) for item in missing[:5] if one_line(item)]
    return [f"Your data doesn't have: {', '.join(missing)}."] if missing else []


def row_sources(sheets: Sheets, query: Dict[str, Any], result: Result) -> List[Dict[str, Any]]:
    sources, places = [], list(sheets.tables)
    for table, numbers in sheets.rows_behind(query['sql'], query.get('rows'), result.tables).items():
        used = [column for column in result.used if column.table == table]
        amounts = [column for column in used if column.kind == 'number']
        column = (amounts or used or [None])[0] if len(amounts) < 2 else None
        sources.append({
            'type': 'rows', 'table': places.index(table), 'filename': sheets.tables[table]['filename'], 'sheet': sheets.tables[table].get('sheet'),
            'label': None, 'column': column.label if column else None, 'count': len(numbers), 'rows': compact_rows(numbers)})
    return sources


def used_column(column: Column) -> str:
    return plain(column.label) + (f' ({column.empty:,} empty)' if column.kind == 'number' and column.empty else '')


def write_reply(sheets: Sheets, args: Any, question: str, done: List[str]) -> Reply:
    args = args if isinstance(args, dict) else {}
    queries = args.get('queries') if isinstance(args.get('queries'), list) else []
    missing, notes = missing_note(args), []
    answers, warnings, errors, sources, used, tables, worked, zeros = [], [], [], [], [], [], [], False
    for query in queries[:MAX_QUERIES]:
        sql = query.get('sql') if isinstance(query, dict) else None
        if isinstance(sql, str) and sql in done + worked:
            continue
        try:
            result = sheets.run(sql)
        except QueryError as error:
            errors.append(f'{one_line(sql, 2_000)}\nfailed: {error}')
            continue
        worked.append(sql)
        used += [column for column in result.used if column not in used]
        tables += [table for table in result.tables if table not in tables]
        unsure = unsure_order(sql, result)
        if unsure:
            answers.append(unsure)
        elif all(value is None for row in result.rows for value in row):
            answers.append('Nothing in your sheet matches, so there is nothing to work out.')
        else:
            answers.append(show_result(result))
            warnings += [doubt for doubt in doubts(sql, result) if doubt not in warnings]
            zeros = zeros or sheets.fills_with_zero(sql, result)
            sources += [source for source in row_sources(sheets, query, result) if source not in sources]

    if not queries and not missing:
        errors.append('no query was given')
    choices = one_line(args.get('choices')).rstrip('.')
    if choices and (answers or not done) and choices.casefold() not in ('none', 'n/a'):
        notes.append(f'Please note: {plain(choices)}.')
    unit = unit_note(args.get('unit_asked'), question, used) if used else None
    parts = [*notes, *([unit] if unit else []), *warnings, *([ZERO_NOTE] if zeros else []), *answers]
    if len(queries) > MAX_QUERIES:
        parts.append(f'I only answered the first {MAX_QUERIES} parts, because there were too many at once.')
    if answers and one_line(args.get('meaning')):
        parts.append(f"How I read it: {plain(one_line(args['meaning']))}")
    if tables:
        listed = [(', '.join(used_column(column) for column in used if column.table == table) or 'whole rows', file_label(sheets, table)) for table in tables]
        parts.append('Used: ' + '; '.join(f'{columns} from {label}' for columns, label in listed))
    parts += [skipped_note(column, zeros) for column in used if column.skipped]
    return Reply(parts, missing=missing, sources=sources, errors=errors, done=worked, unanswered=len(errors), columns=loaded_columns(sheets))
