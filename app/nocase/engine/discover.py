"""Discover the steps of a process from the data itself, for files without labels (and to check labels).

Measured on five ground-truth datasets (two variants each of two processes, plus a third process), also with 35% of titles
replaced by generic shells to match real recordings: step groups reach ~95% hours-weighted purity.

  1. Screen units (application + cleaned screen + click) are linked when people use them right after each other in
     a work session (normalised by how often each is used), and when their names share the same TEMPLATE: the
     words left after removing words that behave like names of things (suppliers, clients, people). Those are
     learned from the data: they appear in several applications next to many different words.
  2. Louvain communities on that graph = step groups (fine on purpose: merging two groups is easier than splitting).
  3. Generic screens (inbox, a bare application window, no title) take the group of the nearest step work in the
     same session.
  4. Each group gets a CARD for the AI (masked, aggregated: applications, screen templates, clicks, shares, which
     groups usually come before / after) and a local SUGGESTION: the documented step whose words fit best (one
     document step per group first, then close fits), else other work. Stages: documents / AI; locally, groups
     worked on in the same days.
Nothing here is tied to one process: every threshold is in settings nocase.discover.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.config import settings

FILE = "nc_discovery.json"
_WORD = re.compile(r"[a-z][a-z0-9]{2,}")
_TOK = re.compile(r"[a-z]{3,}")


def _cfg() -> dict:
    return settings()["nocase"]["discover"]


def _tokens(s) -> set[str]:
    stop = set(_cfg()["stop_words"])
    return {t for t in _TOK.findall(str(s or "").lower()) if t not in stop}


def _seconds(ev: pd.DataFrame) -> pd.Series:
    """Time per event: active time when the export has it, else end - start, else the gap to the person's next
    event (capped), as the measures do."""
    sec = pd.to_numeric(ev.get("active_s"), errors="coerce") if "active_s" in ev else pd.Series(np.nan, ev.index)
    if "ts_end" in ev and ev["ts_end"].notna().any():
        sec = sec.fillna((ev["ts_end"] - ev["ts"]).dt.total_seconds())
    if sec.isna().any():
        nxt = ev.sort_values(["actor", "ts"]).groupby("actor")["ts"].shift(-1)
        gap = (nxt - ev["ts"]).dt.total_seconds().clip(lower=0, upper=float(_cfg()["max_gap_seconds"]))
        sec = sec.fillna(gap)
    return sec.fillna(0).clip(lower=0)


def _sessions(ev: pd.DataFrame) -> pd.Series:
    gap = float(_cfg()["session_gap_minutes"]) * 60
    prev = ev.groupby("actor", dropna=False)["ts"].shift()
    return (prev.isna() | ((ev["ts"] - prev).dt.total_seconds() > gap)).cumsum()


def known_words() -> frozenset[str]:
    """Business and UI vocabulary that is never a name of a thing and never hidden from the AI: the UI words, the
    screen vocabulary, nocase.screen_words and nocase.field_words (form-field words of any business application:
    "Net Price", "Company Code", "Draft"). All in config, extend freely."""
    from app.core.screens import vocabulary
    n = settings()["nocase"]
    return vocabulary() | frozenset(str(w).lower() for k in ("screen_words", "field_words", "function_words")
                                    for w in n.get(k) or [])


def entity_words(units: pd.DataFrame, slot: set[str] | None = None) -> set[str]:
    """Words that behave like names of things (supplier, client, person): they fill a SLOT that many other names
    also fill. Such a word appears in few screens itself, its neighbouring words ('request', 'approval for') in
    many more (at least entity_ratio times as many, by median), and it is seen in at least entity_min_apps
    applications. Structural words are the opposite: frequent, next to many rare names. Learned from the data."""
    c = _cfg()
    df: dict[str, int] = {}
    apps: dict[str, set] = {}
    partners: dict[str, set] = {}
    for app, scr in set(zip(units["app"], units["screen"])):
        tk = _tokens(scr)
        for t in tk:
            df[t] = df.get(t, 0) + 1
            apps.setdefault(t, set()).add(app)
            partners.setdefault(t, set()).update(tk - {t})
    out = set()
    for t, n in df.items():
        if n < int(c["entity_min_screens"]) or len(apps[t]) < int(c["entity_min_apps"]) or not partners[t]:
            continue
        med = float(np.median([df[p] for p in partners[t]]))
        if med >= float(c["entity_ratio"]) * n:
            out.add(t)
    return (out - known_words()) | (slot_fillers(units) if slot is None else slot)       # a business / UI word ("approval") is never a name


_SLOT_TOK = re.compile(r"[A-Za-z][A-Za-z'&./-]*|\d+|[^\sA-Za-z\d]")


def slot_fillers(units: pd.DataFrame) -> set[str]:
    """Names of things found by their SLOT: per application, a screen's frequent words (in at least
    entity_struct_share of its screens, or entity_struct_screens screens in a large application) and punctuation
    are kept as its skeleton, every run of other words is a
    filler ("RE: Supplier documents - *"). A skeleton filled by at least entity_slot_fillers different runs is a
    slot for names (suppliers, clients, people): its fillers are names, even a name many people see. Business and
    UI vocabulary is never counted as a name; a slot with only a few fillers ("Cost Model / tracker") is not
    one."""
    c = _cfg()
    share, need, most = float(c["entity_struct_share"]), int(c["entity_slot_fillers"]), int(c["entity_struct_screens"])
    known = known_words()
    out: set[str] = set()
    for _app, g in units[["app", "screen"]].dropna().drop_duplicates().groupby("app"):
        scr = [str(s) for s in g["screen"]]
        n = len(scr)
        df: dict[str, int] = {}
        for s in scr:
            for t in {t.lower() for t in _SLOT_TOK.findall(s) if t[0].isalpha()}:
                df[t] = df.get(t, 0) + 1
        fam: dict[tuple, set] = {}
        for s in scr:
            sk, run, fills = [], [], []
            for t in _SLOT_TOK.findall(s) + [None]:
                if t is not None and t[0].isalpha() and df[t.lower()] < min(share * n, most):
                    run.append(t.lower())
                    continue
                if run:
                    sk.append("*")
                    fills.append(tuple(run))
                    run = []
                if t is not None:
                    sk.append(t.lower())
            if fills:
                fam.setdefault(tuple(sk), set()).add(tuple(fills))
        for sk, fs in fam.items():
            # a slot is anchored by real words around it ("supplier documents - *"); a skeleton of only
            # punctuation or one word ("*", "display *") is just varied screens, not a slot for names
            if len(fs) >= need and sum(1 for x in sk if x[0].isalpha()) >= int(c["entity_slot_anchor_words"]):
                out |= {w for f in fs for r in f for w in r if w not in known}
    return out


_TEMPLATE_CACHE: dict[frozenset, re.Pattern] = {}


def template(screen, ents: set[str]) -> str:
    """The screen with names of things replaced: 'RE: Payment status Riverside Stationery' -> 'RE: Payment status <name>'."""
    out = str(screen or "")
    if not ents:
        return out
    key = frozenset(ents)
    rx = _TEMPLATE_CACHE.get(key)
    if rx is None:
        rx = re.compile(r"(?i)\b(?:" + "|".join(re.escape(t) for t in sorted(ents, key=len, reverse=True)) + r")\b")
        _TEMPLATE_CACHE.clear()
        _TEMPLATE_CACHE[key] = rx
    out = rx.sub("<name>", out)
    return re.sub(r"(<name>[\s,.-]*)+", "<name> ", out).strip()


def shell(ev: pd.DataFrame) -> pd.Series:
    """A window that only names its application ('Outlook', 'Microsoft Excel', 'Mail') or has no title says
    nothing about the work: treated like a generic screen (it takes the step of the work around it)."""
    def norm(v):
        return " ".join(sorted(_tokens(v)))
    scr = ev["screen_clean"].map(norm)
    app = ev["app"].map(norm)
    words = set(_cfg()["shell_words"])
    only_app = [(not s) or s == a or set(s.split()) <= (set(a.split()) | words) for s, a in zip(scr, app)]
    return pd.Series(only_app, index=ev.index)


def groups(ev: pd.DataFrame) -> tuple[dict[str, str], pd.DataFrame, set[str]]:
    """unit_id -> group id (G01, G02 ... by hours), the unit table, and the entity words."""
    import networkx as nx
    c = _cfg()
    real = ev[~ev["is_generic"].fillna(False) & ev["unit_id"].notna()]
    units = real.groupby("unit_id").agg(app=("app", "first"), screen=("screen_clean", "first"),
                                        action=("action_clean", "first"), sec=("sec", "sum"))
    ents = entity_words(units)
    G = nx.Graph()
    G.add_nodes_from(units.index)
    # session neighbours: consecutive different units (repeats collapsed), normalised by each unit's runs
    r = real.sort_values(["sess", "ts"])
    r = r[r["unit_id"].ne(r.groupby("sess")["unit_id"].shift())]
    nxt = r.groupby("sess")["unit_id"].shift(-1)
    pair = pd.DataFrame({"a": r["unit_id"].values, "b": nxt.values}).dropna()
    pair = pair[pair["a"] != pair["b"]]
    lo = pair.min(axis=1)
    hi = pair.max(axis=1)
    counts = pd.Series(1, index=pd.MultiIndex.from_arrays([lo, hi])).groupby(level=[0, 1]).sum()
    runs = r.groupby("unit_id").size()
    for (a, b), n in counts.items():
        G.add_edge(a, b, weight=float(c["transition_weight"]) * n / math.sqrt(runs.get(a, 1) * runs.get(b, 1)))
    # same template in the same application: one activity whatever the supplier / client / person
    key = [(app, " ".join(sorted(_tokens(s) - ents))) for app, s in zip(units["app"], units["screen"])]
    by_key: dict[tuple, list] = {}
    for u, k in zip(units.index, key):
        if k[1]:
            by_key.setdefault(k, []).append(u)
    for members in by_key.values():
        for a, b in zip(members, members[1:]):                     # a chain is enough to keep them together
            w = G.get_edge_data(a, b, {"weight": 0.0})["weight"]
            G.add_edge(a, b, weight=w + float(c["name_weight"]))
    comms = nx.community.louvain_communities(G, weight="weight", resolution=float(c["resolution"]),
                                             seed=int(c["seed"]))
    hours = units["sec"]
    comms = sorted(comms, key=lambda m: -float(hours.reindex(list(m)).sum()))
    lab = {u: f"G{i + 1:02d}" for i, m in enumerate(comms) for u in m}
    return lab, units, ents


def merge_small(ev: pd.DataFrame, lab: dict[str, str]) -> dict[str, str]:
    """A group under min_group_share of the hours joins the larger group it is most often used right next to (in a
    session); one with no such neighbour stays as it is. Keeps the list (and the AI cards) to real work."""
    tot = float(ev["sec"].sum()) or 1.0
    g = ev["unit_id"].map(lab)
    share = ev.groupby(g)["sec"].sum() / tot
    small = set(share[share < float(_cfg()["min_group_share"])].index)
    if not small:
        return lab
    x = ev.assign(g=g).dropna(subset=["g"]).sort_values(["sess", "ts"])
    x = x[x["g"].ne(x.groupby("sess")["g"].shift())]
    nxt = x.groupby("sess")["g"].shift(-1)
    pairs = pd.DataFrame({"a": x["g"].values, "b": nxt.values}).dropna()
    pairs = pd.concat([pairs, pairs.rename(columns={"a": "b", "b": "a"})])
    pairs = pairs[pairs["a"].isin(small) & ~pairs["b"].isin(small)]
    best = pairs.groupby(["a", "b"]).size().reset_index(name="n").sort_values(["a", "n", "b"], ascending=[True, False, True])
    to = best.drop_duplicates("a").set_index("a")["b"].to_dict()
    return {u: to.get(k, k) for u, k in lab.items()}


def fill_generic(ev: pd.DataFrame, lab: dict[str, str]) -> pd.Series:
    """Group per event; generic events take the nearer (in time) of the previous / next grouped event of the same
    session; events in a session without grouped work stay None."""
    g = ev["unit_id"].map(lab)
    gen = g.isna()
    if not gen.any():
        return g
    e = ev[["sess", "ts"]].assign(g=g)
    t_prev = e["ts"].where(e["g"].notna()).groupby(e["sess"]).ffill()
    t_next = e["ts"].where(e["g"].notna()).groupby(e["sess"]).bfill()
    g_prev = e["g"].groupby(e["sess"]).ffill()
    g_next = e["g"].groupby(e["sess"]).bfill()
    d_prev = (e["ts"] - t_prev).dt.total_seconds()
    d_next = (t_next - e["ts"]).dt.total_seconds()
    pick = np.where(d_next.fillna(np.inf) < d_prev.fillna(np.inf), g_next, g_prev)
    return g.where(~gen, pd.Series(pick, index=e.index))


def _card_text(s, ents, cache: dict, rare: set[str]) -> str:
    """A screen as an AI card shows it: names of things replaced, then words seen in fewer than
    card_min_word_screens different screens replaced by '…' (a business or person name, a free-text e-mail
    subject), then the usual scrub (e-mail addresses and domains, IDs, long numbers, person names)."""
    from app.nocase.payloads import scrub_text
    if s not in cache:
        out = scrub_text(template(s, ents))[0]          # e-mails and domains go whole before words are looked at
        if rare:                                       # placeholders such as <name> and <domain> are kept
            out = re.sub(r"(?<![<A-Za-z])[A-Za-z][A-Za-z'&-]{2,}(?!>)",
                         lambda m: "…" if m.group(0).lower().strip("'&-") in rare else m.group(0), out)
            out = re.sub(r"(…[\s,.'&-]*)+", "… ", out).strip()
        cache[s] = out
    return cache[s]


def rare_words(ev: pd.DataFrame, keep: set[str] | None = None) -> set[str]:
    """Words too specific to show the AI (e-mail subjects, supplier and person names). In an application used by
    at least card_word_min_app_actors people: a word seen by fewer than card_word_actor_share of them in every
    application it appears in - screen vocabulary (Inbox, Overview, Model) is shared by the people of an
    application, a subject or a name belongs to one or two. Where there are too few people to judge that: a word
    seen in fewer than card_min_word_screens different screens. (Both rules at once would hide ordinary screen
    words in a file with only a few distinct screens.) Business and UI vocabulary, and the words of the process
    documents (`keep`), are never hidden: a role-specific word like "approval" is used by few people too."""
    c = _cfg()
    k = int(c["card_min_word_screens"])
    share, min_people = float(c["card_word_actor_share"]), int(c["card_word_min_app_actors"])
    pairs = ev[["actor", "app", "screen_clean"]].dropna(subset=["screen_clean"]).drop_duplicates()
    people_of_app = pairs.groupby("app")["actor"].nunique()
    screens: dict[str, set] = {}
    seen: dict[tuple, set] = {}
    for actor, app, s in pairs.itertuples(index=False):
        for w in {w.lower().strip("'&-") for w in re.findall(r"[A-Za-z][A-Za-z'&-]{2,}", str(s))}:
            screens.setdefault(w, set()).add(s)
            seen.setdefault((w, app), set()).add(actor)
    judged: dict[str, float] = {}
    for (w, app), who in seen.items():
        n = int(people_of_app.get(app, 0))
        if n >= min_people:
            judged[w] = max(judged.get(w, 0.0), len(who) / n)
    known = known_words() | {w.lower() for w in (keep or set())}      # business / UI words and the documents' words
    return {w for w, s in screens.items() if w not in known and (judged[w] < share if w in judged else len(s) < k)}


def action_vocabulary(ev: pd.DataFrame, slot: set[str]) -> set[str]:
    """Words of the applications' own controls ("Navigate to Delivery Notes", "Click Fully Receive"): in an
    application used by at least card_word_min_app_actors people, a word in the actions of at least
    action_word_people_share of them, in at least action_word_forms different actions. A screen-learned rule
    (rare, or a name by its neighbours) must not hide such a word in an action. A word that fills a name slot
    (slot_fillers) stays hidden, and e-mails, IDs, numbers and person names are masked as always."""
    c = _cfg()
    share, forms_min, min_people = float(c["action_word_people_share"]), int(c["action_word_forms"]), \
        int(c["card_word_min_app_actors"])
    a = ev[["actor", "app", "action_clean"]].dropna().drop_duplicates()
    people_of_app = a.groupby("app")["actor"].nunique()
    who: dict[tuple, set] = {}
    forms: dict[tuple, set] = {}
    for actor, app, s in a.itertuples(index=False):
        for w in {w.lower().strip("'&-") for w in re.findall(r"[A-Za-z][A-Za-z'&-]{2,}", str(s))}:
            who.setdefault((w, app), set()).add(actor)
            forms.setdefault((w, app), set()).add(s)
    out = set()
    for (w, app), p in who.items():
        n = int(people_of_app.get(app, 0))
        if n >= min_people and len(p) >= share * n and len(forms[(w, app)]) >= forms_min:
            out.add(w)
    return out - slot


def cards(ev: pd.DataFrame, ents: set[str], rare: set[str] | None = None, only: set[str] | None = None) -> list[dict]:
    """One masked, aggregated card per group: what the AI may see (never rows, people, IDs or names of things).
    Screens and clicks come from the group's own screens; the share of shell / generic time it took over is shown
    apart. `only`: the groups to make cards for."""
    c = _cfg()
    rare = rare or set()
    tot = float(ev["sec"].sum()) or 1.0
    x = ev.dropna(subset=["grp"]).sort_values(["sess", "ts"])
    runs = x[x["grp"].ne(x.groupby("sess")["grp"].shift())]
    nxt = runs.groupby("sess")["grp"].shift(-1)
    prv = runs.groupby("sess")["grp"].shift(1)
    out = []
    cache: dict = {}
    for gid, g in x.groupby("grp"):
        if only is not None and gid not in only:
            continue
        h = float(g["sec"].sum()) or 1e-9
        own = g[~g["is_generic"].fillna(False)]
        ho = float(own["sec"].sum()) or 1e-9

        def top(col, n, src=own, tot=ho, mask=rare):
            raw = src.groupby(src[col].fillna("(no title)"))["sec"].sum().sort_values(ascending=False).head(4 * n)
            s = raw.groupby(raw.index.map(lambda v: _card_text(v, ents, cache, mask))).sum()
            return {k: round(float(v) / tot, 3) for k, v in s.sort_values(ascending=False).head(n).items()}
        m = runs["grp"] == gid
        out.append({"id": gid, "share_of_hours": round(h / tot, 4), "people": int(g["actor"].nunique()),
                    "sessions": int(g["sess"].nunique()),
                    "shell_share": round(1 - ho / h, 3) if h > 0 else 0.0,
                    "applications": top("app", int(c["card_apps"]), g, h, set()), "screens": top("screen_clean", int(c["card_screens"])),
                    "clicks": top("action_clean", int(c["card_clicks"])),
                    "usually_after": {k: round(float(v), 2) for k, v in prv[m].value_counts(normalize=True).head(2).items()},
                    "usually_before": {k: round(float(v), 2) for k, v in nxt[m].value_counts(normalize=True).head(2).items()},
                    **_label_hint(g, h)})
    return out


def overview(ev: pd.DataFrame) -> dict:
    """The whole analysis in a few counts, for the AI: hours, people, days, applications and the file's own
    process labels with their shares of the time (masked like the screens). Never rows, names or dates."""
    from app.nocase.payloads import scrub_text
    tot = float(ev["sec"].sum()) or 1.0
    n = int(_cfg()["overview_top"])
    days = (ev["ts"].max() - ev["ts"].min()).days + 1 if ev["ts"].notna().any() else None
    apps = ev.groupby(ev["app"].fillna("(no app)").astype(str))["sec"].sum().sort_values(ascending=False).head(n)
    out = {"hours": round(tot / 3600, 1), "people": int(ev["actor"].nunique()), "days": days,
           "applications": {k: round(float(v) / tot, 3) for k, v in apps.items()}}
    for col, key in (("l1", "labels_level1_in_data"), ("l2", "labels_level2_in_data"), ("l3", "labels_level3_in_data")):
        if col in ev and ev[col].notna().any():
            s = ev.groupby(ev[col].fillna("(no label)").astype(str))["sec"].sum().sort_values(ascending=False).head(n)
            out[key] = {scrub_text(k)[0]: round(float(v) / tot, 3) for k, v in s.items()}
    return out


def _label_hint(g: pd.DataFrame, h: float) -> dict:
    """The export's own process labels on the group's time (Level 2 / Level 3 names, masked like the screens),
    when the file has them: strong evidence of what the work is, even when the labels are broad."""
    from app.nocase.payloads import scrub_text
    out = {}
    for col, key in (("l2", "labels_level2_in_data"), ("l3", "labels_level3_in_data")):
        if col in g and g[col].notna().any():
            s = g.groupby(g[col].fillna("(no label)").astype(str))["sec"].sum().sort_values(ascending=False).head(2)
            out[key] = {scrub_text(k)[0]: round(float(v) / h, 2) for k, v in s.items()}
    return out


def _words(s) -> list[str]:
    stop = set(_cfg()["stop_words"])
    return [w for w in _WORD.findall(str(s or "").lower()) if w not in stop]


def suggest(ev: pd.DataFrame, steps: list[dict]) -> dict[str, dict]:
    """Local suggestion per group: the documented / approved step whose words fit the group's applications,
    screens and clicks best. One step per group first (Hungarian), then a remaining group joins a step when its
    fit is at least `join_share` of that step's own match; a group with no fit over `min_fit` is other work."""
    from scipy.optimize import linear_sum_assignment
    c = _cfg()
    if not steps:
        return {}
    docs: dict[str, Counter] = {}
    for gid, g in ev.dropna(subset=["grp"]).groupby("grp"):
        cnt: Counter = Counter()
        for (app, scr, act), sec in g.groupby(["app", "screen_clean", "action_clean"], dropna=False)["sec"].sum().items():
            for w in _words(f"{app} {scr} {act}"):
                cnt[w] += float(sec)
        docs[gid] = cnt
    sd = {}
    for s in steps:                       # the step's own name counts more than its description and stage
        cnt = Counter(_words(f"{s.get('description') or ''} {s.get('stage') or ''}"))
        for w in _words(s["step"]):
            cnt[w] += float(c["name_boost"])
        sd[s["step"]] = cnt
    n_docs = len(docs) + len(sd)
    df: Counter = Counter()
    for cnt in list(docs.values()) + list(sd.values()):
        df.update(set(cnt))
    idf = {w: math.log(1 + n_docs / df[w]) for w in df}

    def vec(cnt):
        v = {w: (1 + math.log(1 + n)) * idf[w] for w, n in cnt.items() if n > 0}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {w: x / norm for w, x in v.items()}
    gv = {g: vec(v) for g, v in docs.items()}
    sv = {s: vec(v) for s, v in sd.items()}
    G, S = list(gv), list(sv)
    M = np.array([[sum(x * sv[s].get(w, 0.0) for w, x in gv[g].items()) for s in S] for g in G]) if G and S else np.zeros((0, 0))
    out: dict[str, dict] = {}
    anchor: dict[str, float] = {}
    if M.size:
        r, cidx = linear_sum_assignment(-M)
        for i, j in zip(r, cidx):
            if M[i, j] >= float(c["min_fit"]):
                out[G[i]] = {"step": S[j], "fit": round(float(M[i, j]), 3), "how": "best match"}
                anchor[S[j]] = float(M[i, j])
        for i, g in enumerate(G):
            if g in out:
                continue
            j = int(M[i].argmax())
            if M[i, j] >= float(c["min_fit"]) and M[i, j] >= float(c["join_share"]) * anchor.get(S[j], 1.0):
                out[g] = {"step": S[j], "fit": round(float(M[i, j]), 3), "how": "also fits"}
            else:
                out[g] = {"step": None, "fit": round(float(M[i, j]) if S else 0.0, 3), "how": "other work"}
    return out


def stage_groups(ev: pd.DataFrame) -> dict[str, str]:
    """Local stage hint: groups that the same people work on in the same days (cosine of hours per person-day)."""
    import networkx as nx
    c = _cfg()
    x = ev.dropna(subset=["grp"]).assign(day=ev["ts"].dt.date.astype(str))
    m = x.groupby(["grp", "actor", "day"])["sec"].sum().unstack([1, 2]).fillna(0)
    if len(m) <= 1:
        return {g: "S1" for g in m.index}
    v = m.values / np.maximum(np.linalg.norm(m.values, axis=1, keepdims=True), 1e-9)
    sim = v @ v.T
    G = nx.Graph()
    G.add_nodes_from(m.index)
    for i in range(len(m.index)):
        for j in range(i + 1, len(m.index)):
            if sim[i, j] > 0:
                G.add_edge(m.index[i], m.index[j], weight=float(sim[i, j]))
    comms = nx.community.louvain_communities(G, weight="weight", resolution=float(c["stage_resolution"]),
                                             seed=int(c["seed"]))
    return {g: f"S{i + 1}" for i, cm in enumerate(comms) for g in cm}


_HALF = 0.5                                   # the median: half of the weight on either side


def precedence(ev: pd.DataFrame) -> dict[str, float]:
    """group -> 0..1, how early in the data's period its work usually happens (the time-weighted median moment of
    its events, 0 = start of the data, 1 = end). Only a hint for the business order when neither documents nor the
    AI give one: without a case ID, hand-overs between people are not seen. Measured on three ground-truth
    datasets it ranked the steps close to the true order (rank correlation 0.90-0.99), where which step comes
    first inside one person's session did not (-0.13 to 0.07): a session picks up work of several cases."""
    x = ev.dropna(subset=["grp", "ts"])
    if x.empty:
        return {}
    t = x["ts"].astype("int64").astype(float)
    lo, hi = float(t.min()), float(t.max())
    span = (hi - lo) or 1.0
    x = x.assign(t=(t - lo) / span, w=x["sec"].fillna(0.0) + 1e-6).sort_values(["grp", "t"])
    cum = x.groupby("grp")["w"].cumsum() / x.groupby("grp")["w"].transform("sum")
    med = x[cum >= _HALF].groupby("grp")["t"].first()
    return {g: round(float(v), 4) for g, v in med.items()}


def run(folder: Path, steps: list[dict] | None = None) -> dict:
    """Discover the step groups of an analysis; save nc_discovery.json and return it."""
    folder = Path(folder)
    c = _cfg()
    cols = ["eid", "ts", "ts_end", "actor", "app", "screen_clean", "action_clean", "active_s", "is_generic", "unit_id",
            "l1", "l2", "l3"]
    ev = pd.read_parquet(folder / "nc_events_clean.parquet")
    ev = ev[[c for c in cols if c in ev.columns]].sort_values(["actor", "ts"], kind="stable").reset_index(drop=True)
    ev["sec"] = _seconds(ev)
    ev["sess"] = _sessions(ev)
    ev["is_generic"] = ev["is_generic"].fillna(False) | shell(ev)
    lab, units, ents = groups(ev)
    lab = merge_small(ev, lab)
    hours = ev.groupby(ev["unit_id"].map(lab))["sec"].sum().sort_values(ascending=False)
    rename = {k: f"G{i + 1:02d}" for i, k in enumerate(hours.index)}          # G01 = most hours
    lab = {u: rename.get(k, k) for u, k in lab.items()}
    ev["grp"] = fill_generic(ev, lab)
    sug = suggest(ev, steps or [])
    stg = stage_groups(ev)
    prec = precedence(ev)
    tot = float(ev["sec"].sum()) or 1.0
    # AI cards for the largest groups until card_coverage of the hours (at most max_cards); the rest stay listed
    gh = ev.groupby("grp")["sec"].sum().sort_values(ascending=False)
    cum = (gh.cumsum() / (gh.sum() or 1.0)).shift(fill_value=0)
    carded = set(gh[(cum < float(c["card_coverage"]))].index[:int(c["max_cards"])])
    card_list = cards(ev, ents, rare_words(ev), carded)
    by_card = {cd["id"]: cd for cd in card_list}
    out_groups = []
    for gid, g in ev.dropna(subset=["grp"]).groupby("grp"):
        mem = units[units.index.map(lab) == gid].sort_values("sec", ascending=False)
        lab_share = None
        if "l3" in g and g["l3"].notna().any():
            vc = g.groupby(g["l3"].fillna("(no label)"))["sec"].sum().sort_values(ascending=False)
            lab_share = {k: round(float(v) / float(g["sec"].sum() or 1), 3) for k, v in vc.head(3).items()}
        out_groups.append({"id": gid, "hours": round(float(g["sec"].sum()) / 3600, 4),
                           "share_of_hours": round(float(g["sec"].sum()) / tot, 4),
                           "units": [{"unit_id": u, "app": r.app, "screen": r.screen, "action": r.action,
                                      "hours": round(float(r.sec) / 3600, 4)} for u, r in mem.iterrows()],
                           "card": by_card.get(gid), "suggestion": sug.get(gid), "stage_hint": stg.get(gid),
                           "precedence": prec.get(gid),
                           "export_labels": lab_share})
    out_groups.sort(key=lambda g: -g["hours"])
    res = {"groups": out_groups, "entity_words": len(ents), "units": int(len(units)), "overview": overview(ev),
           "linked_share": round(float(ev.loc[ev["grp"].notna(), "sec"].sum()) / tot, 4),
           "generic_share": round(float(ev.loc[ev["is_generic"].fillna(False), "sec"].sum()) / tot, 4),
           "steps_used": [s["step"] for s in steps or []]}
    (folder / FILE).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return res


def load(folder: Path) -> dict | None:
    p = Path(folder) / FILE
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
