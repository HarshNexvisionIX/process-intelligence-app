"""The report lists observed edges (from case IDs: cases, no episodes / people) next to inferred ones."""
import re
from pathlib import Path

from jinja2 import Environment

from app.core import fmt


def test_edge_table_renders_observed_and_inferred_edges():
    tpl = Path("app/nocase/report/nc_report.html.j2").read_text(encoding="utf-8")
    row = re.search(r"\{% for e in drawn %\}.*?\{% endfor %\}", tpl, re.S).group(0)
    env = Environment(); env.filters["cnt"] = lambda n: fmt.count(n)
    html = env.from_string(row).render(drawn=[
        {"src": "A", "dst": "B", "status": "observed", "count": 127, "cases": 40},
        {"src": "B", "dst": "C", "status": "inferred", "count": 12, "episodes": 9, "actors": 3}])
    assert "127" in html and "40" in html and "9" in html and "3" in html
