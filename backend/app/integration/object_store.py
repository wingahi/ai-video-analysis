from __future__ import annotations

import hashlib
import hmac
import shutil
import time
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError

from app.config.settings import Settings, get_settings


class ObjectStore(Protocol):
    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None: ...

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None: ...

    def download(self, key: str, dest: Path) -> None: ...

    def get_bytes(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def presign_get(self, key: str, expires_seconds: int = 900) -> str: ...

    def delete_prefix(self, prefix: str) -> int: ...


class S3ObjectStore:
    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.s3_bucket
        self._sse = settings.s3_sse
        self._client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint or None,
            region_name=settings.s3_region,
            aws_access_key_id=settings.s3_access_key or None,
            aws_secret_access_key=settings.s3_secret_key or None,
        )
        self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except ClientError:
            self._client.create_bucket(Bucket=self._bucket)

    def _extra(self, content_type: str) -> dict:
        extra: dict = {"ContentType": content_type}
        if self._sse:
            extra["ServerSideEncryption"] = self._sse
        return extra

    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        self._client.upload_file(
            str(path), self._bucket, key, ExtraArgs=self._extra(content_type)
        )

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=self._bucket, Key=key, Body=data, **self._extra(content_type))

    def download(self, key: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._client.download_file(self._bucket, key, str(dest))

    def get_bytes(self, key: str) -> bytes:
        response = self._client.get_object(Bucket=self._bucket, Key=key)
        return response["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self._client.head_object(Bucket=self._bucket, Key=key)
            return True
        except ClientError:
            return False

    def presign_get(self, key: str, expires_seconds: int = 900) -> str:
        return self._client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=expires_seconds,
        )

    def delete_prefix(self, prefix: str) -> int:
        deleted = 0
        paginator = self._client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self._bucket, Prefix=prefix):
            keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            for index in range(0, len(keys), 1000):
                batch = keys[index : index + 1000]
                if batch:
                    self._client.delete_objects(
                        Bucket=self._bucket, Delete={"Objects": batch, "Quiet": True}
                    )
                    deleted += len(batch)
        return deleted


class LocalObjectStore:
    """文件系统对象存储；通过 API 短期签名 URL 维持私有访问语义。"""

    def __init__(self, root: Path, base_url: str = "http://localhost:18000", secret: str = "") -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.base_url = base_url.rstrip("/")
        self.secret = secret or "local-object-store-dev-secret"

    def _path(self, key: str) -> Path:
        root = self.root.resolve()
        target = (root / key).resolve()
        if target != root and root not in target.parents:
            raise ValueError("invalid object key")
        return target

    def put_file(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        dest = self._path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        dest = self._path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def download(self, key: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self._path(key), dest)

    def get_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def _signature(self, key: str, expires: int) -> str:
        payload = f"{key}:{expires}".encode("utf-8")
        return hmac.new(self.secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()

    def presign_get(self, key: str, expires_seconds: int = 900) -> str:
        expires = int(time.time()) + max(1, expires_seconds)
        signature = self._signature(key, expires)
        return (
            f"{self.base_url}/api/v1/objects/{quote(key, safe='/')}"
            f"?expires={expires}&signature={signature}"
        )

    def verify(self, key: str, expires: int, signature: str) -> bool:
        if expires < int(time.time()):
            return False
        return hmac.compare_digest(self._signature(key, expires), signature)

    def resolve_file(self, key: str) -> Path | None:
        try:
            target = self._path(key)
        except ValueError:
            return None
        return target if target.is_file() else None

    def delete_prefix(self, prefix: str) -> int:
        target = self._path(prefix)
        if not target.exists():
            return 0
        if target.is_file():
            target.unlink()
            return 1
        count = sum(1 for item in target.rglob("*") if item.is_file())
        shutil.rmtree(target)
        return count


_store: ObjectStore | None = None


def get_object_store() -> ObjectStore:
    global _store
    if _store is None:
        settings = get_settings()
        backend = settings.resolved_object_store_backend
        if backend == "s3":
            _store = S3ObjectStore(settings)
        else:
            secret = settings.object_store_url_secret or settings.webhook_secret
            _store = LocalObjectStore(
                Path(settings.object_store_local_root),
                base_url=settings.public_base_url,
                secret=secret,
            )
    return _store
