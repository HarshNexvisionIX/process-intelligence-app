"""Studio: the ProcessLens Studio screens (the v2.13 look) on THIS app's engine.

Additive only: its own routes under /api/studio, read from the job folders the classic workflow writes. Nothing in
the classic app changes. The Studio screens ask for one "analysis" object; it is built here from the converted
events of a job (events.parquet in case-ID mode, nc_events.parquet in no-case mode) with DuckDB.

    process / non-process (A2)  the export's own flag column when one is mapped (1/true/yes/process -> Process,
                                0/false/no/non-process -> Non-process, anything else -> Unclassified), else the
                                applications ticked by hand, else Unclassified for every event
    hours                       active seconds, else end - start, else the gap to the same person's next event on
                                the same day capped at duration_cap_seconds (marked "estimated")
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb
import pandas as pd
from app.api import studio_discovery as disc
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core import jobs
from app.core.config import settings
from app.core.db import sql_literal

router = APIRouter(prefix="/api/studio")

# Studio field -> the role of each engine (None: that engine has no such role)
CASE_ROLE = {"timestamp": "timestamp", "participant": "resource", "application": "application",
             "activity": "activity", "title": "window_title", "case_id": "case_id", "level1": "level1",
             "level2": "stage", "level3": "level3", "duration": "active_time", "end_timestamp": "end_timestamp"}
NOCASE_COL = {"timestamp": "ts", "participant": "actor", "application": "app", "activity": "action",
              "title": "screen", "case_id": "case_id", "level1": "l1", "level2": "l2", "level3": "l3",
              "duration": "active_s", "end_timestamp": "ts_end"}
FIELDS = list(CASE_ROLE) + ["process_flag", "device"]
LABELS = {"timestamp": "Event timestamp", "participant": "Participant", "application": "Application name",
          "activity": "Activity alias", "title": "Screen / window title", "case_id": "Case ID",
          "level1": "Level 1", "level2": "Level 2", "level3": "Level 3", "duration": "Activity duration",
          "end_timestamp": "End timestamp", "process_flag": "Process / non-process flag", "device": "Device ID"}
FLAG_HINTS = ("is_process_application", "process_flag", "process_application", "application_type",
              "process_non_process", "is_process", "process_app_flag")
PROCESS_TRUE = ("1", "true", "yes", "y", "process", "process application", "process app", "p", "business")
PROCESS_FALSE = ("0", "false", "no", "n", "non-process", "non process", "nonprocess", "non process application",
                 "personal")


def _server():
    from app.api import server               # lazy: server imports this module
    return server


def _cfg() -> dict:
    return settings().get("studio") or {}


# --------------------------------------------------------------------------- upload
def _case_rows(flag: str | None) -> dict | None:
    """The rows that should carry a case ID: the rows the file's process / non-process flag marks as process work
    (settings intake.case_coverage_basis: process_rows). Work outside the process (e-mail, chat, file handling) has
    no case, so it must not decide whether the file has case IDs. None = every row counts."""
    if not flag or settings()["intake"].get("case_coverage_basis", "process_rows") != "process_rows":
        return None
    return {"column": flag, "values": list(PROCESS_TRUE)}


def _case_cover(job: dict, col: str | None, flag: str | None = None) -> float:
    """Share of the rows with a case ID in `col`: of the process rows when the file has a process flag (the case
    rule, intake.min_case_coverage), else of all rows."""
    if not col:
        return 0.0
    from app.core.mapping import case_rows_sql
    cr = _case_rows(flag)
    where = case_rows_sql({"case_rows": cr}) if cr else "TRUE"
    q = col.replace('"', '""')
    n, filled = _server()._con(job).execute(
        f'SELECT COUNT(*), COUNT(NULLIF(trim(CAST("{q}" AS VARCHAR)), \'\')) FROM src WHERE {where}').fetchone()
    return filled / n if n else 0.0


def _meta(job: dict, profile: dict) -> dict:
    """The Studio's dataset object: columns, the suggested mapping per Studio field, the applications."""
    det = dict(profile.get("detection") or {})
    mode = "case" if det.get("workflow") == "case" else "nocase"
    names = [c["name"] for c in profile.get("columns", [])]
    sug: dict[str, str | None] = {f: None for f in FIELDS}
    case_s = {r: (v or {}).get("column") for r, v in ((profile.get("case") or {}).get("suggested") or {}).items()}
    rule = float(settings()["intake"]["min_case_coverage"])
    low = {n.lower(): n for n in names}
    flag = next((low[h] for h in FLAG_HINTS if h in low), None)
    cover = _case_cover(job, case_s.get("case_id"), flag) if case_s.get("case_id") else 0.0
    # shown on the coverage gate (no-case files too), but only for a column that is a case ID by its name or by the
    # mode detection: a free-text column guessed as the case column (a window title) is filled on every row and
    # would read as "100% of rows have a case ID"
    from app.core.mapping import name_score
    found = {c.get("column") for c in det.get("candidates") or [] if c.get("passed")} | {det.get("column")}
    col = case_s.get("case_id")
    shown = col if col and (col in found or name_score(col, "case_id") >= 0.6) else None
    if (job.get("studio_case_column"), job.get("studio_case_cover")) != (shown, round(100 * cover, 1) if shown else None):
        job["studio_case_cover"] = round(100 * cover, 1) if shown else None
        job["studio_case_column"] = shown
        jobs.save_job(job)
    if mode == "case":
        if cover < rule:      # the case rule on the rows that should carry a case (process rows when flagged)
            mode = "nocase"
            det["workflow"] = "nocase"
            det["message"] = (f"No case ID mode: column {case_s.get('case_id')} has a case ID on only {cover:.1%} of "
                              f"{'the process' if flag else 'all'} rows (under {rule:.0%}), so the file is analysed "
                              "without case IDs. "
                              + str(det.get("message") or ""))
    nc_s = (profile.get("nocase") or {}).get("suggested") or {}
    for f in CASE_ROLE:
        # each engine's own suggestions; no-case mode never takes a case ID from the case-mode guess
        sug[f] = case_s.get(CASE_ROLE[f]) if mode == "case" else nc_s.get(NOCASE_COL[f])
    if mode == "nocase":
        sug["title"] = nc_s.get("screen") or nc_s.get("text")
        # the no-case engine may suggest nothing before its own import step: then the column guesses of the
        # case profile are used for the plain fields
        fallback = {"timestamp": "timestamp", "participant": "resource", "application": "application",
                    "activity": ("action", "activity"), "title": "window_title", "duration": "active_time",
                    "end_timestamp": "end_timestamp", "level1": "level1", "level2": "stage", "level3": "level3"}
        for f, roles in fallback.items():
            if not sug.get(f):
                for r in (roles if isinstance(roles, tuple) else (roles,)):
                    if case_s.get(r):
                        sug[f] = case_s[r]
                        break
        # the case ID column found is still filled in, so it can be checked: the analysis applies the coverage
        # rule (intake.min_case_coverage of all rows) to it and says why the file runs without case IDs
        # (only a column the mode detection itself found case-like; never a plain ID or row number)
        found = {c.get("column") for c in det.get("candidates") or [] if c.get("passed")} | {det.get("column")}
        sug["case_id"] = case_s.get("case_id") if case_s.get("case_id") in found else None
    elif not sug["title"]:
        sug["title"] = nc_s.get("screen") or nc_s.get("text")
    # one column, one field: a suggestion already taken by an earlier field is dropped
    seen = set()
    for f in [f for f in FIELDS if f != "title"] + ["title"]:  # title is the weakest guess, so it yields
        if sug.get(f) in seen:
            sug[f] = None
        elif sug.get(f):
            seen.add(sug[f])
    low = {n.lower(): n for n in names}
    sug["process_flag"] = next((low[h] for h in FLAG_HINTS if h in low), None)
    apps: list[str] = []
    if sug["application"]:
        try:
            con = _server()._con(job)
            col = sug["application"].replace('"', '""')
            apps = [r[0] for r in con.execute(f'SELECT CAST("{col}" AS VARCHAR) a, COUNT(*) n FROM src '
                                              'WHERE "' + col + '" IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 500')
                    .fetchall()]
        except Exception:                                     # noqa: BLE001 - the list is a convenience only
            apps = []
    return {"dataset_id": job["job_id"], "rows": profile.get("rows"), "row_count": profile.get("rows") or job.get("rows") or 0, "mode": mode, "detection": det,
            "columns": [{"name": c["name"], "type": c.get("dtype") or c.get("type"),
                         "missing_pct": c.get("missing_pct"), "examples": c.get("examples")}
                        for c in profile.get("columns", [])],
            "suggested_mapping": sug, "applications": apps, "source_name": job.get("source_name")}


@router.get("/health")
def health():
    return {"status": "ok", "app": "ProcessLens Studio", "engine": "ProcessLens", "version": "studio-1"}


@router.post("/upload")
async def upload(files: list[UploadFile] = File(...)):
    srv = _server()
    out = await srv.create_job(files=files, dataset_class=str(_cfg().get("dataset_class", "public")),
                               process="", new_process="")
    job = jobs.load_job(out["job"]["job_id"])
    job["studio"] = True                       # listed in the Studio's workspace menu
    jobs.save_job(job)
    return _meta(job, out["profile"])


@router.get("/datasets")
def datasets():
    """The Studio's datasets (uploaded here), newest first, for the workspace menu."""
    out = []
    for j in jobs.list_jobs():
        folder = jobs.job_folder(j["job_id"])
        if not (j.get("studio") or (folder / "studio_options.json").exists()):
            continue
        out.append({"dataset_id": j["job_id"], "file": j.get("source_name"), "created": j.get("created_at") or j.get("created"),
                    "rows": j.get("rows"), "mode": j.get("mode"), "process_name": _display(j.get("process")),
                    "analysed": (folder / "studio_options.json").exists()})
    return sorted(out, key=lambda x: str(x.get("created") or ""), reverse=True)


# --------------------------------------------------------------------------- process library
class NewProcess(BaseModel):
    name: str


def _process_row(key: str) -> dict:
    from app.core import knowledge
    from app.nocase import library as packs
    pack = packs.load_pack(key) or {}
    name = packs.display_name(key)
    docs = [d for d in knowledge.list_sources(name) if d.get("status") == "active"]
    return {"key": key, "name": name, "stages": len(pack.get("stages") or []),
            "steps": sum(len(st.get("steps") or []) for st in pack.get("stages") or []),
            "status": packs.provenance(pack)["label"], "documents": len(docs),
            "analyses": sum(1 for j in jobs.list_jobs() if j.get("process") == key)}


@router.get("/processes")
def processes():
    from app.nocase import library as packs
    return [_process_row(k) for k in packs.user_processes()]


@router.post("/processes")
def new_process(body: NewProcess):
    """A new, empty process in the library; its stages and steps come from its documents, from AI discovery on a
    dataset (approved by name) or from the reviewer."""
    from app.nocase import library as packs
    name = body.name.strip()
    key = packs.process_key(name)
    if not key:
        raise HTTPException(400, "Enter a process name with letters or digits.")
    same = next((k for k in packs.user_processes() if k == key or packs.process_key(packs.display_name(k)) == key), None)
    if same:
        raise HTTPException(400, f"A process named \"{packs.display_name(same)}\" already exists.")
    return _process_row(packs.create_pack(name))


@router.get("/processes/{key}")
def process_detail(key: str):
    from app.core import knowledge
    from app.nocase import library as packs
    if key not in packs.user_processes():
        raise HTTPException(404, "Unknown process.")
    pack = packs.load_pack(key) or {}
    name = packs.display_name(key)
    stages = [{"name": st.get("name"), "steps": [{"name": sp.get("name"), "description": sp.get("description") or
                                                  sp.get("definition") or "",
                                                  "activities": [a.get("name") if isinstance(a, dict) else str(a)
                                                                 for a in (sp.get("activities") or [])]}
                                                 for sp in st.get("steps") or []]}
              for st in pack.get("stages") or []]
    docs = [{"id": d.get("id"), "title": d.get("title"), "kind": d.get("kind"), "status": d.get("status"),
             "added": d.get("added_at") or d.get("added")} for d in knowledge.list_sources(name)]
    analyses = [{"dataset_id": j["job_id"], "file": j.get("source_name"), "created": j.get("created_at") or j.get("created"),
                 "mode": j.get("mode"), "rows": j.get("rows"),
                 "studio": bool(j.get("studio") or (jobs.job_folder(j["job_id"]) / "studio_options.json").exists())}
                for j in jobs.list_jobs() if j.get("process") == key]
    return _clean({**_process_row(key), "provenance": packs.provenance(pack), "stage_list": stages,
                   "document_list": docs, "analysis_list": analyses})


@router.post("/processes/{key}/documents")
async def process_documents(key: str, files: list[UploadFile] = File(...)):
    """Add process documents (SOP, notes, interview transcripts) to the library entry."""
    from app.core import knowledge
    from app.nocase import library as packs
    if key not in packs.user_processes():
        raise HTTPException(404, "Unknown process.")
    name = packs.display_name(key)
    added, messages = [], []
    have = {s["title"].lower() for s in knowledge.list_sources(name) if s["status"] == "active"}
    for up in files:
        data = await up.read()
        if Path(up.filename).stem.lower() in have:
            messages.append(f"{up.filename}: already added for this process")
            continue
        kind = "transcript" if up.filename.lower().endswith((".vtt", ".srt")) else "sop"
        try:
            _src, msgs = knowledge.add_source(name, kind, up.filename, data, None, "user", None, [])
            messages += [f"{up.filename}: {m}" for m in msgs]
            added.append(up.filename)
            if up.filename.lower().endswith((".txt", ".md", ".docx", ".pdf")):
                d = packs.pack_dir(key) / "docs"
                d.mkdir(parents=True, exist_ok=True)
                (d / up.filename).write_bytes(data)
        except ValueError as err:
            messages.append(f"{up.filename}: {err}")
    return {"added": added, "messages": messages, "process": process_detail(key)}


@router.get("/datasets/{job_id}")
def dataset(job_id: str):
    """The dataset object (columns, suggested mapping, applications). Profiling a large file takes half a minute,
    so it is kept in studio_meta.json until the uploaded file, the settings or the code change."""
    import hashlib
    srv = _server()
    job = srv._job(job_id)
    folder = jobs.job_folder(job_id)
    raw = folder / "raw"
    parts = [f"{q.name}:{q.stat().st_mtime_ns}:{q.stat().st_size}" for q in sorted(raw.glob("*"))] if raw.exists() else []
    parts += [str(Path(m).stat().st_mtime_ns) for m in (__file__, srv.__file__)]
    parts.append(json.dumps(settings(), sort_keys=True, default=str))
    key = hashlib.sha256("|".join(parts).encode()).hexdigest()
    cache = folder / "studio_meta.json"
    if cache.exists():
        try:
            d = json.loads(cache.read_text(encoding="utf-8"))
            if d.get("key") == key:
                return d["meta"]
        except ValueError:
            pass
    meta = _meta(job, srv._profile_payload(job))
    cache.write_text(json.dumps({"key": key, "meta": meta}, ensure_ascii=False, default=str), encoding="utf-8")
    return meta


# --------------------------------------------------------------------------- analyse
class Business(BaseModel):
    process_name: str = ""
    by: str = ""
    no_documents_reason: str = ""


class AnalysisOptions(BaseModel):
    dataset_id: str
    mapping: dict[str, str | None]
    duration_unit: str = "seconds"
    duration_cap_seconds: int = Field(300, ge=15, le=3600)
    use_process_flag: bool = True
    process_apps: list[str] = Field(default_factory=list)
    min_active_days: int = Field(5, ge=1, le=365)
    case_granularity: str = "level2"
    navigation_view: str = "heuristic business stage"
    session_gap_minutes: int = Field(30, ge=1, le=240)
    organization_terms: list[str] = Field(default_factory=list)
    business: Business = Field(default_factory=Business)


def _opts_path(job_id: str) -> Path:
    return jobs.job_folder(job_id) / "studio_options.json"


def _link_business(job: dict, b: Business) -> dict:
    """The process and its Business context, as the classic workflow needs them (documents or a reason)."""
    srv = _server()
    name = b.process_name.strip()
    if name and (not job.get("process") or not srv.context_done(job)):
        from app.nocase import library as packs
        key = packs.process_key(name)
        # an existing process of the library: same key, or the same name ignoring case and spacing
        existing = next((k for k in packs.user_processes()
                         if k == key or packs.process_key(packs.display_name(k)) == key), None)
        if existing and existing != job.get("process"):
            srv._link_process(job, existing, "")
        elif not existing and (not job.get("process") or packs.process_key(packs.display_name(job["process"])) != key):
            srv._link_process(job, "", name)
        job = jobs.load_job(job["job_id"])
    if job.get("process") and not srv.context_done(job) and b.by.strip():
        try:   # documents added for the process, or the reason there are none (the app's own rule)
            srv.confirm_context(job["job_id"], srv.ContextConfirm(by=b.by, no_documents_reason=b.no_documents_reason))
        except HTTPException:
            pass
        job = jobs.load_job(job["job_id"])
    return job


def _context_view(srv, job: dict) -> dict:
    from app.core import knowledge
    from app.nocase import library as packs
    docs = [s["title"] for s in knowledge.list_sources(packs.display_name(job["process"])) if s["status"] == "active"] \
        if job.get("process") else []
    return {"process": job.get("process"), "process_name": packs.display_name(job["process"]) if job.get("process") else "",
            "business_context": job.get("business_context"), "context_done": srv.context_done(job), "documents": docs}


@router.get("/context/{job_id}")
def context_get(job_id: str):
    """The saved Business context of a dataset (also before its first analysis), so a reload shows it again."""
    srv = _server()
    return _context_view(srv, srv._job(job_id))


@router.post("/context/{job_id}")
def context(job_id: str, b: Business):
    """Link the process (and confirm the Business context when the name and documents or a reason are given)."""
    srv = _server()
    if not b.process_name.strip():
        raise HTTPException(400, "Enter the process name.")
    job = _link_business(srv._job(job_id), b)
    return _context_view(srv, job)


DESCRIPTION_FILE = "process_description.txt"      # the Process Map's business context, kept with the process documents


class Description(BaseModel):
    text: str = ""


@router.get("/description/{job_id}")
def description_get(job_id: str):
    """The process definition / business context typed on the Process Map (stored with the process documents)."""
    from app.nocase import library as packs
    job = _server()._job(job_id)
    if not job.get("process"):
        return {"text": ""}
    f = packs.pack_dir(job["process"]) / "docs" / DESCRIPTION_FILE
    return {"text": f.read_text(encoding="utf-8") if f.exists() else ""}


@router.post("/description/{job_id}")
def description_save(job_id: str, b: Description):
    """Save (or replace) the business context. It is a process document: the AI design reads it (masked), and the
    earlier version is kept in the document list as excluded, so the process library shows what was used."""
    from app.core import knowledge
    from app.nocase import library as packs
    job = _server()._job(job_id)
    if not job.get("process"):
        raise HTTPException(400, "Save the Business context (process name) in Data & Settings first.")
    text = b.text.strip()[:3000]
    d = packs.pack_dir(job["process"]) / "docs"
    f = d / DESCRIPTION_FILE
    if (f.read_text(encoding="utf-8") if f.exists() else "") == text:
        return {"saved": False, "text": text}
    name = packs.display_name(job["process"])
    for s in knowledge.list_sources(name):
        if s.get("status") == "active" and str(s.get("title") or "").lower() == Path(DESCRIPTION_FILE).stem:
            knowledge.update_source(name, s["id"], status="excluded")
    if text:
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
        knowledge.add_source(name, "sop", DESCRIPTION_FILE, text.encode("utf-8"), None, "user", None, [])
    elif f.exists():
        f.unlink()
    return {"saved": True, "text": text}

@router.post("/analyze")
def analyze(cfg: AnalysisOptions):
    with _server()._HEAVY:                 # the conversion of a large file is one heavy computation (memory)
        return _analyze(cfg)


def _analyze(cfg: AnalysisOptions):
    srv = _server()
    job = srv._job(cfg.dataset_id)
    if cfg.duration_unit not in ("seconds", "milliseconds", "minutes", "hours"):
        raise HTTPException(422, "Invalid duration unit.")
    m = {k: v for k, v in cfg.mapping.items() if k in FIELDS and v}
    for req in ("timestamp", "participant", "application", "activity"):
        if not m.get(req):
            raise HTTPException(422, "Required mapping: timestamp, participant, application, activity")
    used: dict[str, list[str]] = {}
    for f, col in m.items():
        if f != "title":                       # the title may repeat another field's column (shown only)
            used.setdefault(col, []).append(LABELS.get(f, f))
    dup = [f"{' and '.join(v)} use the same column \"{k}\"" for k, v in used.items() if len(v) > 1]
    if dup:
        raise HTTPException(422, "Each field needs its own column: " + "; ".join(dup) + ". Change one of them.")
    prof = srv._profile_payload(job)
    # the user's own Case ID mapping decides, by this app's rule: case IDs on at least min_case_coverage of all rows
    # (measured on the process rows when the process / non-process flag is mapped and used: work outside the process
    # has no case and must not decide the mode)
    flag = m.get("process_flag") if cfg.use_process_flag else None
    mode = ("case" if m.get("case_id")
            and _case_cover(job, m["case_id"], flag) >= float(settings()["intake"]["min_case_coverage"]) else "nocase")
    folder = jobs.job_folder(job["job_id"])
    if mode == "case":
        mapping = {CASE_ROLE[f]: c for f, c in m.items() if f in CASE_ROLE}
        # the screen title is only shown on the Studio screens (read from the source row), so it may share a column
        # with another field; the case engine itself needs one column per role
        if mapping.get("window_title") and list(mapping.values()).count(mapping["window_title"]) > 1:
            mapping.pop("window_title")
        r = srv.convert_case(job["job_id"], srv.CaseConvert(mapping=mapping, case_rows=_case_rows(flag)))
        if not r.get("ok", True) and r.get("checks"):
            bad = [c["message"] for c in r["checks"] if not c.get("ok") and c.get("severity") == "error"]
            if bad:
                raise HTTPException(400, " ".join(bad))
    else:
        # start from the no-case engine's own suggestions (every column it knows), then the Studio mapping on top
        nc_s = dict((prof.get("nocase") or {}).get("suggested") or {})
        # the title field keeps whichever no-case role ("screen" or "text") the engine gave that column
        title_role = "text" if m.get("title") and nc_s.get("text") == m.get("title") else "screen"
        for f, std in NOCASE_COL.items():
            if f == "title":
                nc_s.pop(title_role, None)
                if m.get("title"):
                    nc_s[title_role] = m["title"]
            elif m.get(f):
                nc_s[std] = m[f]
            else:
                nc_s.pop(std, None)
        # an engine guess left for a role the Studio does not set must not reuse a column the user mapped elsewhere
        mine = {NOCASE_COL[f]: c for f, c in m.items() if f in NOCASE_COL}
        mine[title_role] = m.get("title")
        taken = {c for c in mine.values() if c}
        nc_s = {k: v for k, v in nc_s.items() if k in mine or v not in taken}
        cols = {k: v for k, v in nc_s.items() if v}
        srv.convert_nocase(job["job_id"], srv.NcConvert(columns=cols, dataset_class=job.get("dataset_class", "public")))
    job = _link_business(jobs.load_job(job["job_id"]), cfg.business)
    _opts_path(job["job_id"]).write_text(cfg.model_dump_json(indent=1), encoding="utf-8")
    if mode == "case":
        srv.run_quality(job["job_id"])
        if srv.context_done(job):
            srv.run_analysis(job["job_id"])
            _facts(job["job_id"])
    out = build(job["job_id"])
    if mode != "case":
        _warm_catalogue(job["job_id"])
    return out


def _facts(job_id: str) -> None:
    """The checked facts the readout is written from: the report built WITHOUT AI (its AI requests are only kept
    for approval)."""
    try:
        _server().report_generate(job_id, use_ai=False)
    except HTTPException:
        pass


@router.post("/refresh/{job_id}")
def refresh(job_id: str):
    """After the steps are approved (no-case) or the context is filled: run the analysis and rebuild the facts."""
    srv = _server()
    job = srv._job(job_id)
    if not srv.context_done(job):
        raise HTTPException(400, "Fill in Business context in Data & Settings first.")
    if srv.mode_of(job) == "case":            # no-case: the run is started and watched through /api/jobs/{id}/run
        srv.run_quality(job_id)
        srv.run_analysis(job_id)
    _facts(job_id)
    return build(job_id)


@router.get("/options/{job_id}")
def options(job_id: str):
    """The settings of the last Studio analysis of a dataset (to reopen it after a page reload)."""
    _server()._job(job_id)
    p = _opts_path(job_id)
    if not p.exists():
        raise HTTPException(404, "Not analysed in the Studio yet.")
    return json.loads(p.read_text(encoding="utf-8"))


@router.get("/analysis/{job_id}")
def analysis(job_id: str):
    return build(job_id)


# --------------------------------------------------------------------------- the analysis object

def _save_process_flag(folder, rows) -> None:
    """The export's own process / non-process flag per event (eid -> True / False / None) for the no-case engine:
    an event the export marks as non-process is never linked to a process step (nocase.respect_process_flag),
    unless the event carries the file's own label of an approved step. No flag mapped (or not used): no file."""
    from app.nocase.engine.catalogue import FLAG_FILE
    path = Path(folder) / FLAG_FILE
    if rows is None or "__flag" not in getattr(rows, "columns", []):
        if path.exists():
            path.unlink()
        return
    v = rows["__flag"].astype("string").str.strip().str.lower()
    out = pd.DataFrame({"eid": rows["eid"].astype("int64"),
                        "process": v.map(lambda x: True if x in PROCESS_TRUE else (False if x in PROCESS_FALSE else None))})
    out["process"] = out["process"].astype("boolean")
    if not path.exists() or not pd.read_parquet(path).equals(out):
        out.to_parquet(path, index=False)


COPY_COL = re.compile(r"copy.?paste|clipboard", re.I)     # a column counting copy / paste actions per event
CLICK_COL = re.compile(r"alias|action|click", re.I)        # the click names (case ID files keep them as attr_*)


def _events_view(con, job: dict, folder: Path, opts: AnalysisOptions) -> dict:
    """Create view `ev` (ts, day, person, app, activity, case_id, l1, l2, l3, device, secs, app_type) and say how
    the hours and the process split were made."""
    mode = job.get("mode") or ("case" if (folder / "events.parquet").exists() else "nocase")
    srv = _server()
    mult = {"seconds": 1, "milliseconds": .001, "minutes": 60, "hours": 3600}[opts.duration_unit]
    flag_col = opts.mapping.get("process_flag") if opts.use_process_flag else None
    dev_col = opts.mapping.get("device")
    if mode == "case":
        path = folder / "events.parquet"
        cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet({sql_literal(path.as_posix())})").fetchall()}
        src = f"read_parquet({sql_literal(path.as_posix())})"

        def attr(c):
            return f'"attr_{c.lower()}"' if c and f"attr_{c.lower()}" in cols else None
        flag = attr(flag_col) if flag_col else None
        dev = attr(dev_col) if dev_col else None
        cp = next((f'"{c}"' for c in sorted(cols) if c.startswith("attr_") and COPY_COL.search(c)), None)
        click = next((f'"{c}"' for c in sorted(cols) if c.startswith("attr_") and CLICK_COL.search(c)), None)
        title_col = opts.mapping.get("title")
        joined, title_sql = "", "NULL"
        if title_col and "src_row" in cols and title_col in {r[0] for r in srv._con(job).execute("DESCRIBE src").fetchall()}:
            # src_row is the row_number() OVER () of the source view, the same key the case import used
            rows = srv._con(job).execute(f'SELECT row_number() OVER () AS src_row, CAST("{title_col}" AS VARCHAR) AS __title '
                                         f"FROM src").df()
            con.register("__src_title", rows)
            joined, title_sql = " e LEFT JOIN __src_title x USING (src_row)", "x.__title"
        base = (f"SELECT ts_start AS ts, {'src_row' if 'src_row' in cols else 'NULL'} AS ord, ts_end, resource AS person, application AS app, activity, case_id, "
                f"level1 AS l1, stage AS l2, level3 AS l3, active_s * {mult} AS dur, {title_sql} AS title, "
                f"{'CAST(' + flag + ' AS VARCHAR)' if flag else 'NULL'} AS flag, "
                f"{'CAST(' + dev + ' AS VARCHAR)' if dev else 'NULL'} AS device, NULL AS step_link, "
                f"{'TRY_CAST(' + cp + ' AS DOUBLE)' if cp else 'NULL'} AS cp, "
                f"{'CAST(' + click + ' AS VARCHAR)' if click else 'NULL'} AS click FROM {src}{joined} "
                f"WHERE ts_start IS NOT NULL")
        flag_found = bool(flag) or not flag_col
    else:
        path = folder / "nc_events.parquet"
        src = f"read_parquet({sql_literal(path.as_posix())})"
        extra, joined = [], ""
        sc = {r[0] for r in srv._con(job).execute("DESCRIBE src").fetchall()}
        flag_ok = flag_col in sc
        dev_ok = dev_col in sc
        cp_col = next((c for c in sorted(sc) if COPY_COL.search(c)), None)
        if not flag_ok:
            _save_process_flag(folder, None)
        if flag_ok or dev_ok or cp_col:
            # the source row of every event: the same row_number() OVER () the no-case import gives it (eid)
            pick = ", ".join(([f'CAST("{flag_col}" AS VARCHAR) AS __flag'] if flag_ok else []) +
                             ([f'CAST("{dev_col}" AS VARCHAR) AS __dev'] if dev_ok else []) +
                             ([f'TRY_CAST("{cp_col}" AS DOUBLE) AS __cp'] if cp_col else []))
            rows = srv._con(job).execute(f"SELECT row_number() OVER () AS eid, {pick} FROM src").df()
            con.register("__src_extra", rows)
            joined = " LEFT JOIN __src_extra x USING (eid)"
            if flag_ok:
                _save_process_flag(folder, rows[["eid", "__flag"]])
        # after the no-case run: the approved step each event is linked to (Process / Non-process when the export
        # has no flag and no applications are ticked)
        clean = folder / "nc_events_clean.parquet"
        step_link = "NULL"
        if clean.exists() and "step" in {r[0] for r in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet({sql_literal(clean.as_posix())})").fetchall()}:
            joined += (f" LEFT JOIN (SELECT eid, CAST(step AS VARCHAR) AS __step FROM "
                       f"read_parquet({sql_literal(clean.as_posix())})) sl USING (eid)")
            step_link = "sl.__step"
        base = (f"SELECT e.ts, e.eid AS ord, e.ts_end, e.actor AS person, e.app, e.action AS activity, e.case_id, e.l1, e.l2, e.l3, "
                f"e.active_s * {mult} AS dur, COALESCE(e.screen, e.text) AS title, {'x.__flag' if flag_ok else 'NULL'} AS flag, "
                f"{'x.__dev' if dev_ok else 'NULL'} AS device, {step_link} AS step_link, "
                f"{'x.__cp' if cp_col else 'NULL'} AS cp, e.action AS click FROM {src} e{joined} "
                f"WHERE e.ts IS NOT NULL")
        flag_found = flag_ok or not flag_col
    con.execute(f"CREATE OR REPLACE TEMP VIEW raw AS {base}")
    has_dur = con.execute("SELECT COUNT(dur), COUNT(ts_end) FROM raw").fetchone()
    cap = int(opts.duration_cap_seconds)
    if has_dur[0]:
        secs, method, est = "COALESCE(GREATEST(dur, 0), 0)", "reported duration", False
    elif has_dur[1]:
        secs, method, est = "COALESCE(GREATEST(epoch(ts_end) - epoch(ts), 0), 0)", "end minus start", False
    else:
        secs = (f"COALESCE(CASE WHEN CAST(lead(ts) OVER w AS DATE) = CAST(ts AS DATE) THEN "
                f"LEAST(GREATEST(epoch(lead(ts) OVER w) - epoch(ts), 0), {cap}) ELSE 0 END, 0)")
        method, est = f"inferred next-event gap capped at {cap}s; last events = 0s", True
    t = ", ".join(sql_literal(v) for v in PROCESS_TRUE)
    f = ", ".join(sql_literal(v) for v in PROCESS_FALSE)
    # Process / non-process, as on the previous pages: the process's approved steps decide when there are any
    # (no case ID: the event is linked to an approved step by the run; case ID: its activity is linked to an
    # approved step); before that, the export's flag column, else the applications ticked by hand.
    case_linked = None
    if mode == "case" and job.get("process"):
        from app.api.process_scope import case_process_activities
        acts = [r[0] for r in con.execute("SELECT DISTINCT activity FROM raw WHERE activity IS NOT NULL").fetchall()]
        case_linked, case_basis = case_process_activities(job, acts)
    if mode != "case" and con.execute("SELECT COUNT(step_link) FROM raw").fetchone()[0]:
        from app.nocase.engine.measures import UNASSIGNED
        typ = (f"CASE WHEN NULLIF(trim(step_link), '') IS NOT NULL AND step_link <> {sql_literal(UNASSIGNED)} "
               f"THEN 'Process' ELSE 'Non-process' END")
        basis = "events linked to an approved step of the process"
    elif case_linked is not None:
        lst = ", ".join(sql_literal(a) for a in sorted(case_linked)) or "NULL"
        typ, basis = f"CASE WHEN activity IN ({lst}) THEN 'Process' ELSE 'Non-process' END", case_basis
    elif flag_col and flag_found:
        typ = (f"CASE WHEN lower(trim(flag)) IN ({t}) THEN 'Process' WHEN lower(trim(flag)) IN ({f}) "
               f"THEN 'Non-process' ELSE 'Unclassified' END")
        basis = f"the export's flag column \"{flag_col}\""
    elif opts.process_apps:
        lst = ", ".join(sql_literal(a) for a in opts.process_apps)
        typ, basis = f"CASE WHEN app IN ({lst}) THEN 'Process' ELSE 'Non-process' END", "applications ticked by hand"
    else:
        typ, basis = "'Unclassified'", None
    con.execute(f"""CREATE OR REPLACE TEMP VIEW ev AS SELECT ts, ord, CAST(ts AS DATE) AS day, hour(ts) AS hour,
                    COALESCE(NULLIF(trim(person), ''), 'Unknown participant') AS person,
                    COALESCE(NULLIF(trim(app), ''), 'Unknown application') AS app,
                    COALESCE(NULLIF(trim(activity), ''), 'Unknown activity') AS activity,
                    (NULLIF(trim(activity), '') IS NOT NULL AND year(ts) >= {int(settings()['quality']['earliest_valid_year'])}
                     AND ts <= now()::TIMESTAMP) AS analysable,
                    NULLIF(trim(case_id), '') AS case_id, NULLIF(trim(l1), '') AS l1, NULLIF(trim(l2), '') AS l2,
                    NULLIF(trim(l3), '') AS l3, NULLIF(trim(device), '') AS device, NULLIF(trim(title), '') AS title,
                    {secs} / 3600.0 AS hours, {typ} AS app_type, COALESCE(cp, 0) AS cp,
                    COALESCE(NULLIF(trim(click), ''), NULLIF(trim(activity), ''), 'Unknown activity') AS click
                    FROM raw WINDOW w AS (PARTITION BY person ORDER BY ts, ord)""")
    return {"mode": mode, "method": method, "estimated": est, "basis": basis,
            "flag_missing": bool(flag_col) and not flag_found}


def _q(con, sql: str, limit: int | None = None) -> list[dict]:
    cur = con.execute(sql + (f" LIMIT {int(limit)}" if limit else ""))
    names = [d[0] for d in cur.description]
    out = []
    for row in cur.fetchall():
        rec = {}
        for n, v in zip(names, row):
            if hasattr(v, "isoformat"):
                v = v.isoformat()[:10] if n in ("date", "first_seen", "last_seen", "day") else v.isoformat()
            elif isinstance(v, float):
                v = round(v, 4)
            rec[n] = v
        out.append(rec)
    return out


CACHE_FILE = "studio_analysis.json"


# files of a dataset folder the analysis object does not read: requests prepared / approved / sent, the AI's
# answers, the Process Map's own work files, and bookkeeping re-written on every open. Changing them must not
# throw away the saved analysis (a large file takes a minute to rebuild).
NOT_INPUTS = {"mode_decision.json", "studio_meta.json", "nc_catalogue_view.json", "nc_catalogue.pkl", "nc_catalogue_ai.json",
              "ai_packages.json", "ai_approvals.json", "ai_audit.jsonl", "readout.json", "ai_process_map.json",
              "stage_explanations.json"}


def _cache_key(job: dict, folder: Path) -> str:
    """Everything the analysis object depends on: the job folder's files (data, settings, AI results, approvals),
    the process library entry and the AI provider status. Any change makes a new key."""
    import hashlib
    parts = []
    for p in sorted(folder.iterdir()):
        # mode_decision.json is re-written each time the dataset is opened (its timing changes, not the decision);
        # the view caches of other pages are not inputs either
        # the Process Map's own work files (patterns, AI design, its view) are not inputs of this analysis: the
        # approved steps reach it through the process library (part of this key) after Apply
        if p.name in NOT_INPUTS | {CACHE_FILE, STUDIO_EVENTS} or p.name.startswith("."):
            continue
        st = p.stat()
        if p.is_file() and st.st_size <= 1_000_000:
            # small files by content: re-saving the same content (job.json on every open) is not a change
            parts.append(f"{p.name}:{hashlib.sha256(p.read_bytes()).hexdigest()}")
        else:
            parts.append(f"{p.name}:{st.st_mtime_ns}:{st.st_size}")
    if job.get("process"):
        from app.nocase import library as packs
        lib = packs.library_dir() / job["process"]
        if lib.exists():
            # the approved stages and steps matter here, not the documents (the business context text is one)
            parts += [f"lib/{q.relative_to(lib)}:{q.stat().st_mtime_ns}" for q in sorted(lib.rglob("*"))
                      if q.is_file() and q.relative_to(lib).parts[0] != "docs"]
    parts.append(json.dumps(_server()._ai_status(), sort_keys=True, default=str))
    # the code that builds the analysis object: an updated app builds it again instead of showing an old one
    here = Path(__file__).parent
    parts += [f"code/{n}:{(here / n).stat().st_mtime_ns}" for n in ("studio.py", "studio_discovery.py",
                                                                    "readout_visuals.py") if (here / n).exists()]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def build(job_id: str, use_cache: bool = True) -> dict:
    """The analysis object; reused from the job folder while nothing it depends on has changed."""
    srv = _server()
    job = srv._job(job_id)
    folder = jobs.job_folder(job_id)
    if not _opts_path(job_id).exists():
        raise HTTPException(404, "Analyze the data first (Data & Settings).")
    key = _cache_key(job, folder)
    cache = folder / CACHE_FILE
    if use_cache:
        got = _cached(cache, key)
        if got is not None:
            return got
    with srv._job_lock(job_id, "studio"):           # one build of a dataset at a time; a waiting request reuses it
        if use_cache:
            got = _cached(cache, _cache_key(srv._job(job_id), folder))
            if got is not None:
                return got
        return _build_and_save(job_id, srv, folder, cache)


CACHE_VIEWS = 4      # analysis objects kept per dataset: switching the map level back and forth is instant


def _cache_entries(cache: Path) -> dict:
    try:
        saved = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    except (OSError, ValueError):
        return {}
    if "entries" in saved:
        return saved["entries"]
    return {saved["key"]: saved["analysis"]} if saved.get("key") else {}      # the earlier one-entry format


def _cached(cache: Path, key: str) -> dict | None:
    got = _cache_entries(cache).get(key)
    if got is None:
        return None
    # a view built while the map level was being switched may be stored under the new settings: never serve it
    try:
        opts = json.loads((cache.parent / "studio_options.json").read_text(encoding="utf-8"))
        ds = got.get("discovery_settings") or {}
        if any(k in opts and ds.get(k) != opts[k] for k in ("case_granularity", "navigation_view")):
            return None
    except (OSError, ValueError):
        pass
    return got


def _build_and_save(job_id: str, srv, folder: Path, cache: Path) -> dict:
    out = _build(job_id)
    try:
        entries = _cache_entries(cache)
        entries.pop(key := _cache_key(srv._job(job_id), folder), None)
        entries[key] = out                              # newest last; the oldest views are dropped
        entries = dict(list(entries.items())[-CACHE_VIEWS:])
        cache.write_text(json.dumps({"entries": entries}, ensure_ascii=False, default=str), encoding="utf-8")
    except OSError:
        pass
    return out


class ViewChange(BaseModel):
    case_granularity: str | None = None
    navigation_view: str | None = None


@router.post("/view/{job_id}")
def change_view(job_id: str, body: ViewChange):
    """The Process Map's level (Level 2 / Level 3, or the navigation view): only the map is rebuilt, from the data
    already analysed - no new conversion or analysis. A view seen before comes back at once (CACHE_VIEWS)."""
    from app.api import studio_discovery as disc
    path = _opts_path(job_id)
    if not path.exists():
        raise HTTPException(404, "Analyze the data first (Data & Settings).")
    opts = json.loads(path.read_text(encoding="utf-8"))
    if body.case_granularity:
        if body.case_granularity not in disc.CASE_VIEWS:
            raise HTTPException(422, "Unknown map level.")
        opts["case_granularity"] = body.case_granularity
    if body.navigation_view:
        if body.navigation_view not in disc.NAV_VIEWS:
            raise HTTPException(422, "Unknown map view.")
        opts["navigation_view"] = body.navigation_view
    path.write_text(json.dumps(opts, indent=1), encoding="utf-8")
    return build(job_id)


def _warm_catalogue(job_id: str) -> None:
    """After a no-case analysis: build the Process Map's work patterns and their hours in the background, so the
    page opens at once (on a large file this takes about a minute). Errors only mean the page builds it itself."""
    import threading

    def run():
        try:
            _server().catalogue_get(job_id)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=run, name=f"warm-catalogue-{job_id}", daemon=True).start()


def _build(job_id: str) -> dict:
    srv = _server()
    job = srv._job(job_id)
    folder = jobs.job_folder(job_id)
    opts = AnalysisOptions.model_validate_json(_opts_path(job_id).read_text(encoding="utf-8"))
    con = duckdb.connect()
    how = _events_view(con, job, folder, opts)
    n = con.execute("SELECT COUNT(*) FROM ev").fetchone()[0]
    if not n:
        raise HTTPException(422, "No rows with valid timestamps were found.")
    # the date range ignores impossible dates (before quality.earliest_valid_year or in the future), as data quality does
    vd = f"year(day) >= {int(settings()['quality']['earliest_valid_year'])} AND day <= current_date"
    o = _q(con, f"""SELECT COUNT(*) AS events, CAST(MIN(day) FILTER (WHERE {vd}) AS VARCHAR) AS first_date,
                   CAST(MAX(day) FILTER (WHERE {vd}) AS VARCHAR) AS last_date,
                   COUNT(DISTINCT person) FILTER (WHERE person <> 'Unknown participant') AS participants,
                   COUNT(DISTINCT device) AS devices, COUNT(DISTINCT case_id) AS cases,
                   -- of the process rows when the work is classified (work outside the process has no case)
                   CASE WHEN bool_or(app_type = 'Process') THEN round(100.0 * COUNT(case_id) FILTER (WHERE app_type = 'Process')
                        / COUNT(*) FILTER (WHERE app_type = 'Process'), 1)
                        ELSE round(100.0 * COUNT(case_id) / COUNT(*), 1) END AS case_event_coverage_pct,
                   CASE WHEN bool_or(app_type = 'Process') THEN 'process rows' ELSE 'all rows' END AS case_coverage_basis,
                   round(SUM(hours), 2) AS tracked_hours,
                   round(COALESCE(SUM(hours) FILTER (WHERE app_type = 'Process'), 0), 2) AS process_hours,
                   COUNT(DISTINCT app) FILTER (WHERE app_type = 'Process') AS process_applications,
                   bool_or(app_type IN ('Process', 'Non-process')) AS process_classification_available,
                   date_diff('day', MIN(day) FILTER (WHERE {vd}), MAX(day) FILTER (WHERE {vd})) + 1 AS days FROM ev""")[0]
    min_days = int(opts.min_active_days)
    known = "person <> 'Unknown participant'"
    daily = _q(con, f"SELECT CAST(day AS VARCHAR) AS date, COUNT(DISTINCT person) AS participants, COUNT(*) AS events, "
                    f"SUM(hours) AS hours FROM ev WHERE {known} GROUP BY day ORDER BY day", 800)
    coverage = _q(con, f"""SELECT person AS participant, COUNT(DISTINCT day) AS active_days, COUNT(*) AS events,
                    SUM(hours) AS hours, CAST(MIN(day) AS VARCHAR) AS first_seen, CAST(MAX(day) AS VARCHAR) AS last_seen,
                    CASE WHEN COUNT(DISTINCT day) >= {min_days} THEN 'Regular' ELSE 'Occasional' END AS attendance_type
                    FROM ev WHERE {known} GROUP BY person ORDER BY active_days DESC, events DESC""", 500)
    attendance = _q(con, f"SELECT person AS participant, CAST(day AS VARCHAR) AS date, COUNT(*) AS events, "
                         f"SUM(hours) AS hours FROM ev WHERE {known} GROUP BY 1, 2", 50000)
    dev_daily = _q(con, "SELECT CAST(day AS VARCHAR) AS date, device, COUNT(DISTINCT person) AS participants, COUNT(*) AS events, "
                        "SUM(hours) AS hours FROM ev WHERE device IS NOT NULL GROUP BY 1, 2 ORDER BY 1", 1500)
    dev_sum = _q(con, "SELECT device, COUNT(DISTINCT person) AS participants, COUNT(*) AS events, SUM(hours) AS hours "
                      "FROM ev WHERE device IS NOT NULL GROUP BY 1 ORDER BY events DESC", 100)
    app_daily = _q(con, "SELECT CAST(day AS VARCHAR) AS date, app_type, SUM(hours) AS hours, COUNT(*) AS events, "
                        "COUNT(DISTINCT person) AS participants FROM ev GROUP BY 1, 2 ORDER BY 1", 1300)
    by_app = _q(con, "SELECT app_type, app AS application, SUM(hours) AS hours, COUNT(*) AS events, "
                     "COUNT(DISTINCT person) AS participants FROM ev GROUP BY 1, 2 ORDER BY hours DESC", 5000)
    hourly = _q(con, "SELECT hour, app_type, COUNT(*) AS events, SUM(hours) AS hours FROM ev GROUP BY 1, 2 ORDER BY 1", 100)
    by_part = _q(con, "SELECT person AS participant, app AS application, SUM(hours) AS hours, COUNT(*) AS events "
                      "FROM ev GROUP BY 1, 2 ORDER BY hours DESC", 250)
    types = _q(con, "SELECT app_type, SUM(hours) AS hours, COUNT(*) AS events FROM ev GROUP BY 1 ORDER BY 1")
    con.execute("""CREATE OR REPLACE TEMP VIEW sw AS SELECT day, person, app,
                   lag(app) OVER (PARTITION BY person ORDER BY ts, ord) AS prev_app,
                   lag(day) OVER (PARTITION BY person ORDER BY ts, ord) AS prev_day FROM ev""")
    sw_daily = _q(con, "SELECT CAST(day AS VARCHAR) AS date, COUNT(*) AS switches FROM sw WHERE prev_app IS NOT NULL "
                       "AND prev_app <> app AND prev_day = day GROUP BY 1 ORDER BY 1", 800)
    sw_flows = _q(con, "SELECT prev_app AS from_application, app AS application, COUNT(*) AS switches FROM sw "
                       "WHERE prev_app IS NOT NULL AND prev_app <> app AND prev_day = day GROUP BY 1, 2 "
                       "ORDER BY switches DESC", 60)
    # copy / paste: the export's own count column when it has one (copies in each event), else click names that
    # say copy / paste
    has_cp = bool(con.execute("SELECT COUNT(*) FILTER (WHERE cp > 0) FROM ev").fetchone()[0])
    cp_where = "cp > 0" if has_cp else "regexp_matches(lower(click), 'copy|paste|clipboard|ctrl\\s*\\+\\s*[cv]')"
    cp_n = "CAST(SUM(cp) AS BIGINT)" if has_cp else "COUNT(*)"
    copy = _q(con, f"SELECT app AS application, click AS activity, {cp_n} AS events, COUNT(*) AS event_rows, "
                   f"SUM(hours) AS hours FROM ev WHERE {cp_where} GROUP BY 1, 2 ORDER BY events DESC", 35)
    titles = _q(con, """SELECT application, category, events, hours FROM (
                    SELECT app AS application, title AS category, COUNT(*) AS events, SUM(hours) AS hours,
                           row_number() OVER (PARTITION BY app ORDER BY SUM(hours) DESC, COUNT(*) DESC, title) AS rk
                    FROM ev WHERE title IS NOT NULL GROUP BY 1, 2) WHERE rk <= 10
                    ORDER BY hours DESC, events DESC""", 400)
    # totals over ALL rows (the lists above are only the top rows shown on screen)
    sw_total = int(con.execute("SELECT COUNT(*) FROM sw WHERE prev_app IS NOT NULL AND prev_app <> app "
                               "AND prev_day = day").fetchone()[0])
    copy_total = int(con.execute(f"SELECT COALESCE({cp_n}, 0) FROM ev WHERE {cp_where}").fetchone()[0] or 0)
    top_act = _q(con, "SELECT activity, COUNT(*) AS events, SUM(hours) AS hours FROM ev GROUP BY 1 ORDER BY events DESC", 25)
    lv = _q(con, """SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE l1 IS NOT NULL AND l2 IS NOT NULL AND l3 IS NOT NULL) AS full_,
                    COUNT(l1) AS c1, COUNT(l2) AS c2, COUNT(l3) AS c3, COUNT(case_id) AS case_ev,
                    COUNT(*) FILTER (WHERE case_id IS NOT NULL AND l1 IS NOT NULL AND l2 IS NOT NULL AND l3 IS NOT NULL) AS case_full
                    FROM ev""")[0]
    tot = lv["total"] or 1
    rule = 100 * float(settings()["intake"]["min_case_coverage"])
    route = {"threshold_pct": rule, "total_events": lv["total"], "complete_hierarchy_events": lv["full_"],
             "complete_hierarchy_pct": round(100 * lv["full_"] / tot, 2),
             "level_coverage_pct": {"level1": round(100 * lv["c1"] / tot, 2), "level2": round(100 * lv["c2"] / tot, 2),
                                    "level3": round(100 * lv["c3"] / tot, 2)},
             "case_linked_events": lv["case_ev"],
             "case_linked_complete_hierarchy_pct": round(100 * lv["case_full"] / (lv["case_ev"] or 1), 2),
             # THIS app's rule decides the route: case IDs on at least intake.min_case_coverage of the rows
             "route": "observed_hierarchy" if how["mode"] == "case" else "ai_discovery",
             "basis": "case ID coverage (this app's 50% rule)"}
    src_rows = job.get("rows") or n
    quality = {"source_rows": src_rows, "valid_timestamp_rows": n, "invalid_timestamp_rows_dropped": max(0, src_rows - n),
               "unclassified_app_events": con.execute("SELECT COUNT(*) FROM ev WHERE app_type = 'Unclassified'").fetchone()[0],
               "negative_durations_replaced_with_zero": 0, "duration_method": how["method"],
               "duration_hours_are_estimated": how["estimated"], "process_basis": how["basis"],
               "process_flag_not_found": how["flag_missing"]}
    regular, known_n = con.execute(f"SELECT COUNT(*) FILTER (WHERE d >= {min_days}), COUNT(*) FROM "
                                   f"(SELECT COUNT(DISTINCT day) AS d FROM ev WHERE {known} GROUP BY person)").fetchone()
    hc = _q(con, """SELECT COUNT(*) AS n, COUNT(l1) AS c1, COUNT(l2) AS c2, COUNT(l3) AS c3, COUNT(DISTINCT l1) AS d1,
                    COUNT(DISTINCT l2) AS d2, COUNT(DISTINCT l3) AS d3 FROM ev WHERE case_id IS NOT NULL""")[0]
    hierarchy = {lvl: {"mapped": bool(opts.mapping.get(lvl)), "populated_events": hc[f"c{i}"],
                       "coverage_pct": round(100 * hc[f"c{i}"] / hc["n"], 1) if hc["n"] else 0,
                       "distinct_values": hc[f"d{i}"]}
                 for i, lvl in ((1, "level1"), (2, "level2"), (3, "level3"))}
    frame = con.execute("SELECT ts, ord, day, person, app, activity, title, case_id, l1, l2, l3, hours, app_type, analysable "
                        "FROM ev ORDER BY ts, ord").df()
    con.close()
    gran = opts.case_granularity if opts.case_granularity in disc.CASE_VIEWS else "level2"
    nav_view = opts.navigation_view if opts.navigation_view in disc.NAV_VIEWS else "application"
    saved = _intended_view(_intended(folder), gran)
    case = disc.case_discovery(frame, gran, saved.get("order"), saved) if how["mode"] == "case" else {
        "nodes": [], "edges": [], "boundaries": [], "variants": [], "cases": [], "summary": disc._case_summary(None)}
    nav = disc.navigation_discovery(frame, int(opts.session_gap_minutes), nav_view)
    if how["mode"] == "case":           # cases = the cases the case engine analyses (as on the previous pages)
        o["cases_with_id"] = o["cases"]
        o["cases"] = case["summary"]["count"]
    _save_events(folder, frame, how["mode"], gran)
    from app.api import readout_visuals as rv
    try:                     # the readout's pictures: Level 3 steps by time, the approved business process map
        visuals = (rv.case_visuals(frame, _intended_view(_intended(folder), "level3")) if how["mode"] == "case"
                   else rv.nocase_visuals(folder))
    except Exception as exc:  # noqa: BLE001 - a picture never stops the analysis
        visuals = {"steps": [], "stages": [], "edges": [], "basis": f"not available ({type(exc).__name__})"}
    del frame
    from app.api import studio_ai
    job = srv._job(job_id)
    ai = studio_ai.ai_block(folder, job, srv.context_done(job))
    out = {
        "dataset_id": job_id, "mode": how["mode"],
        "discovery_settings": {"case_granularity": opts.case_granularity, "navigation_view": opts.navigation_view},
        "overview": o, "process_discovery_route": route, "quality": quality, "readout_visuals": visuals,
        "participation": {"daily": daily, "coverage": coverage, "attendance": attendance, "device_daily": dev_daily,
                          "device_summary": dev_sum, "regular_count": regular,
                          "occasional_count": known_n - regular},
        "applications": {"daily": app_daily, "by_app": by_app, "hourly": hourly, "by_participant": by_part,
                         "type_summary": types},
        "interaction": {"switch_daily": sw_daily, "switch_flows": sw_flows,
                        "switch_count": sw_total, "copy_paste": copy,
                        "copy_paste_count": copy_total, "top_activities": top_act,
                        "copy_paste_basis": ("the export's copy / paste count" if has_cp else
                                             "click names that say copy / paste")},
        # A5 replaced: no fixed (procurement) categories; the screens of each application by tracked time
        "titles": {"categories": titles, "redaction_preview": [], "basis": "screen title per application"},
        "case": {"hierarchy": hierarchy, **case},
        "navigation": nav,
        "job": {"process": job.get("process"),
                "process_name": _display(job.get("process")) or job.get("process_name"),
                "source_case_cover_pct": job.get("studio_case_cover"), "source_case_column": job.get("studio_case_column"),
                "business_context": job.get("business_context"), "status": job.get("status"),
                "context_done": srv.context_done(job), "mode": how["mode"],
                "readout_scope": job.get("readout_scope") or "all",
                "approved_steps": len(srv.approved_steps(job.get("process"))) if job.get("process") else 0},
        "ai": ai, "ai_status": srv._ai_status(),
    }
    snap = studio_ai.snapshot(out, ai.get("payload"))
    out["stakeholder"] = {"snapshot": snap, "candidates": studio_ai.candidates(snap)}
    return _clean(out)


STUDIO_EVENTS = "studio_events.parquet"
INTENDED_FILE = "studio_intended.json"


def _intended(folder: Path) -> dict:
    p = folder / INTENDED_FILE
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        return {}


PARENT_LEVEL = {"level2": "level1", "level3": "level2", "level3 + activity": "level3"}
CHILD_LEVEL = {v: k for k, v in PARENT_LEVEL.items() if k != "level3 + activity"}


def _unique(xs) -> list[str]:
    out = []
    for x in xs:
        if x and x not in out:
            out.append(x)
    return out


def _intended_view(data: dict, gran: str) -> dict:
    """The approved order for one map level, kept consistent across the levels: one approval counts for all.
    Level 3 steps follow the approved Level 2 stage order (only their order inside a stage is Level 3's own); a level
    without its own approval takes the stage order of the level below it."""
    saved = dict(data.get(gran) or {})
    parent = data.get(PARENT_LEVEL.get(gran, ""))
    if parent and parent.get("order"):
        saved["parent_order"] = parent["order"]
        if not saved.get("by"):
            saved.update(by=parent.get("by"), at=parent.get("at"), derived_from=PARENT_LEVEL[gran])
    child = data.get(CHILD_LEVEL.get(gran, ""))
    if not saved.get("order") and child and child.get("order"):
        saved["order"] = _unique(disc.parent_of(x, CHILD_LEVEL[gran]) for x in child["order"])
        saved.update(by=saved.get("by") or child.get("by"), at=saved.get("at") or child.get("at"),
                     derived_from=saved.get("derived_from") or CHILD_LEVEL[gran])
    return saved


class Intended(BaseModel):
    granularity: str
    order: list[str]
    by: str


@router.post("/intended/{job_id}")
def save_intended(job_id: str, body: Intended):
    """The intended (to-be) order of the stages at one map level, approved by a named reviewer."""
    if not body.by.strip():
        raise HTTPException(400, "Enter your name to approve the intended order.")
    if body.granularity not in disc.CASE_VIEWS:
        raise HTTPException(400, "Unknown map level.")
    order = [str(x) for x in body.order if str(x).strip()]
    if len(order) < 2 or len(set(order)) != len(order):
        raise HTTPException(400, "The intended order needs at least two different stages.")
    folder = jobs.job_folder(_server()._job(job_id)["job_id"])
    data = _intended(folder)
    from datetime import datetime, timezone
    stamp = {"by": body.by.strip(), "at": datetime.now(timezone.utc).isoformat()}
    data[body.granularity] = {"order": order, **stamp}
    # one approval for every level: the level above takes this stage order, the level below is regrouped by it
    up = PARENT_LEVEL.get(body.granularity)
    if up and body.granularity != "level3 + activity":
        data[up] = {"order": _unique(disc.parent_of(x, body.granularity) for x in order), **stamp}
    down = CHILD_LEVEL.get(body.granularity)
    if down and (data.get(down) or {}).get("order"):
        rank = {p: i for i, p in enumerate(order)}
        kids = data[down]["order"]
        pos = {k: i for i, k in enumerate(kids)}
        data[down] = {**data[down], "order": sorted(kids, key=lambda k: (rank.get(disc.parent_of(k, down), len(rank)), pos[k]))}
    (folder / INTENDED_FILE).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return build(job_id)


def _save_events(folder: Path, frame, mode: str, gran: str) -> None:
    """The Studio's own event view (its hours, its Process / Non-process split and, with case IDs, the map's stage
    per event), kept in the job folder so the AI summaries (app/api/ai_summary.py) say the same numbers as the
    screens. Only Studio jobs have this file; the classic pages are not affected."""
    out = frame[["ts", "ord", "person", "app", "activity", "title", "case_id", "hours", "app_type", "analysable"]].copy()
    if mode == "case":
        has = out["case_id"].notna() & out["analysable"].fillna(False).astype(bool)
        out["stage"] = None
        if has.any():
            out.loc[has, "stage"] = disc.case_stage(frame.loc[has], gran).values
    out["gran"] = gran
    out.to_parquet(folder / STUDIO_EVENTS, index=False)


def _display(process: str | None) -> str | None:
    if not process:
        return None
    from app.nocase import library as packs
    try:
        return packs.display_name(process)
    except Exception:  # noqa: BLE001
        return None


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if isinstance(o, float) and o != o:
        return None
    return o
