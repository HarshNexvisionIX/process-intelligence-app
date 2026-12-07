"""The file's own evidence wins over pattern guesses: designed steps take the file's own Level 3 label names, an
event with such a label keeps its label, and an event the export flags as non-process is other work."""
import pandas as pd

from app.nocase.engine import catalogue as C


def test_steps_take_the_files_own_label_names():
    cb = {"stages": [{"name": "Vetting and checks", "steps": [{"name": n} for n in (
        "Monitor Vetting Status", "Initiate Background Checks", "Execute Onboarding Tasks", "Send Welcome Mail")]}]}
    ren = C.align_to_labels(cb, ["Vetting Status Monitoring", "Background Checks Initiation", "Onboarding Task"],
                            ["Vetting and Background Checks"])
    names = [sp["name"] for sp in cb["stages"][0]["steps"]]
    assert names == ["Vetting Status Monitoring", "Background Checks Initiation", "Onboarding Task", "Send Welcome Mail"]
    assert ren["Monitor Vetting Status"] == "Vetting Status Monitoring"
    assert cb["stages"][0]["name"] == "Vetting and checks"      # "background" is not in the stage name: kept


def test_label_and_flag_override_the_pattern_step():
    ev = pd.DataFrame({"l3": ["Case Tracking", None, None, "Not a step"],
                       "process": pd.array([False, False, True, None], dtype="boolean")})
    st = pd.Series(["Offer Processing", "Vetting Status Monitoring", "Offer Processing", "Offer Processing"])
    out = C.flag_steps(ev, st, ["Case Tracking", "Offer Processing", "Vetting Status Monitoring"])
    assert list(out) == ["Case Tracking", C.OTHER, "Offer Processing", "Offer Processing"]
