"""Where the API keeps documents, jobs, plans and audit rows.

SupabaseStore talks to the hosted project's REST and Storage APIs with the
secret key (backend only, never sent to a browser). MemoryStore keeps the same
rows in dicts, for tests. Tables and columns: supabase/migrations/.
"""

import os
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from dotenv import load_dotenv

Row = dict[str, Any]
KEY = {"jobs": "job_id"}  # primary key column, "id" for the other tables


class Store(Protocol):
    def insert(self, table: str, row: Row) -> Row: ...
    def select(self, table: str, **eq: Any) -> list[Row]: ...
    def update(self, table: str, changes: Row, **eq: Any) -> list[Row]: ...
    def upload(
        self, bucket: str, path: str, data: bytes, content_type: str
    ) -> None: ...
    def download(self, bucket: str, path: str) -> tuple[bytes, str] | None: ...


class MemoryStore:
    def __init__(self) -> None:
        self.tables: dict[str, list[Row]] = {}
        self.files: list[tuple[str, str]] = []
        self.blobs: dict[tuple[str, str], tuple[bytes, str]] = {}

    def insert(self, table: str, row: Row) -> Row:
        now = datetime.now(UTC).isoformat()
        stamp = "updated_at" if table == "jobs" else "created_at"
        full = {KEY.get(table, "id"): str(uuid.uuid4()), stamp: now} | row
        self.tables.setdefault(table, []).append(full)
        return dict(full)

    def select(self, table: str, **eq: Any) -> list[Row]:
        rows = self.tables.get(table, [])
        return [dict(r) for r in rows if all(r.get(k) == v for k, v in eq.items())]

    def update(self, table: str, changes: Row, **eq: Any) -> list[Row]:
        rows = self.tables.get(table, [])
        hit = [r for r in rows if all(r.get(k) == v for k, v in eq.items())]
        for r in hit:
            r.update(changes)
        return [dict(r) for r in hit]

    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        self.files.append((bucket, path))
        self.blobs[(bucket, path)] = (data, content_type)

    def download(self, bucket: str, path: str) -> tuple[bytes, str] | None:
        return self.blobs.get((bucket, path))


class SupabaseStore:
    def __init__(self, url: str, secret: str) -> None:
        # sb_secret_ keys go in the apikey header only.
        self.http = httpx.Client(
            base_url=url.split("/rest/v1")[0], headers={"apikey": secret}, timeout=30
        )

    @classmethod
    def from_env(cls) -> "SupabaseStore":
        load_dotenv()
        url, secret = (
            os.environ.get("SUPABASE_URL"),
            os.environ.get("SUPABASE_SECRET_KEY"),
        )
        if not url or not secret:
            raise RuntimeError("Set SUPABASE_URL and SUPABASE_SECRET_KEY in .env")
        return cls(url, secret)

    def _ok(self, r: httpx.Response) -> Any:
        if r.is_error:  # message only: the response never echoes the key
            raise RuntimeError(f"Supabase {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None

    def insert(self, table: str, row: Row) -> Row:
        r = self.http.post(
            f"/rest/v1/{table}", json=row, headers={"Prefer": "return=representation"}
        )
        return dict(self._ok(r)[0])

    def select(self, table: str, **eq: Any) -> list[Row]:
        params = {k: f"eq.{v}" for k, v in eq.items()}
        return list(self._ok(self.http.get(f"/rest/v1/{table}", params=params)))

    def update(self, table: str, changes: Row, **eq: Any) -> list[Row]:
        params = {k: f"eq.{v}" for k, v in eq.items()}
        r = self.http.patch(
            f"/rest/v1/{table}",
            params=params,
            json=changes,
            headers={"Prefer": "return=representation"},
        )
        return list(self._ok(r))

    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        r = self.http.post(
            f"/storage/v1/object/{bucket}/{path}",
            content=data,
            headers={"Content-Type": content_type, "x-upsert": "true"},
        )
        self._ok(r)

    def download(self, bucket: str, path: str) -> tuple[bytes, str] | None:
        """The file and its content type, or None if it is not there."""
        r = self.http.get(f"/storage/v1/object/{bucket}/{path}")
        if r.status_code in (400, 404):  # Storage answers 400 for a missing object
            return None
        if r.is_error:
            self._ok(r)  # raises with Storage's message
        return r.content, r.headers.get("content-type", "application/octet-stream")
