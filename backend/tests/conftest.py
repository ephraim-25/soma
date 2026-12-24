"""Shared pytest fixtures — lot 03 persistence + auth.

All tests share a dedicated SQLite file (DATABASE_URL is read lazily by the
app, and conftest is imported before any test module touches app.main).
"""

import os
import uuid

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_soma.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def make_client(org_name: str | None = None) -> TestClient:
    """Return a TestClient registered+logged in as a fresh org admin."""
    client = TestClient(app)
    resp = client.post(
        "/auth/register",
        json={
            "org_name": org_name or f"Org-{uuid.uuid4().hex[:8]}",
            "name": "Test Admin",
            "email": f"admin-{uuid.uuid4().hex[:10]}@test.dev",
            "password": "test-password-123",
        },
    )
    assert resp.status_code == 201, resp.text
    return client
