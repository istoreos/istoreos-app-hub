"""M6 real candidate writes and SQLite integrity checks on owned test data."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import quote

assert os.environ.get('OCTOP_ACCEPTANCE') == 'M6'
root = Path('/data/.octop')
assert json.loads((root / '.acceptance-auth.json').read_text())['admin']['username'] == 'octop_m4_admin'
assert (root / '.acceptance-real.json').exists()
databases = []
for path in sorted(root.rglob('*')):
    if path.is_file() and path.suffix in ('.db', '.sqlite', '.sqlite3'):
        with path.open('rb') as handle:
            if handle.read(16) == b'SQLite format 3\0':
                databases.append(path)
assert databases
if sys.argv[1] == 'mutate':
    changed = False
    for path in databases:
        with sqlite3.connect(path, timeout=30) as connection:
            if connection.execute("SELECT name FROM sqlite_master WHERE name='users'").fetchone():
                connection.execute('CREATE TABLE octop_m6_candidate (value TEXT)')
                connection.execute("INSERT INTO octop_m6_candidate VALUES ('real candidate migration fixture')")
                changed = True
                break
    assert changed, 'Primary user database not found'
    (root / '.m6-candidate-marker').write_text('candidate-only mutation\n')
    Path('/workspace/m6-candidate-marker').write_text('candidate-only mutation\n')
    print(json.dumps({'candidate_database_and_both_volumes_written': True}))
else:
    assert not (root / '.m6-candidate-marker').exists()
    assert not Path('/workspace/m6-candidate-marker').exists()
    checked = []
    for path in databases:
        with sqlite3.connect('file:' + quote(str(path)) + '?mode=ro', uri=True, timeout=30) as connection:
            assert connection.execute('PRAGMA quick_check').fetchall() == [('ok',)]
            assert not connection.execute("SELECT name FROM sqlite_master WHERE name='octop_m6_candidate'").fetchone()
        checked.append({'path': str(path.relative_to(root)), 'wal_present': Path(str(path) + '-wal').exists()})
    print(json.dumps({'status': 'PASS', 'candidate_mutations_absent': True, 'sqlite_integrity': checked}))
