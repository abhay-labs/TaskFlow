from dataclasses import dataclass, field
from typing import Any, Optional, Protocol
import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from app.core.config import get_settings


class ObjectStorageBackend(Protocol):
    """S3-compatible object storage interface (MinIO / AWS S3)."""

    def ensure_bucket(self) -> None: ...
    def put_object(self, key: str, data: bytes, content_type: str) -> None: ...
    def get_object_bytes(self, key: str) -> bytes: ...
    def delete_object(self, key: str) -> None: ...
    def head_object(self, key: str) -> dict[str, Any]: ...
    def object_exists(self, key: str) -> bool: ...
    def generate_presigned_download_url(
        self,
        key: str,
        *,
        expires_seconds: int = 120,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> str: ...
    def check_health(self) -> bool: ...


def _is_not_found_client_error(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in ("404", "NoSuchKey", "NotFound") or status == 404


class S3StorageBackend:
    """Real S3-compatible storage backend configured for private MinIO or AWS S3 buckets."""

    def __init__(self) -> None:
        settings = get_settings()
        self.bucket = settings.STORAGE_BUCKET
        common_kwargs: dict[str, Any] = {
            "aws_access_key_id": settings.STORAGE_ACCESS_KEY,
            "aws_secret_access_key": settings.STORAGE_SECRET_KEY,
            "region_name": settings.STORAGE_REGION,
            "use_ssl": settings.STORAGE_SECURE,
            "config": BotoConfig(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                connect_timeout=2,
                read_timeout=10,
                retries={"max_attempts": 2},
            ),
        }
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.STORAGE_ENDPOINT_URL,
            **common_kwargs,
        )
        public_ep = settings.STORAGE_PUBLIC_ENDPOINT_URL or settings.STORAGE_ENDPOINT_URL
        self._presign_client = (
            self.client
            if public_ep == settings.STORAGE_ENDPOINT_URL
            else boto3.client("s3", endpoint_url=public_ep, **common_kwargs)
        )

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError:
            self.client.create_bucket(Bucket=self.bucket)

    def put_object(self, key: str, data: bytes, content_type: str) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    def get_object_bytes(self, key: str) -> bytes:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return resp["Body"].read()

    def delete_object(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if not _is_not_found_client_error(exc):
                raise

    def head_object(self, key: str) -> dict[str, Any]:
        resp = self.client.head_object(Bucket=self.bucket, Key=key)
        return {
            "content_length": int(resp.get("ContentLength", 0)),
            "content_type": resp.get("ContentType"),
            "etag": str(resp.get("ETag", "")).strip('"'),
        }

    def object_exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as exc:
            if _is_not_found_client_error(exc):
                return False
            raise

    def generate_presigned_download_url(
        self,
        key: str,
        *,
        expires_seconds: int = 120,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> str:
        params: dict[str, Any] = {"Bucket": self.bucket, "Key": key}
        if filename:
            safe_disp = filename.replace('"', "")
            params["ResponseContentDisposition"] = f'attachment; filename="{safe_disp}"'
        if content_type:
            params["ResponseContentType"] = content_type
        return self._presign_client.generate_presigned_url(
            "get_object",
            Params=params,
            ExpiresIn=max(30, min(expires_seconds, 900)),
        )

    def check_health(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return True
        except (BotoCoreError, ClientError):
            return False


@dataclass
class InMemoryStorageBackend:
    """Isolated in-memory storage adapter used only when MinIO/S3 is unavailable in unit tests."""

    objects: dict[str, tuple[bytes, str]] = field(default_factory=dict)
    fail_put: bool = False
    fail_delete: bool = False

    def ensure_bucket(self) -> None:
        return

    def put_object(self, key: str, data: bytes, content_type: str) -> None:
        if self.fail_put:
            raise RuntimeError("Simulated object storage upload failure")
        self.objects[key] = (data, content_type)

    def get_object_bytes(self, key: str) -> bytes:
        if key not in self.objects:
            raise FileNotFoundError(key)
        return self.objects[key][0]

    def delete_object(self, key: str) -> None:
        if self.fail_delete:
            raise RuntimeError("Simulated object storage delete failure")
        self.objects.pop(key, None)

    def head_object(self, key: str) -> dict[str, Any]:
        if key not in self.objects:
            raise FileNotFoundError(key)
        data, ct = self.objects[key]
        return {"content_length": len(data), "content_type": ct, "etag": "memory"}

    def object_exists(self, key: str) -> bool:
        return key in self.objects

    def generate_presigned_download_url(
        self,
        key: str,
        *,
        expires_seconds: int = 120,
        filename: Optional[str] = None,
        content_type: Optional[str] = None,
    ) -> str:
        _ = (filename, content_type)
        return f"https://memory-storage.local/{key}?X-Amz-Expires={expires_seconds}&signature=test"

    def check_health(self) -> bool:
        return True


_storage_backend_override: Optional[ObjectStorageBackend] = None


def set_storage_backend_override(backend: Optional[ObjectStorageBackend]) -> None:
    global _storage_backend_override
    _storage_backend_override = backend


def get_storage_backend_override() -> Optional[ObjectStorageBackend]:
    return _storage_backend_override


def get_storage_backend() -> ObjectStorageBackend:
    if _storage_backend_override is not None:
        return _storage_backend_override
    settings = get_settings()
    if settings.STORAGE_BACKEND == "memory":
        return _DEFAULT_MEMORY_BACKEND
    return S3StorageBackend()


_DEFAULT_MEMORY_BACKEND = InMemoryStorageBackend()
