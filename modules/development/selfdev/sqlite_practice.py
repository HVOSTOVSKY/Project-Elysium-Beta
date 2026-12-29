"""Check records in the supplied database independently of the returned list."""

def controlled(code):
    return code + '''
_candidate_solve = solve
import sqlite3 as _sqlite3
class _Names:
    def __init__(self, con): self._con = con
    def execute(self, sql, parameters=()):
        if sql.lstrip().upper().startswith(('INSERT', 'REPLACE', 'UPDATE', 'DELETE')) and not parameters:
            raise ValueError('запись только с параметрами')
        return self._con.execute(sql, parameters)
    def executemany(self, sql, rows):
        rows = list(rows)
        if any(not isinstance(r, (tuple, list, dict)) for r in rows):
            raise ValueError('нужны параметры строк')
        return self._con.executemany(sql, rows)
def solve(items):
    with _sqlite3.connect(':memory:') as con:
        con.execute('CREATE TABLE names(name TEXT UNIQUE)')
        _candidate_solve(_Names(con), items)
        return sorted(row[0] for row in con.execute('SELECT name FROM names'))
'''
