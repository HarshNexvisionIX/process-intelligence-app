"""_neighbour_steps counts instead of joining events: same answer as the event-by-event join, and fast when most
events carry a label (a 40-million-row join stalled a real 350k-event export)."""
import time

import numpy as np
import pandas as pd

from app.nocase.strategies.assign import _neighbour_steps


def _join_version(ev, units):
    step = ev["l3"].fillna(ev["unit_id"].map(units["step"]))
    d = ev.assign(step=step)
    known = d.dropna(subset=["step"])[["episode_id", "unit_id", "step"]]
    pairs = d[["episode_id", "unit_id"]].drop_duplicates().merge(known, on="episode_id", suffixes=("", "_n"))
    pairs = pairs[pairs["unit_id"] != pairs["unit_id_n"]]
    top = pairs.groupby(["unit_id", "step"]).size().reset_index(name="n").sort_values(
        ["unit_id", "n", "step"], ascending=[True, False, True])
    return {u: list(g["step"].head(2)) for u, g in top.groupby("unit_id")}


def _events(n, episodes, n_units, seed=3):
    rng = np.random.default_rng(seed)
    ev = pd.DataFrame({"eid": range(n), "episode_id": rng.integers(0, episodes, n).astype(str),
                       "unit_id": "U" + pd.Series(rng.integers(0, n_units, n)).astype(str),
                       "l3": np.where(rng.random(n) < 0.6, rng.choice(["A", "B", "C", "D"], n), None)})
    units = pd.DataFrame({"step": [None] * n_units}, index=[f"U{i}" for i in range(n_units)])
    units.loc["U5", "step"] = "B"
    return ev, units


def test_same_answer_as_the_join():
    ev, units = _events(20000, 40, 600)
    assert _neighbour_steps(ev, units) == _join_version(ev, units)


def test_large_labelled_export_is_fast():
    ev, units = _events(350000, 800, 15000)               # the shape of a real task-mining export
    t = time.perf_counter()
    out = _neighbour_steps(ev, units)
    assert out and time.perf_counter() - t < 30
