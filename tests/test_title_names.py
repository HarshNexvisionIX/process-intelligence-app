"""Masked applications are named from their own window titles; a person's name never becomes one.

Run with:  pytest -q tests/test_title_names.py
"""
import random

import duckdb
import pandas as pd

from app.core.apps import SOURCE_VIEW, name_table, number_unnamed


def _con(rows):
    con = duckdb.connect()
    con.register("df", pd.DataFrame(rows, columns=["app", "title", "who"]))
    con.execute(f"CREATE VIEW {SOURCE_VIEW} AS SELECT * FROM df")
    return con


def _add(rows, app, make, n, people=8, seed=1):
    rnd = random.Random(seed)
    for i in range(n):
        rows.append((app, make(i), f"u{rnd.randrange(people)}"))


def test_names_from_titles_start_end_and_dominant():
    rows = []
    _add(rows, "a" * 20, lambda i: f"Workday - Approvals #{i:08x}# - x{i}@a.com", 200)          # name at the start
    _add(rows, "b" * 20, lambda i: f"Coupa | Receipts - Supplier {i % 50}", 200)                # start, varying end
    _add(rows, "c" * 20, lambda i: f"Inbox - x{i}@a.com - Outlook", 200)                       # name at the end
    _add(rows, "d" * 20, lambda i: ["View Worker A - Exion", "Hire - Exion", "Tasks - Exion"][i % 3], 200)
    _add(rows, "e" * 20, lambda i: "Exion v2", 200)                                            # one dominant title
    names = dict(name_table(_con(rows), "app", "TRUE", {}, title_col="title", people_col="who").values)
    assert names == {"a" * 20: "Workday", "b" * 20: "Coupa", "c" * 20: "Outlook", "d" * 20: "Exion",
                     "e" * 20: "Exion v2"}


def test_person_names_and_generic_screens_are_never_names():
    rows = []
    for k, nm in enumerate(["John Smith", "Jane Doe", "Bob Lee", "Ann Ray"]):
        _add(rows, "0" * 22, lambda i, nm=nm: nm, 30, people=1, seed=k)         # each title seen by one person
    _add(rows, "Unnamed app 9", lambda i: ["Storage", "Dashboard", "PO Matching Verification"][i % 3], 300)
    con = _con(rows)
    case = dict(name_table(con, "app", "TRUE", {}, title_col="title", people_col="who").values)
    assert case["0" * 22].startswith("Unnamed app") and "Smith" not in case["0" * 22]
    assert case["Unnamed app 9"] == "Unnamed app 9"           # a number the export gave is kept
    nocase = dict(name_table(con, "app", "TRUE", {}, title_col="title", people_col="who", hints=True).values)
    assert nocase["Unnamed app 9"] == "Unnamed app 9 (PO Matching Verification)"   # generic screens left out
    assert "Doe" not in nocase["0" * 22]


def test_saved_map_wins_and_numbers_do_not_clash():
    rows = []
    _add(rows, "f" * 20, lambda i: f"Inbox - x{i} - Outlook", 100)
    names = dict(name_table(_con(rows), "app", "TRUE", {"f" * 20: {"real_name": "Mail"}}, title_col="title").values)
    assert names["f" * 20] == "Mail"
    got = number_unnamed([("Unnamed app 3", 100), ("ab" * 10, 90), ("Unnamed app 1", 50), ("cd" * 11, 10)], {})
    assert got == {"Unnamed app 3": 3, "Unnamed app 1": 1, "ab" * 10: 2, "cd" * 11: 4}
