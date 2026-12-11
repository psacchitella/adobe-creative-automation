"""Storage abstraction.

The pipeline only talks to `Storage`, so swapping local disk for S3 (or Azure Blob,
Dropbox) is a config change, not a code change. Local is the default so reviewers can
run everything with no cloud account.
"""
from __future__ import annotations

import logging
import mimetypes
import os
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)


class Storage(Protocol):
    def put(self, key: str, data: bytes) -> str: ...
    def get(self, key: str) -> bytes: ...
    def exists(self, key: str) -> bool: ...
    def uri(self, key: str) -> str: ...


class LocalStorage:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ValueError(f"key escapes storage root: {key}")
        return p

    def put(self, key: str, data: bytes) -> str:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return str(p)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def uri(self, key: str) -> str:
        return str(self._path(key))


class S3Storage:
    """Writes to s3://bucket/prefix/key. Also mirrors to a local folder so the
    HTML report and reviewers still have files on disk."""

    def __init__(self, bucket: str, prefix: str = "", local_mirror: str | Path | None = None):
        import boto3  # optional dependency

        self.s3 = boto3.client("s3")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.mirror = LocalStorage(local_mirror) if local_mirror else None

    def _k(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def put(self, key: str, data: bytes) -> str:
        ctype = mimetypes.guess_type(key)[0] or "application/octet-stream"
        self.s3.put_object(Bucket=self.bucket, Key=self._k(key), Body=data, ContentType=ctype)
        if self.mirror:
            self.mirror.put(key, data)
        return self.uri(key)

    def get(self, key: str) -> bytes:
        if self.mirror and self.mirror.exists(key):
            return self.mirror.get(key)
        return self.s3.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()

    def exists(self, key: str) -> bool:
        if self.mirror and self.mirror.exists(key):
            return True
        try:
            self.s3.head_object(Bucket=self.bucket, Key=self._k(key))
            return True
        except Exception:
            return False

    def uri(self, key: str) -> str:
        return f"s3://{self.bucket}/{self._k(key)}"


def make_storage(output_root: str | Path) -> Storage:
    backend = os.getenv("STORAGE_BACKEND", "local").lower()
    if backend == "s3":
        bucket = os.environ["S3_BUCKET"]
        log.info("Using S3 storage: s3://%s/%s", bucket, os.getenv("S3_PREFIX", ""))
        return S3Storage(bucket, os.getenv("S3_PREFIX", ""), local_mirror=output_root)
    return LocalStorage(output_root)
