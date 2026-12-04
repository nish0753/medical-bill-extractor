import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.pipeline.ingest import IngestError
from app.pipeline.llm_client import QuotaExhausted

DOC = {"schema_version": 2, "document_id": "d", "source_file": "document.png", "page_count": 1, "status": "passed",
       "status_reasons": [], "confidence": 1.0, "confidence_reason": "every check passed",
       "pages": [{"page_no": 1, "page_type": "Bill Detail", "text_source": "ocr"}],
       "bills": [{"bill_id": "b1", "lines": [{"line_id": "b1-0001", "item_name": "X", "item_amount": 5.0,
                                              "confidence": 1.0, "role": "billable"}]}]}


@pytest.fixture
def client(monkeypatch):
    calls = []

    async def fake_run(data, name, settings=None):
        calls.append((data, name))
        return DOC

    monkeypatch.setattr("app.runner.run_document", fake_run)
    c = TestClient(app)
    c.calls = calls
    return c


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(buf, format="PNG")
    return buf.getvalue()


def test_file_upload_core_view(client):
    res = client.post("/v2/extract", files={"file": ("Patient Name.png", png(), "image/png")})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "passed" and "confidence" not in body["bills"][0]["lines"][0]
    assert client.calls[0][1] == "document.png"  # the uploaded file name never reaches the pipeline


def test_full_view(client):
    res = client.post("/v2/extract?view=full", files={"file": ("a.png", png(), "image/png")})
    assert res.json()["bills"][0]["lines"][0]["confidence"] == 1.0


@pytest.mark.parametrize("kwargs,status,code", [
    ({"files": {"file": ("a.png", b"", "image/png")}}, 400, "empty_file"),
    ({"json": {"url": "ftp://x/y.pdf"}}, 400, "bad_url"),
    ({"json": {"nope": 1}}, 400, "bad_url"),
    ({"content": b"raw", "headers": {"content-type": "text/plain"}}, 422, "invalid_body"),
    ({"data": {"other": "x"}, "files": {"x": ("a", b"1")}}, 422, "invalid_body"),
])
def test_bad_requests(client, kwargs, status, code):
    res = client.post("/v2/extract", **kwargs)
    assert res.status_code == status and res.json()["error"]["code"] == code


def test_bad_view(client):
    res = client.post("/v2/extract?view=all", files={"file": ("a.png", png(), "image/png")})
    assert res.status_code == 422 and res.json()["error"]["code"] == "invalid_view"


def test_too_large(client, monkeypatch):
    from app.core.settings import load_settings
    monkeypatch.setattr("app.api_v2.get_settings", lambda: load_settings({"MAX_UPLOAD_MB": "1"}, env_file=None))
    res = client.post("/v2/extract", files={"file": ("a.pdf", b"%PDF-" + b"0" * (1024 * 1024 + 10), "application/pdf")})
    assert res.status_code == 413 and res.json()["error"]["code"] == "too_large"


@pytest.mark.parametrize("exc,status,code", [
    (IngestError("unsupported_type", "Only PDF, PNG and JPEG files are accepted."), 400, "unsupported_type"),
    (QuotaExhausted("limit"), 429, "quota_exhausted"),
    (RuntimeError("boom"), 500, "internal_error"),
])
def test_pipeline_errors(monkeypatch, exc, status, code):
    async def failing(*a, **k):
        raise exc

    monkeypatch.setattr("app.runner.run_document", failing)
    res = TestClient(app).post("/v2/extract", files={"file": ("a.png", png(), "image/png")})
    assert res.status_code == status and res.json()["error"]["code"] == code
    assert "boom" not in res.text  # internal details stay in the log


def test_url_download(client, monkeypatch):
    monkeypatch.setattr("app.api_v2._download", lambda url, limit: png())
    res = client.post("/v2/extract", json={"url": "https://example.com/bills/x.png?sig=1"})
    assert res.status_code == 200 and client.calls[0][1] == "document.png"
