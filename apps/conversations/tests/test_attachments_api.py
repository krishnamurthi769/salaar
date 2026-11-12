"""Phase 2 — the attachment upload view stores structured provenance.

POST /v1/attachments must read a document into located segments (sheet/cell/page/section)
and persist them, so a later citation can point back into the file. Images still take the
vision path and carry no text segments.
"""
import io

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def client(db):
    from apps.billing.services import TokenService

    user = get_user_model().objects.create_user(email="att@example.com", password=PASSWORD)
    TokenService.ensure_signup_grant(user)
    api = APIClient()
    api.force_authenticate(user=user)
    return api


def _upload(client, name, data, content_type):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return client.post(
        "/v1/attachments",
        {"file": SimpleUploadedFile(name, data, content_type=content_type)},
        format="multipart",
    )


@pytest.mark.django_db
def test_xlsx_upload_stores_cell_level_segments(client):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Revenue"
    ws.append(["Month", "Orders", "Revenue"])
    ws.append(["M1", 500, 150000])
    buf = io.BytesIO()
    wb.save(buf)

    res = _upload(client, "model.xlsx", buf.getvalue(),
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert res.status_code == 201
    segs = res.json()["segments"]
    row = next(s for s in segs if "150000" in s["text"])
    assert row["sheet"] == "Revenue" and row["cell_range"] == "A2:C2" and row["row"] == 2


@pytest.mark.django_db
def test_csv_upload_stores_per_row_segments(client):
    res = _upload(client, "revenue.csv",
                  b"Month,Orders,Revenue\nM1,500,150000\nM2,600,180000\n", "text/csv")
    assert res.status_code == 201
    segs = res.json()["segments"]
    m2 = next(s for s in segs if "M2" in s["text"])
    assert m2["row"] == 3 and m2["sheet"] == "revenue"


@pytest.mark.django_db
def test_image_upload_has_no_text_segments(client):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(buf, format="PNG")
    res = _upload(client, "shot.png", buf.getvalue(), "image/png")
    assert res.status_code == 201
    body = res.json()
    assert body["is_image"] is True
    assert body["segments"] == []        # images go through vision, not the text extractor


@pytest.mark.django_db
def test_unsupported_document_still_415(client):
    res = _upload(client, "audio.xyz", b"\x00\x01\x02", "application/octet-stream")
    assert res.status_code == 415
