"""End-to-end offline API tests for health, ingestion, cached RAG, and audit logs."""

from tests.conftest import FakeAnthropicClient


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["database"] == "ok"
    assert data["redis"] == "ok"


def test_document_ingest_lifecycle_and_cached_rag_query(
    client, fake_claude: FakeAnthropicClient
):
    # 1. Ingest document
    ingest_payload = {
        "title": "Payment Webhook Security",
        "source_path": "sample_docs/payment_webhook_security.md",
        "doc_type": "api_spec",
        "content": (
            "# Payment Webhook Security\n\n"
            "## Signature Verification\n\n"
            "Verify the X-Webhook-Signature header using HMAC-SHA256 over the raw body "
            "and enforce a 300-second replay window."
        ),
    }
    resp = client.post("/api/v1/documents/ingest", json=ingest_payload)
    assert resp.status_code == 201
    ingest_data = resp.json()
    assert ingest_data["status"] == "created"
    assert ingest_data["chunks_created"] == 1
    doc_id = ingest_data["document"]["id"]

    # 2. Re-ingesting identical content is a no-op
    resp_same = client.post("/api/v1/documents/ingest", json=ingest_payload)
    assert resp_same.status_code == 201
    assert resp_same.json()["status"] == "unchanged"

    # 3. List documents
    list_resp = client.get("/api/v1/documents")
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1

    # 4. Query (cache miss -> calls mocked Claude)
    query_payload = {"question": "How do we verify webhook signature HMAC?", "top_k": 3}
    q1 = client.post("/api/v1/query", json=query_payload)
    assert q1.status_code == 200
    d1 = q1.json()
    assert d1["cache_hit"] is False
    assert d1["confidence"] == "high"
    assert len(d1["citations"]) == 1
    assert d1["citations"][0]["source_path"] == "sample_docs/payment_webhook_security.md"
    assert fake_claude.messages.call_count == 1

    # 5. Query again (cache hit -> Claude NOT called a second time)
    q2 = client.post("/api/v1/query", json=query_payload)
    assert q2.status_code == 200
    d2 = q2.json()
    assert d2["cache_hit"] is True
    assert d2["citations"] == d1["citations"]
    assert fake_claude.messages.call_count == 1

    # 6. Audit logs should record both queries
    audit_resp = client.get("/api/v1/audit-logs?source=api")
    assert audit_resp.status_code == 200
    audit_data = audit_resp.json()
    assert audit_data["total"] == 2
    assert audit_data["logs"][0]["tool_name"] == "post_query"

    # 7. Delete document
    del_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    # 8. Deleting missing document returns 404
    missing_resp = client.delete(f"/api/v1/documents/{doc_id}")
    assert missing_resp.status_code == 404
