import hashlib
import os
import uuid
from datetime import timedelta
import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from tests.conftest import TEST_PG_APP_URL, create_user_direct
from app.core.config import get_settings
from app.database.base import utc_now
from app.database.session import clear_tenant_context, set_tenant_context
from app.integrations.storage import (
    InMemoryStorageBackend,
    S3StorageBackend,
    get_storage_backend,
    set_storage_backend_override,
)
from app.modules.attachments.models import Attachment
from app.workers.tasks import (
    execute_abandoned_uploads_cleanup,
    execute_attachment_object_cleanup,
)

# Valid minimal 1x1 PNG binary
VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)
VALID_PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< >>\n%%EOF\n"


async def _login(client: AsyncClient, email: str, password: str = "EnterprisePass123") -> str:
    res = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


async def _setup_org_and_issue(pg_client: AsyncClient, pg_clean_db: AsyncEngine):
    sa = await create_user_direct(
        pg_clean_db, email="sa.s5a@taskflow.io", full_name="SA S5A", is_superadmin=True
    )
    owner = await create_user_direct(pg_clean_db, email="owner.s5a@acme.io", full_name="Owner S5A")
    lead = await create_user_direct(pg_clean_db, email="lead.s5a@acme.io", full_name="Lead S5A")
    dev1 = await create_user_direct(pg_clean_db, email="dev1.s5a@acme.io", full_name="Dev One")
    dev2 = await create_user_direct(pg_clean_db, email="dev2.s5a@acme.io", full_name="Dev Two")
    viewer = await create_user_direct(pg_clean_db, email="viewer.s5a@acme.io", full_name="Viewer S5A")
    guest = await create_user_direct(pg_clean_db, email="guest.s5a@client.io", full_name="Guest S5A")
    other_org_owner = await create_user_direct(
        pg_clean_db, email="owner.b5a@beta.io", full_name="Owner Beta"
    )

    sa_tok = await _login(pg_client, sa.email)
    owner_tok = await _login(pg_client, owner.email)
    lead_tok = await _login(pg_client, lead.email)
    dev1_tok = await _login(pg_client, dev1.email)
    dev2_tok = await _login(pg_client, dev2.email)
    viewer_tok = await _login(pg_client, viewer.email)
    guest_tok = await _login(pg_client, guest.email)
    other_owner_tok = await _login(pg_client, other_org_owner.email)

    org_a_res = await pg_client.post(
        "/api/v1/organizations",
        json={"name": "Acme 5A", "slug": f"acme-5a-{uuid.uuid4().hex[:6]}", "owner_user_id": str(owner.id)},
        headers={"Authorization": f"Bearer {sa_tok}"},
    )
    assert org_a_res.status_code == 201, org_a_res.text
    org_a_id = org_a_res.json()["id"]

    org_b_res = await pg_client.post(
        "/api/v1/organizations",
        json={"name": "Beta 5A", "slug": f"beta-5a-{uuid.uuid4().hex[:6]}", "owner_user_id": str(other_org_owner.id)},
        headers={"Authorization": f"Bearer {sa_tok}"},
    )
    assert org_b_res.status_code == 201, org_b_res.text
    org_b_id = org_b_res.json()["id"]

    for u in [lead, dev1, dev2, viewer]:
        r = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/members",
            json={"user_id": str(u.id), "role": "MEMBER"},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert r.status_code == 201, r.text

    rg = await pg_client.post(
        f"/api/v1/organizations/{org_a_id}/members",
        json={"user_id": str(guest.id), "role": "GUEST"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert rg.status_code == 201, rg.text

    # Project 1 (guest IS assigned) and Project 2 (private, guest is NOT assigned)
    p1 = await pg_client.post(
        f"/api/v1/organizations/{org_a_id}/projects",
        json={"key": "ATT", "name": "Attach Main", "lead_id": str(lead.id), "visibility": "PRIVATE"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert p1.status_code == 201, p1.text
    p1_id = p1.json()["id"]

    p2 = await pg_client.post(
        f"/api/v1/organizations/{org_a_id}/projects",
        json={"key": "SEC", "name": "Attach Secret", "lead_id": str(lead.id), "visibility": "PRIVATE"},
        headers={"Authorization": f"Bearer {owner_tok}"},
    )
    assert p2.status_code == 201, p2.text
    p2_id = p2.json()["id"]

    for u, role in [(dev1, "DEVELOPER"), (dev2, "DEVELOPER"), (viewer, "VIEWER"), (guest, "GUEST")]:
        pm = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/projects/{p1_id}/members",
            json={"user_id": str(u.id), "role": role},
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert pm.status_code == 201, pm.text

    i1 = await pg_client.post(
        f"/api/v1/organizations/{org_a_id}/projects/{p1_id}/issues",
        json={"summary": "Issue with private attachments", "issue_type": "TASK", "priority": "HIGH"},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert i1.status_code == 201, i1.text
    i1_id = i1.json()["id"]

    i2 = await pg_client.post(
        f"/api/v1/organizations/{org_a_id}/projects/{p2_id}/issues",
        json={"summary": "Secret project issue", "issue_type": "BUG", "priority": "HIGH"},
        headers={"Authorization": f"Bearer {lead_tok}"},
    )
    assert i2.status_code == 201, i2.text
    i2_id = i2.json()["id"]

    return {
        "org_a_id": org_a_id,
        "org_b_id": org_b_id,
        "p1_id": p1_id,
        "p2_id": p2_id,
        "i1_id": i1_id,
        "i2_id": i2_id,
        "owner": (owner, owner_tok),
        "lead": (lead, lead_tok),
        "dev1": (dev1, dev1_tok),
        "dev2": (dev2, dev2_tok),
        "viewer": (viewer, viewer_tok),
        "guest": (guest, guest_tok),
        "other_owner": (other_org_owner, other_owner_tok),
    }


def _configure_live_minio(monkeypatch) -> S3StorageBackend:
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    monkeypatch.setenv("STORAGE_ENDPOINT_URL", "http://localhost:9000")
    monkeypatch.setenv("STORAGE_PUBLIC_ENDPOINT_URL", "http://localhost:9000")
    monkeypatch.setenv("STORAGE_ACCESS_KEY", "taskflow_minio")
    monkeypatch.setenv("STORAGE_SECRET_KEY", "taskflow_minio_secret")
    monkeypatch.setenv("STORAGE_BUCKET", "taskflow-attachments")
    monkeypatch.setenv("STORAGE_REGION", "us-east-1")
    monkeypatch.setenv("STORAGE_SECURE", "false")
    get_settings.cache_clear()
    set_storage_backend_override(None)
    backend = get_storage_backend()
    assert isinstance(backend, S3StorageBackend)
    return backend


@pytest.mark.asyncio
async def test_stage5a_live_minio_upload_presigned_download_and_idempotent_cleanup(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    # Skip gracefully only if local MinIO is offline; when Docker core stack is up this executes end-to-end.
    minio_reachable = False
    try:
        async with httpx.AsyncClient(timeout=2.0) as probe:
            resp = await probe.get("http://localhost:9000/minio/health/live")
            minio_reachable = resp.status_code == 200
    except Exception:
        minio_reachable = False
    if not minio_reachable:
        pytest.skip("Live MinIO container on localhost:9000 is not reachable")

    backend = _configure_live_minio(monkeypatch)
    ctx = await _setup_org_and_issue(pg_client, pg_clean_db)
    org_a_id, i1_id = ctx["org_a_id"], ctx["i1_id"]
    _, dev1_tok = ctx["dev1"]

    # 1. Upload valid PNG -> stored in private MinIO bucket under unpredictable key
    up = await pg_client.post(
        f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
        files={"file": ("screenshot.png", VALID_PNG_BYTES, "image/png")},
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert up.status_code == 201, up.text
    att = up.json()
    att_id = att["id"]
    assert att["original_filename"] == "screenshot.png"
    assert att["mime_type"] == "image/png"
    assert att["size_bytes"] == len(VALID_PNG_BYTES)
    assert att["checksum_sha256"] == hashlib.sha256(VALID_PNG_BYTES).hexdigest()
    assert att["status"] == "READY"
    assert att["can_delete"] is True

    # Look up storage_key directly in DB under explicit tenant context (FORCE RLS applies even to table owner)
    async with pg_clean_db.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.current_org_id', :org, true)"),
            {"org": org_a_id},
        )
        storage_key = (
            await conn.execute(text("SELECT storage_key FROM public.attachments WHERE id = :aid"), {"aid": att_id})
        ).scalar_one()
    assert "screenshot.png" not in storage_key
    assert storage_key.startswith(f"orgs/{org_a_id}/projects/")
    assert backend.object_exists(storage_key) is True

    # 2. Verify MinIO bucket stays strictly private (unsigned GET must return 403)
    async with httpx.AsyncClient(timeout=5.0) as http:
        anon_get = await http.get(f"http://localhost:9000/taskflow-attachments/{storage_key}")
        assert anon_get.status_code == 403

    # 3. Generate short-lived authorized presigned URL and fetch exact bytes from MinIO
    presign = await pg_client.get(
        f"/api/v1/organizations/{org_a_id}/attachments/{att_id}/presigned-url",
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert presign.status_code == 200, presign.text
    presign_data = presign.json()
    assert presign_data["expires_in_seconds"] == 120
    async with httpx.AsyncClient(timeout=5.0) as http:
        signed_res = await http.get(presign_data["download_url"])
        assert signed_res.status_code == 200
        assert signed_res.content == VALID_PNG_BYTES

    # 4. Authorized streaming download sets hardened headers
    stream = await pg_client.get(
        f"/api/v1/organizations/{org_a_id}/attachments/{att_id}/download?mode=stream",
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert stream.status_code == 200
    assert stream.content == VALID_PNG_BYTES
    assert stream.headers.get("x-content-type-options") == "nosniff"
    assert "attachment" in (stream.headers.get("content-disposition") or "")

    # 5. Delete attachment -> marks DELETED immediately, then idempotent Celery cleanup purges MinIO object
    delete_res = await pg_client.delete(
        f"/api/v1/organizations/{org_a_id}/attachments/{att_id}",
        headers={"Authorization": f"Bearer {dev1_tok}"},
    )
    assert delete_res.status_code == 200, delete_res.text
    assert delete_res.json()["status"] == "DELETED"

    cleanup_1 = await execute_attachment_object_cleanup(org_a_id, att_id, database_url=TEST_PG_APP_URL)
    assert cleanup_1["status"] == "purged"
    assert cleanup_1["purged"] is True
    assert backend.object_exists(storage_key) is False

    # Idempotency check #1: already PURGED row
    cleanup_2 = await execute_attachment_object_cleanup(org_a_id, att_id, database_url=TEST_PG_APP_URL)
    assert cleanup_2["status"] == "already_purged"
    assert cleanup_2["purged"] is True

    # Idempotency check #2: DELETED DB row whose S3 object is already gone handles missing key cleanly
    async with pg_clean_db.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.current_org_id', :org, true)"),
            {"org": org_a_id},
        )
        await conn.execute(
            text("UPDATE public.attachments SET status = 'DELETED' WHERE id = :aid"),
            {"aid": att_id},
        )
    cleanup_3 = await execute_attachment_object_cleanup(org_a_id, att_id, database_url=TEST_PG_APP_URL)
    assert cleanup_3["status"] == "purged"
    assert cleanup_3["purged"] is True

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_stage5a_magic_bytes_extension_mime_size_path_traversal_and_rate_limit(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine, monkeypatch
):
    mem = InMemoryStorageBackend()
    set_storage_backend_override(mem)
    try:
        ctx = await _setup_org_and_issue(pg_client, pg_clean_db)
        org_a_id, i1_id = ctx["org_a_id"], ctx["i1_id"]
        _, dev1_tok = ctx["dev1"]
        url = f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments"
        headers = {"Authorization": f"Bearer {dev1_tok}"}

        # Executable MZ header disguised as .png
        r_mz = await pg_client.post(
            url,
            files={"file": ("malware.png", b"MZ\x90\x00fake-pe-binary", "image/png")},
            headers=headers,
        )
        assert r_mz.status_code == 400
        assert r_mz.json()["error"]["code"] == "attachment_magic_bytes_rejected"

        # Active SVG/HTML markup disguised as .png
        r_svg = await pg_client.post(
            url,
            files={"file": ("xss.png", b"<svg onload=alert(1)></svg>", "image/png")},
            headers=headers,
        )
        assert r_svg.status_code == 400
        assert r_svg.json()["error"]["code"] == "attachment_magic_bytes_rejected"

        # Spoofed PDF bytes
        r_pdf = await pg_client.post(
            url,
            files={"file": ("report.pdf", b"Not a real PDF payload at all", "application/pdf")},
            headers=headers,
        )
        assert r_pdf.status_code == 400
        assert r_pdf.json()["error"]["code"] == "attachment_content_mismatch"

        # Valid PNG bytes with contradictory MIME header
        r_mime = await pg_client.post(
            url,
            files={"file": ("ok.png", VALID_PNG_BYTES, "text/html")},
            headers=headers,
        )
        assert r_mime.status_code == 400
        assert r_mime.json()["error"]["code"] == "attachment_mime_mismatch"

        # Blocked extensions (.exe, .svg, .html)
        for bad_name in ["payload.exe", "vector.svg", "page.html"]:
            r_ext = await pg_client.post(
                url,
                files={"file": (bad_name, b"harmless", "application/octet-stream")},
                headers=headers,
            )
            assert r_ext.status_code == 400
            assert r_ext.json()["error"]["code"] == "attachment_extension_blocked"

        # Path traversal filename
        for bad_path in ["../../etc/passwd.txt", "sub/file.png", "sub\\file.png"]:
            r_path = await pg_client.post(
                url,
                files={"file": (bad_path, VALID_PNG_BYTES, "image/png")},
                headers=headers,
            )
            assert r_path.status_code == 400
            assert r_path.json()["error"]["code"] == "attachment_filename_unsafe"

        # Empty upload
        r_empty = await pg_client.post(
            url,
            files={"file": ("empty.txt", b"", "text/plain")},
            headers=headers,
        )
        assert r_empty.status_code == 400
        assert r_empty.json()["error"]["code"] == "attachment_empty_file"

        # Oversized upload
        monkeypatch.setenv("MAX_UPLOAD_BYTES", "32")
        get_settings.cache_clear()
        r_big = await pg_client.post(
            url,
            files={"file": ("huge.png", VALID_PNG_BYTES, "image/png")},
            headers=headers,
        )
        assert r_big.status_code == 413
        assert r_big.json()["error"]["code"] == "attachment_too_large"

        # Rate limit enforcement (use lead_tok for a clean per-user counter)
        _, lead_tok = ctx["lead"]
        lead_headers = {"Authorization": f"Bearer {lead_tok}"}
        monkeypatch.setenv("MAX_UPLOAD_BYTES", "10485760")
        monkeypatch.setenv("RATE_LIMIT_UPLOAD_PER_MIN", "2")
        get_settings.cache_clear()
        for idx in range(2):
            ok = await pg_client.post(
                url,
                files={"file": (f"note-{idx}.txt", b"hello world", "text/plain")},
                headers=lead_headers,
            )
            assert ok.status_code == 201, ok.text
        limited = await pg_client.post(
            url,
            files={"file": ("note-3.txt", b"rate limit me", "text/plain")},
            headers=lead_headers,
        )
        assert limited.status_code == 429
    finally:
        set_storage_backend_override(None)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_stage5a_storage_failure_and_abandoned_upload_cleanup(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    set_storage_backend_override(InMemoryStorageBackend(fail_put=True))
    try:
        ctx = await _setup_org_and_issue(pg_client, pg_clean_db)
        org_a_id, i1_id = ctx["org_a_id"], ctx["i1_id"]
        dev1, dev1_tok = ctx["dev1"]

        r = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            files={"file": ("fail.pdf", VALID_PDF_BYTES, "application/pdf")},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert r.status_code == 502
        assert r.json()["error"]["code"] == "storage_upload_failed"

        listed = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert listed.status_code == 200
        assert listed.json() == []

        # Create an abandoned PENDING attachment row with an orphaned storage object
        mem = InMemoryStorageBackend()
        set_storage_backend_override(mem)
        stale_key = f"orgs/{org_a_id}/projects/{ctx['p1_id']}/issues/{i1_id}/stale.pdf"
        mem.put_object(stale_key, VALID_PDF_BYTES, "application/pdf")
        stale_id = uuid.uuid4()
        stale_time = utc_now() - timedelta(hours=2)
        async with pg_clean_db.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.current_org_id', :org, true)"),
                {"org": org_a_id},
            )
            await conn.execute(
                text(
                    "INSERT INTO public.attachments "
                    "(id, organization_id, project_id, issue_id, uploader_id, original_filename, "
                    "storage_key, mime_type, size_bytes, checksum_sha256, status, created_at, updated_at) "
                    "VALUES (:id, :org, :proj, :issue, :up, 'stale.pdf', :key, 'application/pdf', :sz, :sha, 'PENDING', :ts, :ts)"
                ),
                {
                    "id": stale_id,
                    "org": uuid.UUID(org_a_id),
                    "proj": uuid.UUID(ctx["p1_id"]),
                    "issue": uuid.UUID(i1_id),
                    "up": dev1.id,
                    "key": stale_key,
                    "sz": len(VALID_PDF_BYTES),
                    "sha": hashlib.sha256(VALID_PDF_BYTES).hexdigest(),
                    "ts": stale_time,
                },
            )

        res = await execute_abandoned_uploads_cleanup(
            org_a_id, ttl_seconds=1800, database_url=TEST_PG_APP_URL
        )
        assert res["purged_count"] == 1
        assert str(stale_id) in res["purged_ids"]
        assert mem.object_exists(stale_key) is False
    finally:
        set_storage_backend_override(None)


@pytest.mark.asyncio
async def test_stage5a_rbac_guest_isolation_cross_tenant_and_unauth(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    mem = InMemoryStorageBackend()
    set_storage_backend_override(mem)
    try:
        ctx = await _setup_org_and_issue(pg_client, pg_clean_db)
        org_a_id, org_b_id = ctx["org_a_id"], ctx["org_b_id"]
        i1_id, i2_id = ctx["i1_id"], ctx["i2_id"]
        _, owner_tok = ctx["owner"]
        _, dev1_tok = ctx["dev1"]
        _, dev2_tok = ctx["dev2"]
        _, viewer_tok = ctx["viewer"]
        _, guest_tok = ctx["guest"]
        _, other_owner_tok = ctx["other_owner"]

        # Dev1 uploads on P1
        up_dev = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            files={"file": ("spec.pdf", VALID_PDF_BYTES, "application/pdf")},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert up_dev.status_code == 201, up_dev.text
        dev_att_id = up_dev.json()["id"]

        # Guest CAN upload on assigned P1
        up_guest = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            files={"file": ("guest-note.txt", b"Client feedback", "text/plain")},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert up_guest.status_code == 201, up_guest.text
        guest_att_id = up_guest.json()["id"]
        assert up_guest.json()["can_delete"] is False
        assert up_guest.json()["uploader"]["email"] is None

        # Guest CAN list and download on assigned P1 (email redacted)
        guest_list = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert guest_list.status_code == 200
        assert len(guest_list.json()) == 2
        assert all(item["uploader"]["email"] is None for item in guest_list.json())

        guest_dl = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/attachments/{dev_att_id}/download?mode=stream",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert guest_dl.status_code == 200
        assert guest_dl.content == VALID_PDF_BYTES

        # Guest CANNOT delete even their own uploaded attachment
        guest_del = await pg_client.delete(
            f"/api/v1/organizations/{org_a_id}/attachments/{guest_att_id}",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert guest_del.status_code == 403

        # Guest CANNOT access unassigned P2 issue attachments (upload/list)
        guest_p2_list = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/issues/{i2_id}/attachments",
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert guest_p2_list.status_code == 403
        guest_p2_up = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/issues/{i2_id}/attachments",
            files={"file": ("x.txt", b"nope", "text/plain")},
            headers={"Authorization": f"Bearer {guest_tok}"},
        )
        assert guest_p2_up.status_code == 403

        # VIEWER can list/download on P1, CANNOT upload or delete
        v_list = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert v_list.status_code == 200
        v_up = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            files={"file": ("v.txt", b"no", "text/plain")},
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert v_up.status_code == 403
        v_del = await pg_client.delete(
            f"/api/v1/organizations/{org_a_id}/attachments/{dev_att_id}",
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert v_del.status_code == 403

        # Dev2 CANNOT delete Dev1's attachment, Project Admin (Owner) CAN
        dev2_del = await pg_client.delete(
            f"/api/v1/organizations/{org_a_id}/attachments/{dev_att_id}",
            headers={"Authorization": f"Bearer {dev2_tok}"},
        )
        assert dev2_del.status_code == 403

        # Cross-tenant Org B owner receives 404/403 without leaking attachment existence
        cross_dl = await pg_client.get(
            f"/api/v1/organizations/{org_b_id}/attachments/{dev_att_id}/download",
            headers={"Authorization": f"Bearer {other_owner_tok}"},
        )
        assert cross_dl.status_code == 404
        cross_wrong_org = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/attachments/{dev_att_id}/download",
            headers={"Authorization": f"Bearer {other_owner_tok}"},
        )
        assert cross_wrong_org.status_code == 403

        # Unauthenticated request denied
        unauth = await pg_client.get(
            f"/api/v1/organizations/{org_a_id}/attachments/{dev_att_id}/presigned-url"
        )
        assert unauth.status_code == 401

        # Owner deletes successfully
        own_del = await pg_client.delete(
            f"/api/v1/organizations/{org_a_id}/attachments/{dev_att_id}",
            headers={"Authorization": f"Bearer {owner_tok}"},
        )
        assert own_del.status_code == 200
    finally:
        set_storage_backend_override(None)


@pytest.mark.asyncio
async def test_stage5a_attachments_postgres_rls_isolation(
    pg_client: AsyncClient, pg_clean_db: AsyncEngine
):
    mem = InMemoryStorageBackend()
    set_storage_backend_override(mem)
    try:
        ctx = await _setup_org_and_issue(pg_client, pg_clean_db)
        org_a_id, org_b_id, i1_id = ctx["org_a_id"], ctx["org_b_id"], ctx["i1_id"]
        dev1, dev1_tok = ctx["dev1"]

        up = await pg_client.post(
            f"/api/v1/organizations/{org_a_id}/issues/{i1_id}/attachments",
            files={"file": ("rls.png", VALID_PNG_BYTES, "image/png")},
            headers={"Authorization": f"Bearer {dev1_tok}"},
        )
        assert up.status_code == 201
        att_id = uuid.UUID(up.json()["id"])

        app_engine = create_async_engine(TEST_PG_APP_URL)
        app_session_factory = async_sessionmaker(bind=app_engine, class_=AsyncSession, expire_on_commit=False)
        try:
            # Verify ENABLE + FORCE ROW LEVEL SECURITY on attachments
            async with pg_clean_db.connect() as conn:
                rls = (
                    await conn.execute(
                        text(
                            "SELECT relrowsecurity, relforcerowsecurity "
                            "FROM pg_class WHERE relname = 'attachments'"
                        )
                    )
                ).one()
                assert rls == (True, True)

            # 1. Missing app.current_org_id fails closed
            async with app_session_factory() as s:
                rows = (await s.execute(select(Attachment))).scalars().all()
                assert rows == []

            # 2. Tenant B sees 0 Tenant A rows
            async with app_session_factory() as s:
                try:
                    await set_tenant_context(s, uuid.UUID(org_b_id))
                    rows = (await s.execute(select(Attachment).where(Attachment.id == att_id))).scalars().all()
                    assert rows == []

                    # Cross-tenant insert rejected by RLS WITH CHECK
                    with pytest.raises(Exception):
                        async with s.begin_nested():
                            await s.execute(
                                text(
                                    "INSERT INTO public.attachments "
                                    "(id, organization_id, project_id, issue_id, uploader_id, original_filename, "
                                    "storage_key, mime_type, size_bytes, checksum_sha256, status, created_at, updated_at) "
                                    "VALUES (:id, :org_a, :proj, :issue, :up, 'hack.png', :key, 'image/png', 10, :sha, 'READY', now(), now())"
                                ),
                                {
                                    "id": uuid.uuid4(),
                                    "org_a": uuid.UUID(org_a_id),
                                    "proj": uuid.UUID(ctx["p1_id"]),
                                    "issue": uuid.UUID(i1_id),
                                    "up": dev1.id,
                                    "key": f"hack/{uuid.uuid4()}",
                                    "sha": "0" * 64,
                                },
                            )
                finally:
                    await clear_tenant_context(s)

            # 3. Tenant A sees its attachment cleanly
            async with app_session_factory() as s:
                try:
                    await set_tenant_context(s, uuid.UUID(org_a_id))
                    found = (await s.execute(select(Attachment).where(Attachment.id == att_id))).scalar_one_or_none()
                    assert found is not None
                    assert found.original_filename == "rls.png"
                finally:
                    await clear_tenant_context(s)
        finally:
            await app_engine.dispose()
    finally:
        set_storage_backend_override(None)
