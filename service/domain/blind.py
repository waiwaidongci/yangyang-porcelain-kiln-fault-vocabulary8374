"""Blind proof sheets, circled rounds, and privacy-preserving bulletins.

A proof sheet (底稿) freezes the intersection of two vocabulary generations for
one lookup.  Every card that both generations answer occupies exactly one slot;
the slot records whether the canonical defect or the review action changed.
Because the slot list is frozen, the changed share never depends on the display
page, on the temperature scale used in the request, or on later publications.

A blind round (盲评) circles a subset of the sheet's cards and keeps that subset
fixed for the whole round.  A bulletin issue (公报) prints the exact count of
changed cards for a chosen subset of the offered columns and leaves every other
column blank.

Privacy model: a column is a set of cards and prints the number of changed cards
among them.  A reader knows each column's card set and that every card is either
changed or unchanged.  Across every issue of the same round, each circled card
must keep both possibilities consistent with all printed numbers.  Non-circled
cards are treated as public, so subtracting their known contribution is
conservative: a layout accepted here is safe for a reader who knows less.

Layouts meet both sides' minimum column counts first; among the safe layouts the
kiln side's printed column count is maximised, then the proofreader side's, with
a stable column-name order breaking ties.  A dominated layout is never printed.
A rejected submission persists nothing, so the columns stay available.
"""
import json
from math import gcd
import re

from ..codec import encode, payload_hash
from ..errors import ServiceError
from . import intake, projection, semantics

KILN = 'kiln'
PROOF = 'proof'
PARTIES = (KILN, PROOF)

MAX_CIRCLED = 12
MAX_COLUMNS = 16
LABEL = re.compile(r'[^\x00-\x1f\x7f]{1,128}\Z')


# ---------------------------------------------------------------------------
# Small admission helpers


def label(value, field):
    if not isinstance(value, str):
        raise ValueError(f'{field} must be a string identifier')
    value = value.strip()
    if not LABEL.fullmatch(value):
        raise ValueError(f'{field} must contain 1–128 printable characters')
    return value


def identifier(value, field):
    return intake.identifier(value, field)


PROOF_WORDS = ('proof', 'proofreader', 'family', 'word', 'reader', '校对', '词族', '校样', '术语')
KILN_WORDS = ('kiln', 'process', 'phase', 'firing', 'worker', '工序', '窑工', '窑', '烧成')


def party(value, hint=''):
    """Classify a column as the kiln (process) side or the proof (family) side.

    An explicit value is matched whole, so a column named "term-of-art" is not
    mistaken for the proof side.  Hints built from the column id and name are
    matched by substring, mirroring how operators name their columns.
    """
    if value is not None:
        tokens = set(re.split(r'[^0-9a-z一-鿿]+', str(value).casefold()))
        if tokens & set(PROOF_WORDS):
            return PROOF
        if tokens & set(KILN_WORDS):
            return KILN
        if value is not None and not hint:
            raise ValueError(f'unknown column party: {value}')
    text = f'{hint or ""}'.casefold()
    if any(word in text for word in PROOF_WORDS):
        return PROOF
    if any(word in text for word in KILN_WORDS):
        return KILN
    if value is None:
        return KILN
    raise ValueError(f'unknown column party: {value}')


def pick(data, names, default=None):
    if not isinstance(data, dict):
        raise ValueError('expected an object')
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    lowered = {str(key).strip().casefold().replace('-', '_').replace(' ', '_'): value
               for key, value in data.items()}
    for name in names:
        key = str(name).strip().casefold().replace('-', '_').replace(' ', '_')
        if key in lowered and lowered[key] is not None:
            return lowered[key]
    return default


def _card_list(value, field):
    if value is None:
        raise ValueError(f'{field} is required')
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise ValueError(f'{field} must be a list of card identifiers')
    result, seen = [], set()
    for item in value:
        if isinstance(item, dict):
            item = item.get('id') or item.get('card') or item.get('card_id')
        card = identifier(item, f'{field} entry')
        if card not in seen:
            seen.add(card)
            result.append(card)
    return result


# ---------------------------------------------------------------------------
# Persistence


def setup(db):
    db.execute('''CREATE TABLE IF NOT EXISTS proof_sheet(
        sheet TEXT PRIMARY KEY, from_generation INTEGER NOT NULL,
        to_generation INTEGER NOT NULL, scope TEXT NOT NULL, term TEXT NOT NULL,
        phase TEXT, atmosphere TEXT, temperature_c TEXT, canonical TEXT NOT NULL,
        cards TEXT NOT NULL, total INTEGER NOT NULL, changed INTEGER NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID''')
    db.execute('''CREATE TABLE IF NOT EXISTS blind_round(
        round_id TEXT PRIMARY KEY, sheet TEXT NOT NULL REFERENCES proof_sheet(sheet),
        circled TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID''')
    db.execute('''CREATE TABLE IF NOT EXISTS bulletin_issue(
        issue_no TEXT PRIMARY KEY, round_id TEXT NOT NULL REFERENCES blind_round(round_id),
        sheet TEXT NOT NULL, payload TEXT NOT NULL, digest TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID''')
    db.execute('CREATE INDEX IF NOT EXISTS bulletin_round ON bulletin_issue(round_id,issue_no)')


# ---------------------------------------------------------------------------
# Proof sheets


def _hits(db, number, prepared):
    rows = projection.view(db, number, prepared['scope'])
    response = semantics.search(rows, prepared)
    return {row['id']: row for row in response['matches']}


def _changed(before, after):
    changed = (before.get('meaning'), before.get('action')) != (after.get('meaning'), after.get('action'))
    detail = {}
    if before.get('meaning') != after.get('meaning'):
        detail['meaning'] = [before.get('meaning'), after.get('meaning')]
    if before.get('action') != after.get('action'):
        detail['action'] = [before.get('action'), after.get('action')]
    return changed, detail


def _canonical(prepared, left, right):
    observed = prepared['temp']
    return {'from_generation': left, 'to_generation': right, 'scope': prepared['scope'],
            'term': prepared['term'], 'phase': prepared['phase'],
            'atmosphere': prepared['atmosphere'],
            'temperature_c': _temp_label(observed)}


def _share(changed, total):
    if total == 0:
        return None
    divisor = gcd(changed, total)
    return f'{changed // divisor}/{total // divisor}'


def _temp_label(value):
    """Keep whole numbers as read so 1050 °C and 1922 °F share one identity."""
    if value is None:
        return None
    return str(int(value)) if value.denominator == 1 else str(value)


def _limit(data, default=12):
    return intake.integer(data.get('limit', default), 'limit', 1, 200)


def _sheet_view(row, limit=None):
    cards = json.loads(row['cards'])
    display = cards if limit is None else cards[:limit]
    changed = row['changed']
    total = row['total']
    return {
        'sheet': row['sheet'],
        'from_generation': row['from_generation'],
        'to_generation': row['to_generation'],
        'scope': row['scope'],
        'term': row['term'],
        'phase': row['phase'],
        'atmosphere': row['atmosphere'],
        'temperature_c': row['temperature_c'],
        'card_ids': [card['id'] for card in cards],
        'changed_cards': [card['id'] for card in cards if card['changed']],
        'unchanged_cards': [card['id'] for card in cards if not card['changed']],
        'cards': display,
        'display_count': len(display),
        'total_count': total,
        'card_count': total,
        'total': total,
        'changed_count': changed,
        'unchanged_count': total - changed,
        'changed_share': [changed, total],
        'share': _share(changed, total),
    }


def _sheet_row(db, sheet):
    row = db.execute('SELECT * FROM proof_sheet WHERE sheet=?', (sheet,)).fetchone()
    if row is None:
        raise ServiceError(404, 'sheet_missing', 'Proof sheet was not found')
    return row


def _sheet_identity(requested, data, prepared, left, right):
    canonical = _canonical(prepared, left, right)
    if requested is not None:
        return identifier(requested, 'sheet'), canonical
    return f'sheet-{payload_hash(canonical)[:16]}', canonical


def open_sheet(db, data):
    left = projection.generation(db, intake.integer(data.get('from_generation'), 'from_generation', 1))
    right = projection.generation(db, intake.integer(data.get('to_generation'), 'to_generation', 1))
    if left > right:
        raise ValueError('from_generation must not be later than to_generation')
    request = data.get('query')
    prepared = semantics.query(request if isinstance(request, dict) else data)
    requested = pick(data, ('sheet', 'sheet_id', 'draft', 'proof_sheet', 'draft_id'))
    sheet, canonical = _sheet_identity(requested, data, prepared, left, right)
    limit = _limit(data)

    former = db.execute('SELECT * FROM proof_sheet WHERE sheet=?', (sheet,)).fetchone()
    if former is not None:
        if json.loads(former['canonical']) != canonical:
            raise ServiceError(409, 'sheet_conflict', 'This proof sheet already covers other versions or conditions')
        return _sheet_view(former, limit)

    before = _hits(db, left, prepared)
    after = _hits(db, right, prepared)
    cards = []
    for entity in sorted(before.keys() & after.keys()):
        old, new = before[entity], after[entity]
        changed, detail = _changed(old, new)
        cards.append({'id': entity, 'changed': changed, 'changes': detail,
                      'before': old, 'after': new})
    total = len(cards)
    changed = sum(1 for card in cards if card['changed'])
    db.execute('''INSERT INTO proof_sheet(sheet,from_generation,to_generation,scope,term,phase,
        atmosphere,temperature_c,canonical,cards,total,changed) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
               (sheet, left, right, prepared['scope'], prepared['term'], prepared['phase'],
                prepared['atmosphere'], canonical['temperature_c'], encode(canonical), encode(cards), total, changed))
    return _sheet_view(_sheet_row(db, sheet), limit)


def read_sheet(db, data):
    requested = pick(data, ('sheet', 'sheet_id', 'draft', 'proof_sheet', 'draft_id'))
    if requested is None:
        left = projection.generation(db, intake.integer(data.get('from_generation'), 'from_generation', 1))
        right = projection.generation(db, intake.integer(data.get('to_generation'), 'to_generation', 1))
        if left > right:
            raise ValueError('from_generation must not be later than to_generation')
        prepared = semantics.query(data.get('query') if isinstance(data.get('query'), dict) else data)
        requested, _ = _sheet_identity(None, data, prepared, left, right)
    return _sheet_view(_sheet_row(db, identifier(requested, 'sheet')), _limit(data))


# ---------------------------------------------------------------------------
# Blind rounds


def _round_view(row):
    circled = json.loads(row['circled'])
    return {'round': row['round_id'], 'round_id': row['round_id'], 'sheet': row['sheet'],
            'circled': circled, 'cards': circled, 'card_ids': circled, 'card_count': len(circled)}


def _round_key(data):
    value = pick(data, ('round', 'round_id', 'batch', 'blind_round', 'blind_id', 'edition'))
    if value is None:
        raise ValueError('round is required')
    return identifier(value, 'round')


def open_round(db, data):
    round_id = _round_key(data)
    sheet = identifier(pick(data, ('sheet', 'sheet_id', 'draft', 'proof_sheet')), 'sheet')
    sheet_row = _sheet_row(db, sheet)
    known = [card['id'] for card in json.loads(sheet_row['cards'])]
    requested = pick(data, ('cards', 'card_ids', 'circled', 'circle', 'selection', 'sample'))
    circled = sorted(_card_list(requested, 'cards')) if requested is not None else sorted(known)
    if not circled:
        raise ValueError('a blind round needs at least one circled card')
    if len(circled) > MAX_CIRCLED:
        raise ValueError(f'a blind round may circle at most {MAX_CIRCLED} cards')
    unknown = [card for card in circled if card not in known]
    if unknown:
        raise ValueError(f'circled cards are not on this sheet: {", ".join(unknown)}')

    former = db.execute('SELECT * FROM blind_round WHERE round_id=?', (round_id,)).fetchone()
    if former is not None:
        if former['sheet'] != sheet:
            raise ServiceError(409, 'round_conflict', 'This round already reads another proof sheet')
        if json.loads(former['circled']) != circled:
            raise ServiceError(409, 'round_conflict', 'The circled cards are fixed for the whole round')
        return _round_view(former)
    db.execute('INSERT INTO blind_round(round_id,sheet,circled) VALUES(?,?,?)',
               (round_id, sheet, encode(circled)))
    return _round_view(db.execute('SELECT * FROM blind_round WHERE round_id=?', (round_id,)).fetchone())


def read_round(db, data):
    row = db.execute('SELECT * FROM blind_round WHERE round_id=?', (_round_key(data),)).fetchone()
    if row is None:
        raise ServiceError(404, 'round_missing', 'Blind round was not found')
    return _round_view(row)


# ---------------------------------------------------------------------------
# Offered columns and minimums


def _normalize_column(raw, default_party, index):
    if not isinstance(raw, dict):
        raise ValueError(f'columns[{index}] must be an object')
    cid = pick(raw, ('id', 'column_id', 'key', 'code', 'column', '栏目', '栏号'))
    cid = label(cid, f'columns[{index}].id') if cid is not None else f'column-{index + 1}'
    name = label(pick(raw, ('title', 'label', 'display_name', 'name', '栏目名', '名称'), cid),
                 f'columns[{index}].name')
    declared = pick(raw, ('party', 'owner', 'side', 'audience', 'group', 'kind', 'type',
                          '归属方', '申报方', '栏目归属', '类别'))
    if declared is not None:
        owner = party(declared, f'{cid} {name}')
    elif default_party is not None:
        owner = party(default_party, f'{cid} {name}')
    else:
        owner = party(None, f'{cid} {name}')
    cards = _card_list(pick(raw, ('cards', 'card_ids', 'ids', 'members', '卡号', '词卡')),
                       f'columns[{index}].cards')
    return {'id': cid, 'name': name, 'party': owner, 'cards': sorted(cards)}


def _gather(data):
    columns, seen = [], set()
    minimums = {KILN: 0, PROOF: 0}

    def add(side, default_party=None):
        if side is None:
            return
        if isinstance(side, list):
            items, amount = side, None
        elif isinstance(side, dict):
            items = pick(side, ('columns', '栏目', 'column_list'), [])
            amount = pick(side, ('minimum', 'min_columns', 'min_cols', 'least', '最低栏数', '最少栏数'))
        else:
            raise ValueError('each side must supply a list of columns or an object with columns')
        declared = pick(side, ('party', 'side', 'owner', 'group', '归属方')) if isinstance(side, dict) else None
        if declared is not None:
            owner = party(declared, default_party or '')
        elif default_party is not None:
            owner = party(default_party)
        else:
            owner = party(None)
        for item in items or []:
            column = _normalize_column(item, owner, len(columns))
            if column['id'] in seen:
                raise ValueError(f'duplicate column id: {column["id"]}')
            seen.add(column['id'])
            columns.append(column)
        if amount is not None:
            minimums[owner] = intake.integer(amount, f'{owner} minimum', 0, 64)

    for submission in pick(data, ('submissions', 'sides', 'manuscripts', '稿', '两稿'), []) or []:
        add(submission)

    for key, owner in (('kiln_columns', KILN), ('process_columns', KILN), ('kiln', KILN),
                       ('工序', KILN), ('窑工', KILN),
                       ('proof_columns', PROOF), ('family_columns', PROOF), ('proof', PROOF),
                       ('词族', PROOF), ('校对', PROOF)):
        if key in data:
            add(data[key], owner)

    for item in pick(data, ('columns', '栏目', 'column_list'), []) or []:
        column = _normalize_column(item, None, len(columns))
        if column['id'] in seen:
            raise ValueError(f'duplicate column id: {column["id"]}')
        seen.add(column['id'])
        columns.append(column)

    for owner in PARTIES:
        for key in (f'{owner}_min', f'{owner}_minimum', f'minimum_{owner}',
                    {'kiln': '工序最少', 'proof': '词族最少'}[owner]):
            if key in data:
                minimums[owner] = intake.integer(data[key], key, 0, 64)
    nested = pick(data, ('minimums', 'min_columns', 'thresholds', '最低栏数'))
    if isinstance(nested, dict):
        for key, value in nested.items():
            minimums[party(key)] = intake.integer(value, f'{key} minimum', 0, 64)

    if not columns:
        raise ValueError('a submission needs at least one offered column')
    if len(columns) > MAX_COLUMNS:
        raise ValueError(f'at most {MAX_COLUMNS} columns are supported')
    return columns, minimums


# ---------------------------------------------------------------------------
# Privacy solver over the circled cards


def _truth_map(sheet_row):
    return {card['id']: bool(card['changed']) for card in json.loads(sheet_row['cards'])}


def _prior_issued(db, round_id):
    rows = db.execute('SELECT payload FROM bulletin_issue WHERE round_id=? ORDER BY issue_no',
                      (round_id,)).fetchall()
    return [json.loads(row['payload']) for row in rows]


def _equations(printed, circled, truth):
    """Restrict printed column counts to the circled cards.

    ``printed`` is a list of ``(cards, value)``.  Contributions of public
    (non-circled) cards are subtracted, leaving equations over circled cards.
    """
    members = set(circled)
    equations = []
    for cards, value in printed:
        masked = sorted(card for card in cards if card in members)
        if not masked:
            continue
        known = sum(1 for card in cards if card not in members and truth[card])
        equations.append((tuple(masked), int(value) - known))
    return equations


def _consistent_assignments(circled, equations):
    index = {card: offset for offset, card in enumerate(circled)}
    masks = []
    for cards, total in equations:
        mask = 0
        for card in cards:
            mask |= 1 << index[card]
        masks.append((mask, total))
    assignments = []
    for bits in range(1 << len(circled)):
        if all((bits & mask).bit_count() == total for mask, total in masks):
            assignments.append(bits)
    return assignments


def _plans(columns, minimums):
    """Candidate layouts in service preference order.

    Both sides' minimum column counts are met first.  A layout that prints
    more kiln columns wins; ties go to more proof columns, then to a stable
    column-name order.  Safety is downward-closed, so a larger layout is always
    the more informative one to test first.
    """
    count = len(columns)
    plans = []
    for mask in range(1 << count):
        chosen = [offset for offset in range(count) if mask >> offset & 1]
        kiln = sum(1 for offset in chosen if columns[offset]['party'] == KILN)
        proof = sum(1 for offset in chosen if columns[offset]['party'] == PROOF)
        if kiln < minimums[KILN] or proof < minimums[PROOF]:
            continue
        plans.append((-kiln, -proof, tuple(sorted(columns[offset]['id'] for offset in chosen)),
                      chosen, kiln, proof))
    plans.sort()
    return plans


def _choose(columns, minimums, circled, truth, prior_printed):
    """Return the best privacy-safe plan, or a rejection reason.

    The reader can only tell apart assignments consistent with every number
    already printed this round.  For each offered column we pre-compute the set
    of those assignments that would print its real count; a layout is safe when
    the intersection of its columns' sets still contains, for every circled
    card, at least one assignment with the card changed and one with it
    unchanged.  Big-integer intersections keep the search cheap.
    """
    plans = _plans(columns, minimums)
    if not plans:
        return None, 0, 0, 'minimums'
    index = {card: offset for offset, card in enumerate(circled)}
    assignments = _consistent_assignments(circled, _equations(prior_printed, circled, truth))
    if not assignments:
        return None, 0, 0, 'privacy'
    count = len(assignments)
    full = (1 << count) - 1
    column_sets = []
    for column in columns:
        mask = 0
        for card in column['cards']:
            if card in index:
                mask |= 1 << index[card]
        wanted = sum(1 for card in column['cards'] if card in index and truth[card])
        chosen_bits = 0
        for position, bits in enumerate(assignments):
            if (bits & mask).bit_count() == wanted:
                chosen_bits |= 1 << position
        column_sets.append(chosen_bits)
    zero_masks, one_masks = [], []
    for offset in range(len(circled)):
        zeros = ones = 0
        for position, bits in enumerate(assignments):
            if (bits >> offset) & 1:
                ones |= 1 << position
            else:
                zeros |= 1 << position
        if not zeros or not ones:
            # A card already pinned by earlier issues cannot be reopened.
            return None, 0, 0, 'privacy'
        zero_masks.append(zeros)
        one_masks.append(ones)

    # Subset DP over printed-column masks.  ``available[mask]`` is the set of
    # assignments compatible with exactly those columns printing; building from
    # the lowest set bit costs one big-integer AND per mask.
    total = len(columns)
    available = [full] * (1 << total)
    safe = set()
    for mask in range(1, 1 << total):
        low = mask & -mask
        offset = low.bit_length() - 1
        remaining = available[mask ^ low] & column_sets[offset]
        available[mask] = remaining
        if remaining and all(remaining & zeros and remaining & ones
                             for zeros, ones in zip(zero_masks, one_masks)):
            safe.add(mask)

    for _, _, _, chosen, kiln, proof in plans:
        mask = 0
        for offset in chosen:
            mask |= 1 << offset
        if mask in safe:
            return chosen, kiln, proof, None
    return None, 0, 0, 'privacy'


# ---------------------------------------------------------------------------
# Publishing


def _issue_specs(data):
    batch = pick(data, ('issues', 'batch', 'editions', '期'))
    if batch is None:
        return [data]
    if not isinstance(batch, list) or not batch:
        raise ValueError('issues must be a nonempty list')
    specs = []
    for entry in batch:
        if not isinstance(entry, dict):
            raise ValueError('each issue must be an object')
        specs.append({**data, **entry})
    return specs


def _issue_number(spec, round_id, columns, minimums, fallback_position):
    explicit = pick(spec, ('issue_no', 'issue', 'issue_number', 'edition_no', '期号'))
    if explicit is not None:
        return label(explicit, 'issue_no')
    if fallback_position is not None:
        return f'{round_id}-{fallback_position}'
    return f'{round_id}-{payload_hash({"columns": columns, "minimums": minimums})[:10]}'


def _blank_issue(issue_no, round_id, sheet_row, columns, minimums, reason):
    return {
        'issue_no': issue_no, 'round': round_id, 'sheet': sheet_row['sheet'],
        'from_generation': sheet_row['from_generation'], 'to_generation': sheet_row['to_generation'],
        'status': 'rejected', 'published': False, 'rejected': True, 'reason': reason,
        'minimums': minimums,
        'columns': [dict(column, value=None, blank=True) for column in columns],
        'printed_columns': [], 'blank_columns': [column['id'] for column in columns],
        'counts': {KILN: 0, PROOF: 0, 'total': 0}, 'column_counts': {KILN: 0, PROOF: 0},
    }


def publish(db, data):
    round_id = _round_key(data)
    round_row = db.execute('SELECT * FROM blind_round WHERE round_id=?', (round_id,)).fetchone()
    if round_row is None:
        raise ServiceError(404, 'round_missing', 'Blind round was not found')
    sheet_row = _sheet_row(db, round_row['sheet'])
    circled = json.loads(round_row['circled'])
    truth = _truth_map(sheet_row)

    prior_issues = _prior_issued(db, round_id)
    prior_printed = [(tuple(column['cards']), int(column['value']))
                     for issue in prior_issues for column in issue['columns'] if not column['blank']]

    specs = _issue_specs(data)
    prepared = []
    for position, spec in enumerate(specs, 1):
        columns, minimums = _gather(spec)
        unknown = sorted({card for column in columns for card in column['cards'] if card not in truth})
        if unknown:
            raise ValueError(f'columns reference cards outside this sheet: {", ".join(unknown)}')
        issue_no = _issue_number(spec, round_id, columns, minimums, position if len(specs) > 1 else None)
        digest = payload_hash({'round': round_id, 'issue_no': issue_no,
                               'columns': columns, 'minimums': minimums})
        former = db.execute('SELECT * FROM bulletin_issue WHERE issue_no=?', (issue_no,)).fetchone()
        entry = {'columns': columns, 'minimums': minimums, 'issue_no': issue_no,
                 'digest': digest, 'chosen': None, 'kiln': 0, 'proof': 0,
                 'refusal': None, 'snapshot': None}
        if former is not None:
            if former['digest'] != digest:
                raise ServiceError(409, 'issue_conflict', 'This issue number already carries another submission')
            entry['snapshot'] = json.loads(former['payload'])
            prepared.append(entry)
            continue
        chosen, kiln, proof, refusal = _choose(columns, minimums, circled, truth, prior_printed)
        entry.update(chosen=chosen, kiln=kiln, proof=proof, refusal=refusal)
        prepared.append(entry)
        if refusal is not None:
            break
        # Earlier accepted issues in this same batch constrain the next one.
        prior_printed = prior_printed + [(tuple(columns[offset]['cards']),
                                          sum(1 for card in columns[offset]['cards'] if truth[card]))
                                         for offset in chosen]

    blocked = next((entry for entry in prepared if entry['refusal'] is not None), None)
    if blocked is not None:
        blank = [entry for entry in prepared
                 if entry['refusal'] is not None or entry['snapshot'] is None]
        return dict(_blank_issue(blocked['issue_no'], round_id, sheet_row, blocked['columns'],
                                 blocked['minimums'], blocked['refusal']),
                    batch=[_blank_issue(entry['issue_no'], round_id, sheet_row, entry['columns'],
                                        entry['minimums'], entry['refusal'] or 'abandoned')
                           for entry in blank])

    snapshots = []
    for entry in prepared:
        if entry['snapshot'] is not None:
            snapshots.append(dict(entry['snapshot'], replayed=True))
            continue
        columns, chosen = entry['columns'], set(entry['chosen'])
        printed = []
        for offset, column in enumerate(columns):
            blank = offset not in chosen
            value = None if blank else sum(1 for card in column['cards'] if truth[card])
            printed.append(dict(column, value=value, blank=blank, count=value))
        card_ids = sorted({card for offset, column in enumerate(columns) if offset in chosen
                           for card in column['cards']})
        snapshot = {
            'issue_no': entry['issue_no'], 'round': round_id, 'sheet': sheet_row['sheet'],
            'from_generation': sheet_row['from_generation'], 'to_generation': sheet_row['to_generation'],
            'status': 'published', 'published': True, 'rejected': False,
            'columns': printed,
            'printed_columns': [column['id'] for offset, column in enumerate(columns) if offset in chosen],
            'blank_columns': [column['id'] for offset, column in enumerate(columns) if offset not in chosen],
            'counts': {KILN: entry['kiln'], PROOF: entry['proof'],
                       'total': entry['kiln'] + entry['proof']},
            'column_counts': {KILN: entry['kiln'], PROOF: entry['proof']},
            'minimums': entry['minimums'], 'card_ids': card_ids,
            'card_range': [card_ids[0], card_ids[-1]] if card_ids else [],
        }
        db.execute('INSERT INTO bulletin_issue(issue_no,round_id,sheet,payload,digest) VALUES(?,?,?,?,?)',
                   (entry['issue_no'], round_id, sheet_row['sheet'], encode(snapshot), entry['digest']))
        snapshots.append(dict(snapshot, replayed=False))

    # Earlier issues of this round are available by issue number as well.
    history = [dict(issue, replayed=True) for issue in prior_issues]
    if len(snapshots) == 1 and not history:
        return snapshots[0]
    if len(snapshots) == 1:
        return dict(snapshots[0], prior_issues=[item['issue_no'] for item in history])
    return {
        'round': round_id, 'sheet': sheet_row['sheet'], 'status': 'published', 'published': True,
        'rejected': False, 'issues': snapshots, 'issue_numbers': [item['issue_no'] for item in snapshots],
        'prior_issues': [item['issue_no'] for item in history],
        'printed_columns': [column for item in snapshots for column in item['printed_columns']],
        'blank_columns': [column for item in snapshots for column in item['blank_columns']],
        'counts': {KILN: sum(item['column_counts'][KILN] for item in snapshots),
                   PROOF: sum(item['column_counts'][PROOF] for item in snapshots)},
    }


def read_issue(db, data):
    issue_no = label(pick(data, ('issue_no', 'issue', 'issue_number', 'edition_no', '期号')), 'issue_no')
    row = db.execute('SELECT * FROM bulletin_issue WHERE issue_no=?', (issue_no,)).fetchone()
    if row is None:
        raise ServiceError(404, 'issue_unknown', 'Bulletin issue was not found')
    return dict(json.loads(row['payload']), replayed=False)


def list_issues(db, data):
    round_id = _round_key(data)
    rows = db.execute('SELECT issue_no,sheet,created_at FROM bulletin_issue WHERE round_id=? ORDER BY issue_no',
                      (round_id,)).fetchall()
    return {'round': round_id, 'issues': [dict(row) for row in rows], 'count': len(rows)}
