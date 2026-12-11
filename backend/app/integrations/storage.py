from typing import Protocol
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
    def check_health(self) -> bool: ...


class S3StorageBackend:
    """Real S3-compatible storage backend configured for MinIO or AWS S3."""

    def __init__(self) -> None:
        settings = get_settings()
        self.bucket = settings.STORAGE_BUCKET
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.STORAGE_ENDPOINT_URL,
            aws_access_key_id=settings.STORAGE_ACCESS_KEY,
            aws_secret_access_key=settings.STORAGE_SECRET_KEY,
            region_name=settings.STORAGE_REGION,
            use_ssl=settings.STORAGE_SECURE,
            config=BotoConfig(
                signature_version="s3v4",
                connect_timeout=1,
                read_timeout=2,
                retries={"max_attempts": 1},
            ),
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
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def check_health(self) -> bool:
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return True
        except (BotoCoreError, ClientError):
            return False


def get_storage_backend() -> ObjectStorageBackend:
    return S3StorageBackend()
