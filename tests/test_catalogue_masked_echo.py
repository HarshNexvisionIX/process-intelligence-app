"""The AI only sees masked values (a client's name -> <org>); an answer that echoes the masked application name
is accepted and mapped back to the real name, and an application that is not in the data is still refused."""
from unittest import mock

from app.api import catalogue_ai as A
from app.nocase import payloads


def test_masked_application_name_is_mapped_back():
    with mock.patch.object(payloads, "always_masked", lambda: ["acmecorp"]):
        real = "Exion (exion.acmecorp.co.in)"
        masked = payloads.scrub_text(real)[0]
        assert masked != real
        body = {"patterns": [{"id": "P1", "app": real}, {"id": "P2", "app": "Excel"}]}
        cb = {"stages": [{"name": "Intake", "steps": [{"name": "Enter request", "definition": "d",
                                                         "clues": {"apps": [masked, "Excel"]}}]}]}
        data = {"codebook": cb, "patterns": [{"id": p, "step": "Enter request", "confidence": "high"} for p in ("P1", "P2")]}
        assert A.check_design(data, body) == []
        assert cb["stages"][0]["steps"][0]["clues"]["apps"] == [real, "Excel"]
        cb["stages"][0]["steps"][0]["clues"]["apps"] = ["SAP Cloud"]
        errs = A.check_design(data, body)
        assert errs and "SAP Cloud" in errs[0] and "acmecorp" not in errs[0]
