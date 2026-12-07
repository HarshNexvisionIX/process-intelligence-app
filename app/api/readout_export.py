"""The seven-section AI readout as a stakeholder PDF and as a self-contained HTML page.

Both show everything the page shows, without filters: process AND non-process applications by their real names,
the Level 3 steps by time, the business process map (stages, steps in order, hand-offs) and every AI section with
the evidence it cites. Numbers come from the local analysis (studio.build) and the evidence catalog, never the AI.
One section per page in the PDF, so each section stays together and aligned.
"""
from __future__ import annotations

import html
import io
from datetime import datetime, timezone

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

BLUE = colors.HexColor("#155eef")
INK = colors.HexColor("#182f50")
MUTED = colors.HexColor("#5b6f8c")
LINE = colors.HexColor("#dce7f7")
SOFT = colors.HexColor("#f3f7fe")
TRACK = colors.HexColor("#eaf1fc")
GREY = colors.HexColor("#8aa0bf")
PAGE = landscape(A4)
WIDTH = PAGE[0] - 28 * mm


def _num(x, d=1) -> str:
    try:
        return f"{float(x):,.{d}f}"
    except (TypeError, ValueError):
        return "–"


# --------------------------------------------------------------------------- the data both renderers use
def content(saved: dict, ev: dict, analysis: dict, job: dict, process_name: str) -> dict:
    r = saved.get("report") or {}
    lookup = {e["id"]: e for e in ev.get("evidence_catalog", [])}
    o = analysis.get("overview") or {}
    apps = analysis.get("applications", {}).get("by_app") or []
    classified = bool(o.get("process_classification_available"))

    def by_type(want):
        acc: dict[str, float] = {}
        for a in apps:
            if not classified or (a.get("app_type") == "Process") == want:
                acc[a["application"]] = acc.get(a["application"], 0.0) + float(a.get("hours") or 0)
        return sorted(acc.items(), key=lambda kv: -kv[1])[:10]
    vis = analysis.get("readout_visuals") or {}
    return {"r": r, "lookup": lookup, "o": o, "classified": classified,
            "process_apps": by_type(True), "other_apps": by_type(False) if classified else [],
            "steps": sorted(vis.get("steps") or [], key=lambda s: -float(s.get("hours") or 0))[:14],
            "visuals": vis, "process_name": process_name, "job": job, "saved": saved}


# --------------------------------------------------------------------------- PDF
def _styles():
    s = getSampleStyleSheet()
    return {"title": ParagraphStyle("t", parent=s["Title"], textColor=INK, fontSize=20, leading=24, alignment=0,
                                    spaceAfter=4),
            "kicker": ParagraphStyle("k", parent=s["Normal"], textColor=BLUE, fontSize=8, leading=10,
                                     fontName="Helvetica-Bold"),
            "h2": ParagraphStyle("h2", parent=s["Heading2"], textColor=INK, fontSize=14, spaceBefore=0, spaceAfter=2),
            "h3": ParagraphStyle("h3", parent=s["Heading3"], textColor=INK, fontSize=10.5, spaceBefore=6,
                                 spaceAfter=3),
            "sub": ParagraphStyle("sub", parent=s["Normal"], textColor=MUTED, fontSize=8.5, leading=11, spaceAfter=6),
            "body": ParagraphStyle("b", parent=s["Normal"], textColor=INK, fontSize=9, leading=12),
            "small": ParagraphStyle("s", parent=s["Normal"], textColor=MUTED, fontSize=7.5, leading=9.5),
            "cell": ParagraphStyle("c", parent=s["Normal"], textColor=INK, fontSize=8, leading=10)}


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _bars(rows: list[tuple[str, float]], width: float, title: str, color=BLUE) -> Drawing:
    """Horizontal bars with the label above each bar (long names stay readable)."""
    row_h, top = 22, 16
    h = top + row_h * max(1, len(rows)) + 4
    d = Drawing(width, h)
    d.add(String(0, h - 11, title, fontName="Helvetica-Bold", fontSize=9, fillColor=INK))
    mx = max([v for _, v in rows] + [1e-9])
    for i, (label, v) in enumerate(rows):
        y = h - top - (i + 1) * row_h + 6
        lab = label if len(label) <= 70 else label[:67] + "..."
        d.add(String(0, y + 9, lab, fontName="Helvetica", fontSize=7.5, fillColor=INK))
        d.add(String(width, y + 9, f"{v:,.1f} h", fontName="Helvetica-Bold", fontSize=7.5, fillColor=INK,
                     textAnchor="end"))
        d.add(Rect(0, y, width, 5, fillColor=TRACK, strokeColor=None))
        d.add(Rect(0, y, max(1.5, width * v / mx), 5, fillColor=color, strokeColor=None))
    if not rows:
        d.add(String(0, h - top - 12, "Nothing in this group.", fontName="Helvetica", fontSize=8, fillColor=MUTED))
    return d


def _header(st, idx: int, title: str, sub: str) -> list:
    return [Paragraph(f"{idx:02d} / 07", st["kicker"]), Paragraph(_e(title), st["h2"]), Paragraph(_e(sub), st["sub"])]


def _claim(st, c, item, key_title="headline", key_text="interpretation") -> list:
    e = c["lookup"].get(item.get("evidence_id")) or {}
    return [Paragraph(f"<b>{_e(item.get(key_title))}</b> {_e(item.get(key_text))}", st["body"]),
            Paragraph(f"<b>{_e(item.get('evidence_id'))}</b> {_e(e.get('topic'))}: {_e(e.get('observed_fact'))}",
                      st["small"]), Spacer(1, 6)]


def _grid(cells: list, cols: int, width: float) -> Table:
    rows = [cells[i:i + cols] + [""] * (cols - len(cells[i:i + cols])) for i in range(0, len(cells), cols)]
    t = Table(rows, colWidths=[width / cols] * cols)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 10)]))
    return t


def _table(rows, widths, st) -> Table:
    data = [[Paragraph(f"<b>{_e(x)}</b>", st["cell"]) for x in rows[0]]] + \
           [[x if not isinstance(x, str) else Paragraph(_e(x), st["cell"]) for x in r] for r in rows[1:]]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, LINE), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _process_map(st, vis: dict) -> list:
    stages = vis.get("stages") or []
    if not stages:
        return [Paragraph(_e(vis.get("basis") or "Build the process map on the Process Map page first."), st["body"])]
    out, n, per = [], 0, 5
    for start in range(0, len(stages), per):
        chunk = stages[start:start + per]
        head, body = [], []
        for s in chunk:
            head.append(Paragraph(f"<b>{_e(s['name'])}</b><br/><font color='#5b6f8c'>{_num(s['hours'])} h</font>",
                                  st["cell"]))
            lines = []
            for x in s["steps"]:
                n += 1
                extra = f" · {int(x['cases']):,} cases" if x.get("cases") else ""
                lines.append(f"<b>{n}.</b> {_e(x['step'])}<br/><font size='7' color='#5b6f8c'>{_num(x['hours'])} h"
                             f"{extra}</font>")
            body.append(Paragraph("<br/>".join(lines), st["cell"]))
        t = Table([head, body], colWidths=[WIDTH / (len(chunk) if len(stages) <= per else per)] * len(chunk),
                  hAlign="LEFT")
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BACKGROUND", (0, 0), (-1, 0), SOFT),
                               ("LINEBELOW", (0, 0), (-1, 0), 1.5, BLUE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        out += [t, Spacer(1, 6)]
    if vis.get("edges"):
        out.append(Paragraph("Most frequent hand-offs between steps", st["h3"]))
        out.append(_table([["From", "To", "Times"]] + [[e["from"], e["to"], f"{int(e['count']):,}"]
                                                         for e in vis["edges"][:10]],
                          [WIDTH * .44, WIDTH * .44, WIDTH * .12], st))
    out.append(Paragraph(f"Steps in the {_e(vis.get('order_source') or 'approved order')}, as on the Process Map "
                         f"page; {_e(vis.get('basis'))}.", st["small"]))
    return out


def pdf_elements(c: dict) -> list:
    st, r, o, saved = _styles(), c["r"], c["o"], c["saved"]
    half = (WIDTH - 12 * mm) / 2
    when = str(saved.get("generated_at") or "")[:16].replace("T", " ")
    el = [Paragraph("AI READOUT · HYPOTHESES FROM CHECKED FACTS · VALIDATE WITH THE SME", st["kicker"]),
          Paragraph(_e(r.get("headline") or c["process_name"]), st["title"]),
          Paragraph(f"{_e(c['process_name'])} · {_e(c['job'].get('source_name'))} · written by "
                    f"{_e(saved.get('provider'))} / {_e(saved.get('model'))} on {when} UTC", st["small"]),
          Spacer(1, 8)]
    el += _header(st, 1, "Business transformation", "Executive objective and the scope of the data")
    el += [Paragraph(_e(r.get("transformation_objective")), st["body"]), Spacer(1, 4),
           Paragraph(_e(r.get("executive_message")), st["body"]), Spacer(1, 8)]
    kp = [("Participants", _num(o.get("participants"), 0)), ("Observed days", _num(o.get("days"), 0)),
          ("Process hours", _num(o.get("process_hours")) if c["classified"] else "N/A"),
          ("Tracked hours", _num(o.get("tracked_hours"))), ("Case IDs", _num(o.get("cases"), 0)),
          ("Process apps", _num(o.get("process_applications"), 0) if c["classified"] else "N/A")]
    t = Table([[Paragraph(f"<font size='15'><b>{v}</b></font>", st["body"]) for _, v in kp],
               [Paragraph(k, st["small"]) for k, _ in kp]], colWidths=[WIDTH / len(kp)] * len(kp))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), .6, LINE), ("BACKGROUND", (0, 0), (-1, -1), SOFT),
                           ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    el += [t, Spacer(1, 4), Paragraph(f"{_e(o.get('first_date'))} to {_e(o.get('last_date'))}", st["small"]),
           PageBreak()]
    # 02 where work is concentrated: every chart, no filter
    el += _header(st, 2, "Where work is concentrated",
                  "Real application names (process and non-process apart) and the Level 3 steps, measured locally")
    charts = [_bars(c["process_apps"], half, "Process applications" if c["classified"] else "Applications")]
    if c["classified"]:
        charts.append(_bars(c["other_apps"], half, "Non-process applications", GREY))
    el.append(_grid(charts, 2, WIDTH))
    steps = [(s["step"] + (f" · {int(s['cases']):,} cases" if s.get("cases") else ""), float(s["hours"]))
             for s in c["steps"]]
    el += [Spacer(1, 6), _bars(steps, WIDTH, "Where the process time goes · Level 3 steps"), Spacer(1, 6)]
    claims = [_claim(st, c, f) for f in r.get("findings", [])]
    if claims:
        el.append(_grid(claims, 2, WIDTH))
    el.append(PageBreak())
    # 03 as-is process map
    el += _header(st, 3, "The As-Is process",
                  "The business process map of the Process Map page: stages, steps in order and the main hand-offs")
    el += _process_map(st, c["visuals"])
    el.append(PageBreak())
    # 04 effort and hand-offs
    el += _header(st, 4, "Effort and handoffs", "Risk and friction hypotheses requiring confirmation")
    risks = [_claim(st, c, x) for x in r.get("risks", [])]
    if risks:
        el.append(_grid(risks, 2, WIDTH))
    el.append(PageBreak())
    # 05 interventions
    el += _header(st, 5, "Targeted interventions", "Problem hypothesis, proposed fix, testable KPI and decision gate")
    rows = [["Priority", "Intervention", "Evidence", "Proposed change", "KPI to test", "Validation gate"]]
    for x in r.get("interventions", []):
        e = c["lookup"].get(x.get("evidence_id")) or {}
        rows.append([x.get("priority", ""), x.get("title", ""),
                     Paragraph(f"<b>{_e(x.get('evidence_id'))}</b> {_e(e.get('observed_fact'))}", st["small"]),
                     x.get("proposed_change", ""), x.get("kpi_to_test", ""), x.get("validation_gate", "")])
    el += [_table(rows, [WIDTH * w for w in (.07, .17, .2, .22, .17, .17)], st), PageBreak()]
    # 06 to-be with agents
    el += _header(st, 6, "To-Be: agent-driven workflow", "Conditional model with human oversight of business decisions")
    el += [Paragraph(f"<b>Orchestrator</b> {_e(r.get('orchestrator_role'))}", st["body"]), Spacer(1, 6)]
    rows = [["Agent", "Role", "Actions", "Human control"]]
    for a in r.get("agents", []):
        rows.append([a.get("title", ""), a.get("role", ""),
                     Paragraph("<br/>".join(f"{i}. {_e(x)}" for i, x in enumerate(a.get("actions") or [], 1)),
                               st["cell"]), a.get("human_control", "")])
    el += [_table(rows, [WIDTH * w for w in (.18, .27, .33, .22)], st), PageBreak()]
    # 07 outcomes
    el += _header(st, 7, "Outcomes and scale path", "Prove the result in a pilot before making benefit claims")
    rows = [["Outcome", "Direction", "Primary KPI", "How proven", "Scale gate"]]
    for x in r.get("outcomes", []):
        rows.append([x.get("title", ""), x.get("target_direction", ""), x.get("kpi", ""), x.get("how_to_measure", ""),
                     x.get("scale_gate", "")])
    el.append(_table(rows, [WIDTH * w for w in (.2, .12, .22, .26, .2)], st))
    if r.get("decisions"):
        el += [Paragraph("Decisions needed", st["h3"])] + [Paragraph(f"{i}. {_e(d)}", st["body"])
                                                          for i, d in enumerate(r["decisions"], 1)]
    el += [Spacer(1, 10), Paragraph("Causes and changes are hypotheses from aggregate evidence; hours are observed "
                                    "effort, not savings. Validate with the SME and a measured pilot before acting.",
                                    st["small"])]
    return el


def pdf(c: dict) -> bytes:
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=PAGE, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm,
                      bottomMargin=12 * mm, title=f"{c['process_name']} – AI readout").build(pdf_elements(c))
    return buf.getvalue()


# --------------------------------------------------------------------------- HTML
CSS = """*{box-sizing:border-box}body{margin:0;background:#f3f6fb;font-family:Inter,Segoe UI,Arial,sans-serif;color:#182f50}
.wrap{max-width:1180px;margin:0 auto;padding:24px}.sec{background:#fff;border:1px solid #dae6f6;border-radius:12px;padding:20px 22px;margin-bottom:14px;break-inside:avoid;page-break-after:always}
.sec:last-child{page-break-after:auto}.k{font-size:10px;font-weight:800;color:#155eef;letter-spacing:.5px}h1{font-size:24px;margin:6px 0}
h2{font-size:18px;margin:4px 0 2px}.sub{font-size:12px;color:#5b6f8c;margin:0 0 12px}h4{font-size:13px;margin:4px 0 8px}
p{font-size:13px;line-height:1.55;margin:6px 0}.muted{color:#5b6f8c;font-size:11px}.two{display:grid;grid-template-columns:1fr 1fr;gap:22px}
.kpis{display:grid;grid-template-columns:repeat(6,1fr);border:1px solid #dce7f7;border-radius:8px;margin-top:12px}.kpis div{padding:12px;text-align:center;border-right:1px solid #e5ebf5}
.kpis div:last-child{border-right:0}.kpis b{display:block;font-size:20px}.kpis span{font-size:10px;color:#5b6f8c}
.bar{margin:7px 0}.bar .l{display:flex;justify-content:space-between;font-size:11px;gap:10px}.bar .t{height:7px;background:#eaf1fc;border-radius:6px;overflow:hidden;margin-top:3px}
.bar .t i{display:block;height:100%;background:#155eef}.bar.grey .t i{background:#8aa0bf}
.claims{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}.claim{background:#f7faff;border:1px solid #e0eafa;border-radius:9px;padding:11px}
.claim strong{display:block;font-size:12.5px}.claim p{font-size:12px}.ev{font-size:10.5px;background:#e9f2ff;border-radius:6px;padding:7px;color:#416486}.ev b{color:#155eef;margin-right:6px}
.lanes{display:flex;gap:6px;align-items:stretch;flex-wrap:wrap}.lane{flex:1 1 170px;background:#f6f9ff;border:1px solid #dbe6f7;border-radius:10px;padding:10px}
.lh{display:flex;justify-content:space-between;font-size:11.5px;border-bottom:2px solid #155eef;padding-bottom:6px;margin-bottom:7px}.lh span{color:#5b6f8c}
.st{display:flex;gap:8px;background:#fff;border:1px solid #dce7f6;border-radius:8px;padding:7px 8px;margin-bottom:6px;font-size:11.5px}
.st i{font-style:normal;flex:0 0 20px;height:20px;border-radius:50%;background:#155eef;color:#fff;font-size:10px;font-weight:700;display:flex;align-items:center;justify-content:center}
.st small{display:block;color:#5b6f8c;font-size:10px}.arrow{align-self:center;color:#8aa6d6}
table{width:100%;border-collapse:collapse;font-size:11.5px;margin-top:6px}th,td{border:1px solid #dce7f7;padding:6px 7px;text-align:left;vertical-align:top}th{background:#f3f7fe}
@media print{body{background:#fff}.wrap{padding:0}.sec{border:0;box-shadow:none}}"""


def _hbars(rows, cls="") -> str:
    if not rows:
        return '<p class="muted">Nothing in this group.</p>'
    mx = max(v for _, v in rows) or 1
    return "".join(f'<div class="bar {cls}"><div class="l"><span>{_e(k)}</span><b>{v:,.1f} h</b></div>'
                   f'<div class="t"><i style="width:{100 * v / mx:.1f}%"></i></div></div>' for k, v in rows)


def _hclaims(c, items) -> str:
    out = []
    for x in items:
        e = c["lookup"].get(x.get("evidence_id")) or {}
        out.append(f'<div class="claim"><strong>{_e(x.get("headline"))}</strong><p>{_e(x.get("interpretation"))}</p>'
                   f'<div class="ev"><b>{_e(x.get("evidence_id"))}</b>{_e(e.get("observed_fact"))}</div></div>')
    return f'<div class="claims">{"".join(out)}</div>' if out else ""


def _hsec(i, title, sub, body) -> str:
    return (f'<section class="sec"><div class="k">{i:02d} / 07</div><h2>{_e(title)}</h2><p class="sub">{_e(sub)}</p>'
            f"{body}</section>")


def _htable(head, rows) -> str:
    return ("<table><thead><tr>" + "".join(f"<th>{_e(h)}</th>" for h in head) + "</tr></thead><tbody>" +
            "".join("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in rows) + "</tbody></table>")


def html_page(c: dict) -> str:
    r, o, saved, vis = c["r"], c["o"], c["saved"], c["visuals"]
    when = str(saved.get("generated_at") or "")[:16].replace("T", " ")
    kp = [("Participants", _num(o.get("participants"), 0)), ("Observed days", _num(o.get("days"), 0)),
          ("Process hours", _num(o.get("process_hours")) if c["classified"] else "N/A"),
          ("Tracked hours", _num(o.get("tracked_hours"))), ("Case IDs", _num(o.get("cases"), 0)),
          ("Process apps", _num(o.get("process_applications"), 0) if c["classified"] else "N/A")]
    s1 = (f'<h1>{_e(r.get("headline") or c["process_name"])}</h1><p>{_e(r.get("transformation_objective"))}</p>'
          f'<p>{_e(r.get("executive_message"))}</p><div class="kpis">' +
          "".join(f"<div><b>{v}</b><span>{k}</span></div>" for k, v in kp) +
          f'</div><p class="muted">{_e(o.get("first_date"))} to {_e(o.get("last_date"))} · written by '
          f'{_e(saved.get("provider"))} / {_e(saved.get("model"))} on {when} UTC</p>')
    apps = (f'<div class="two"><div><h4>{"Process applications" if c["classified"] else "Applications"}</h4>'
            f'{_hbars(c["process_apps"])}</div>' +
            (f'<div><h4>Non-process applications</h4>{_hbars(c["other_apps"], "grey")}</div>' if c["classified"]
             else "<div></div>") + "</div>")
    steps = [(s["step"] + (f" · {int(s['cases']):,} cases" if s.get("cases") else ""), float(s["hours"]))
             for s in c["steps"]]
    s2 = apps + f"<h4>Where the process time goes · Level 3 steps</h4>{_hbars(steps)}" + _hclaims(c, r.get("findings", []))
    lanes, n = [], 0
    for i, st in enumerate(vis.get("stages") or []):
        items = []
        for x in st["steps"]:
            n += 1
            extra = f" · {int(x['cases']):,} cases" if x.get("cases") else ""
            items.append(f'<div class="st"><i>{n}</i><div>{_e(x["step"])}<small>{_num(x["hours"])} h{extra}</small></div></div>')
        lanes.append(('<div class="arrow">›</div>' if i else "") +
                     f'<div class="lane"><div class="lh"><b>{_e(st["name"])}</b><span>{_num(st["hours"])} h</span></div>'
                     f'{"".join(items)}</div>')
    s3 = (f'<div class="lanes">{"".join(lanes)}</div>' if lanes else f'<p>{_e(vis.get("basis"))}</p>')
    if vis.get("edges"):
        s3 += "<h4>Most frequent hand-offs between steps</h4>" + _htable(
            ["From", "To", "Times"], [[_e(e["from"]), _e(e["to"]), f"{int(e['count']):,}"] for e in vis["edges"][:10]])
    s3 += (f'<p class="muted">Steps in the {_e(vis.get("order_source") or "approved order")}, as on the Process Map '
           f"page; {_e(vis.get('basis'))}.</p>")
    s4 = _hclaims(c, r.get("risks", []))
    s5 = _htable(["Priority", "Intervention", "Evidence", "Proposed change", "KPI to test", "Validation gate"],
                 [[_e(x.get("priority")), f"<b>{_e(x.get('title'))}</b>",
                   f"<b>{_e(x.get('evidence_id'))}</b> {_e((c['lookup'].get(x.get('evidence_id')) or {}).get('observed_fact'))}",
                   _e(x.get("proposed_change")), _e(x.get("kpi_to_test")), _e(x.get("validation_gate"))]
                  for x in r.get("interventions", [])])
    s6 = (f'<p><b>Orchestrator</b> {_e(r.get("orchestrator_role"))}</p>' +
          _htable(["Agent", "Role", "Actions", "Human control"],
                  [[f"<b>{_e(a.get('title'))}</b>", _e(a.get("role")),
                    "<br>".join(f"{i}. {_e(x)}" for i, x in enumerate(a.get("actions") or [], 1)),
                    _e(a.get("human_control"))] for a in r.get("agents", [])]))
    s7 = _htable(["Outcome", "Direction", "Primary KPI", "How proven", "Scale gate"],
                 [[f"<b>{_e(x.get('title'))}</b>", _e(x.get("target_direction")), _e(x.get("kpi")),
                   _e(x.get("how_to_measure")), _e(x.get("scale_gate"))] for x in r.get("outcomes", [])])
    if r.get("decisions"):
        s7 += "<h4>Decisions needed</h4>" + "".join(f"<p>{i}. {_e(d)}</p>" for i, d in enumerate(r["decisions"], 1))
    s7 += ('<p class="muted">Causes and changes are hypotheses from aggregate evidence; hours are observed effort, '
           "not savings. Validate with the SME and a measured pilot before acting.</p>")
    secs = [_hsec(1, "Business transformation", "Executive objective and the scope of the data", s1),
            _hsec(2, "Where work is concentrated", "Real application names (process and non-process apart) and the "
                  "Level 3 steps, measured locally; findings by the AI", s2),
            _hsec(3, "The As-Is process", "The business process map of the Process Map page: stages, steps in "
                  "order and the main hand-offs", s3),
            _hsec(4, "Effort and handoffs", "Risk and friction hypotheses requiring confirmation", s4),
            _hsec(5, "Targeted interventions", "Problem hypothesis, proposed fix, testable KPI and decision gate", s5),
            _hsec(6, "To-Be: agent-driven workflow", "Conditional model with human oversight of business decisions", s6),
            _hsec(7, "Outcomes and scale path", "Prove the result in a pilot before making benefit claims", s7)]
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{_e(c["process_name"])} – AI readout</title>'
            f'<style>{CSS}</style></head><body><div class="wrap"><div class="k">AI READOUT · '
            f'{_e(c["process_name"])} · exported {stamp}</div>{"".join(secs)}</div></body></html>')
