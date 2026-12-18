"""Modular candle storage. Datasets are stored as Parquet blobs keyed by ``storage_key``.

``LocalParquetStore`` is used by default. ``S3ParquetStore`` implements the same
interface for object storage (requires ``boto3``; enable with CA_STORAGE_BACKEND=s3).
"""
from __future__ import annotations

import io
from abc import ABC, abstractmethod
from functools import lru_cache
from pathlib import Path

import pandas as pd

from ..config import get_settings

COLUMNS = ["timestamp", "symbol", "open", "high", "low", "close", "volume"]


class CandleStore(ABC):
    @abstractmethod
    def write(self, key: str, df: pd.DataFrame) -> None: ...

    @abstractmethod
    def _read_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    def read(self, key: str) -> pd.DataFrame:
        return _cached_read(self, key)

    @staticmethod
    def to_parquet_bytes(df: pd.DataFrame) -> bytes:
        buf = io.BytesIO()
        df[COLUMNS].to_parquet(buf, index=False)
        return buf.getvalue()


@lru_cache(maxsize=32)
def _cached_read(store: CandleStore, key: str) -> pd.DataFrame:
    df = pd.read_parquet(io.BytesIO(store._read_bytes(key)))
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("Asia/Kolkata")
    return df.sort_values("timestamp").reset_index(drop=True)


class LocalParquetStore(CandleStore):
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = key.replace("/", "_").replace("..", "_")
        return self.root / f"{safe}.parquet"

    def write(self, key: str, df: pd.DataFrame) -> None:
        self._path(key).write_bytes(self.to_parquet_bytes(df))
        _cached_read.cache_clear()

    def _read_bytes(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)
        _cached_read.cache_clear()


class S3ParquetStore(CandleStore):  # pragma: no cover - requires external service
    def __init__(self, bucket: str, prefix: str = "datasets/"):
        import boto3  # imported lazily so boto3 stays optional

        self.bucket, self.prefix = bucket, prefix
        self.client = boto3.client("s3")

    def _key(self, key: str) -> str:
        return f"{self.prefix}{key}.parquet"

    def write(self, key: str, df: pd.DataFrame) -> None:
        self.client.put_object(Bucket=self.bucket, Key=self._key(key), Body=self.to_parquet_bytes(df))
        _cached_read.cache_clear()

    def _read_bytes(self, key: str) -> bytes:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(key))["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(key))
        _cached_read.cache_clear()


class DatabaseParquetStore(CandleStore):
    """Parquet blobs in the ``candle_blobs`` table — survives redeploys on hosts with an
    ephemeral filesystem. Uses its own short sessions so writes commit independently."""

    def write(self, key: str, df: pd.DataFrame) -> None:
        from ..db import SessionLocal
        from ..models import CandleBlob

        data = self.to_parquet_bytes(df)
        with SessionLocal() as db:
            row = db.get(CandleBlob, key)
            if row:
                row.data = data
            else:
                db.add(CandleBlob(key=key, data=data))
            db.commit()
        _cached_read.cache_clear()

    def _read_bytes(self, key: str) -> bytes:
        from ..db import SessionLocal
        from ..models import CandleBlob

        with SessionLocal() as db:
            row = db.get(CandleBlob, key)
            if row is None:
                raise FileNotFoundError(f"Candle blob {key!r} not found")
            return bytes(row.data)

    def delete(self, key: str) -> None:
        from ..db import SessionLocal
        from ..models import CandleBlob

        with SessionLocal() as db:
            row = db.get(CandleBlob, key)
            if row:
                db.delete(row)
                db.commit()
        _cached_read.cache_clear()


_store: CandleStore | None = None


def get_store() -> CandleStore:
    global _store
    if _store is None:
        s = get_settings()
        if s.storage_backend == "s3":
            if not s.s3_bucket:
                raise RuntimeError("CA_S3_BUCKET is required when CA_STORAGE_BACKEND=s3")
            _store = S3ParquetStore(s.s3_bucket, s.s3_prefix)
        elif s.storage_backend == "db":
            _store = DatabaseParquetStore()
        else:
            _store = LocalParquetStore(Path(s.data_dir) / "datasets")
    return _store


def set_store(store: CandleStore) -> None:
    global _store
    _store = store
    _cached_read.cache_clear()
