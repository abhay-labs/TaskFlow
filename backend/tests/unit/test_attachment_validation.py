import pytest
from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.attachments.validation import sanitize_filename, validate_upload_payload

_DEFAULT_SETTINGS = Settings(
    APP_ENV="test",
    JWT_SECRET_KEY="taskflow-test-secret-key-at-least-32-chars",
)


def test_sanitize_filename_rejects_traversal_and_dangerous_extensions():
    for bad in ["../secret.txt", "a/b.png", "a\\b.png", "bad\x00.png", "payload.exe", "xss.svg", "ui.html"]:
        with pytest.raises(AppError):
            sanitize_filename(bad)

    cleaned, ext = sanitize_filename('  "design-v1.png"  ')
    assert cleaned == "design-v1.png"
    assert ext == ".png"


def test_validate_upload_payload_accepts_valid_json_and_csv():
    res_json = validate_upload_payload(
        raw_filename="config.json",
        declared_mime="application/json",
        data=b'{"feature":"attachments"}',
        settings=_DEFAULT_SETTINGS,
    )
    assert res_json.mime_type == "application/json"

    res_csv = validate_upload_payload(
        raw_filename="metrics.csv",
        declared_mime="text/csv",
        data=b"key,points\nTASK-1,5\n",
        settings=_DEFAULT_SETTINGS,
    )
    assert res_csv.mime_type == "text/csv"


def test_validate_upload_payload_rejects_invalid_json_and_macho_magic():
    with pytest.raises(AppError) as bad_json:
        validate_upload_payload(
            raw_filename="broken.json",
            declared_mime="application/json",
            data=b"{not json",
            settings=_DEFAULT_SETTINGS,
        )
    assert bad_json.value.code == "attachment_content_mismatch"

    with pytest.raises(AppError) as bad_macho:
        validate_upload_payload(
            raw_filename="bin.png",
            declared_mime="image/png",
            data=b"\xcf\xfa\xed\xfe\x00\x00",
            settings=_DEFAULT_SETTINGS,
        )
    assert bad_macho.value.code == "attachment_magic_bytes_rejected"
