"""Offline tests of the CrossRef Reference Verifier notebook's verdicts.

The notebook's own functions run against recorded-shape answers from Crossref
and doi.org, so nothing here touches the network. The case that matters most:
a real DOI registered with another agency (DataCite, mEDRA) is not in Crossref,
and must never be reported as an invalid DOI.
"""

import json
import unittest
from unittest import mock

from tests.package import test_notebooks_smoke as smoke

PATH = smoke.REPO / "notebooks" / "CrossRef_Reference_Verifier.ipynb"

ARXIV = {"type": "article", "DOI": "10.48550/ARXIV.1706.03762", "publisher": "arXiv",
         "title": "Attention Is All You Need", "issued": {"date-parts": [[2017]]},
         "author": [{"family": "Vaswani", "given": "Ashish"}]}
ARXIV_REF = ("Vaswani, Ashish. 2017. Attention Is All You Need. arXiv. "
             "https://doi.org/10.48550/arXiv.1706.03762")


class Answer:
    def __init__(self, status=200, payload=None):
        self.status_code, self.payload = status, payload

    def json(self):
        if self.payload is None:
            raise json.JSONDecodeError("not JSON", "", 0)
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class TestReferenceVerifier(unittest.TestCase):
    def setUp(self):
        missing = smoke._missing(set(smoke.HARNESS_MODULES) | smoke._imported_modules(PATH))
        if missing:
            self.skipTest(f"needs {', '.join(missing)}")
        self.nb = {}
        smoke.execute_notebook(PATH, namespace=self.nb)
        self.calls = []

    def verify(self, reference, metadata, handle=None, crossref=None):
        """Verify `reference`; each argument is the answer one service gives."""
        def get(url, **kwargs):
            self.calls.append((url, kwargs))
            if "api.crossref.org" in url:
                if "/works/" in url:
                    return crossref or Answer(404)
                return Answer(payload={"message": {"items": []}})
            return handle if "/api/handles/" in url else metadata
        with mock.patch.object(self.nb["requests"], "get", get), \
                mock.patch.object(self.nb["time"], "sleep"):
            return self.nb["verify_entry"](reference)

    def test_real_doi_from_another_agency_is_compared_not_called_invalid(self):
        result = self.verify(ARXIV_REF, Answer(payload=ARXIV))
        self.assertEqual(result["verdict"], "OK")
        self.assertIn("Attention Is All You Need", result["canonical_citation"])
        self.assertIn("arXiv", result["canonical_citation"])
        self.assertIn("not in CrossRef", result["issues"])
        self.assertIn("retraction status not checked", result["issues"])

    def test_wrong_reference_on_another_agencys_doi_is_a_mismatch(self):
        result = self.verify("Mead, Margaret. 1928. Coming of Age in Samoa. Morrow. "
                             "https://doi.org/10.48550/arXiv.1706.03762", Answer(payload=ARXIV))
        self.assertEqual(result["verdict"], "MISMATCH")
        self.assertIn("Vaswani", result["issues"])

    def test_doi_that_exists_nowhere_is_invalid(self):
        result = self.verify(ARXIV_REF, Answer(404), handle=Answer(404))
        self.assertEqual(result["verdict"], "DOI INVALID")
        self.assertIn("doi.org", result["issues"])

    def test_registered_doi_without_metadata_goes_to_review(self):
        for metadata in (Answer(404), Answer(406), Answer(200)):  # the last is an HTML page
            result = self.verify(ARXIV_REF, metadata, handle=Answer(payload={"responseCode": 1}))
            self.assertEqual(result["verdict"], "REVIEW")
            self.assertIn("by hand", result["issues"])

    def test_doi_service_failure_is_an_error_not_an_invalid_doi(self):
        with self.assertRaises(RuntimeError):
            self.verify(ARXIV_REF, Answer(503), handle=Answer(503))

    def test_email_goes_to_crossref_only(self):
        self.nb["config"].EMAIL = "reader@example.org"
        self.verify(ARXIV_REF, Answer(payload=ARXIV))
        sent = {("crossref" if "crossref" in url else "doi.org"): repr(kwargs)
                for url, kwargs in self.calls}
        self.assertIn("reader@example.org", sent["crossref"])
        self.assertNotIn("reader@example.org", sent["doi.org"])

    def test_crossref_doi_never_asks_doi_org(self):
        record = {**ARXIV, "title": [ARXIV["title"]], "container-title": ["arXiv"]}
        result = self.verify(ARXIV_REF, None, crossref=Answer(payload={"message": record}))
        self.assertEqual((result["verdict"], result["issues"]), ("OK", ""))
        self.assertFalse([url for url, _ in self.calls if "//doi.org" in url])


if __name__ == "__main__":
    unittest.main()
