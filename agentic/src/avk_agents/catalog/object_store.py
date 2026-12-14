"""S3-compatible object storage under the run store (WP22; plan sections 2.4, 6.1 and 12).

`AVK_AGENTS_OBJECT_STORE_URL` (`s3://bucket/prefix`) moves the stored results, the derived
artefacts and the run specs into one bucket; unset, they stay the workspace folders and nothing
here is imported. Under the prefix, keys follow the workspace layout:

    runstore/runs/<run_id>/...           a stored run; run_ref.json is its commit marker
    runstore/artefacts/<sha256>/<name>   captured run inputs (content-addressed)
    artefacts/<artefact_id>/...          derived artefacts; artefact.json is the marker
    run-specs/<run_id>/run.json          materialised run files

Stored results are the audit trail, so every write is a create-only put (`If-None-Match: *`)
and an object, once written, never changes. `put_once` treats an existing object with the same
SHA-256 as success (a retried or concurrent identical write) and refuses any other content
loudly. In production the bucket also has versioning and object lock (operations.md), so not
even a credential holder can replace what was stored.

The endpoint and credentials come from the usual S3 variables, which obstore reads itself
(`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION`,
`AWS_ENDPOINT_URL`, web identity or instance credentials); `AVK_AGENTS_OBJECT_STORE_ENDPOINT`
overrides the endpoint. Credentials are never logged, traced or rendered: `describe` shows them
as set or not set. obstore is imported inside functions (the `objectstore` extra).
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from obstore.store import ClientConfig, ObjectStore, S3Config

    from avk_agents.config import Settings

RUNS = "runstore/runs"
INPUTS = "runstore/artefacts"  # captured run inputs, as `RunStore.capture` lays them out
ARTEFACTS = "artefacts"
SPECS = "run-specs"
CHUNK = 1 << 20
SCHEMES = ("s3", "s3a")
_RUN_ID = re.compile(r"^run_[0-9a-f]{16}$")


class ObjectStoreError(OSError):
    """The bucket could not be reached or refused a request (an I/O failure)."""


class ObjectConflict(ObjectStoreError):
    """A create-only write met an object holding other content: stored objects never change."""


def is_run_id(text: str) -> bool:
    return bool(_RUN_ID.match(text))


def safe_relative(path: str) -> str:
    """A stored file's relative path, refused when it could leave its run folder."""
    pure = PurePosixPath(path)
    if (
        not path
        or pure.is_absolute()
        or "\\" in path
        or ":" in path
        or any(part in ("", ".", "..") for part in path.split("/"))
    ):
        raise ObjectStoreError(f"not a safe relative path: {path!r}")
    return pure.as_posix()


def sha256_of(data: bytes | Path) -> str:
    digest = hashlib.sha256()
    if isinstance(data, bytes):
        digest.update(data)
    else:
        with data.open("rb") as handle:
            while chunk := handle.read(CHUNK):
                digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _errors(action: str, key: str) -> Iterator[None]:
    from obstore.exceptions import BaseError

    try:
        yield
    except FileNotFoundError:
        raise
    except (BaseError, OSError) as error:
        # The message names the key and the error class only: obstore's text can carry the
        # request URL, never a credential, but the class is all an operator needs here.
        raise ObjectStoreError(f"{action} {key}: {type(error).__name__}") from error


class Bucket:
    """Create-only writes, reads and listings in one bucket (and prefix) of an object store."""

    def __init__(self, store: ObjectStore, description: str) -> None:
        self.store = store
        self.description = description

    def __repr__(self) -> str:
        return f"Bucket({self.description})"

    def create(self, key: str, data: bytes | Path) -> bool:
        """Write `key` unless an object is there (`If-None-Match: *`); True if this call did."""
        import obstore
        from obstore.exceptions import AlreadyExistsError, PreconditionError

        with _errors("cannot write", key):
            try:
                obstore.put(self.store, key, data, mode="create", use_multipart=False)
            except (AlreadyExistsError, PreconditionError):
                return False
        return True

    def read(self, key: str) -> bytes | None:
        """The object's bytes, or None when there is no object."""
        import obstore

        with _errors("cannot read", key):
            try:
                return bytes(obstore.get(self.store, key).bytes())
            except FileNotFoundError:
                return None

    def download(self, key: str, target: Path) -> str | None:
        """Stream the object into `target`; its SHA-256, or None when there is no object."""
        import obstore

        digest = hashlib.sha256()
        target.parent.mkdir(parents=True, exist_ok=True)
        with _errors("cannot read", key):
            try:
                result = obstore.get(self.store, key)
            except FileNotFoundError:
                return None
            with target.open("wb") as handle:
                for chunk in result.stream(min_chunk_size=CHUNK):
                    piece = bytes(chunk)
                    digest.update(piece)
                    handle.write(piece)
        return digest.hexdigest()

    def digest(self, key: str) -> str | None:
        """The SHA-256 of the object's content, read through; None when there is no object."""
        import obstore

        digest = hashlib.sha256()
        with _errors("cannot read", key):
            try:
                result = obstore.get(self.store, key)
            except FileNotFoundError:
                return None
            for chunk in result.stream(min_chunk_size=CHUNK):
                digest.update(bytes(chunk))
        return digest.hexdigest()

    def exists(self, key: str) -> bool:
        import obstore

        with _errors("cannot look up", key):
            try:
                obstore.head(self.store, key)
            except FileNotFoundError:
                return False
        return True

    def keys(self, prefix: str) -> list[str]:
        """Every key under `prefix/`, sorted."""
        import obstore

        with _errors("cannot list", prefix):
            return sorted(
                str(meta["path"])
                for chunk in obstore.list(self.store, prefix.rstrip("/") + "/")
                for meta in chunk
            )

    def folders(self, prefix: str) -> list[str]:
        """The names of the folders directly under `prefix/`, sorted."""
        import obstore

        with _errors("cannot list", prefix):
            listed = obstore.list_with_delimiter(self.store, prefix.rstrip("/") + "/")
        return sorted(name.rstrip("/").rsplit("/", 1)[-1] for name in listed["common_prefixes"])


def put_once(bucket: Bucket, key: str, data: bytes | Path) -> Literal["created", "unchanged"]:
    """Create `key` holding `data`; an existing object must hold exactly the same bytes."""
    for _ in range(2):
        if bucket.create(key, data):
            return "created"
        existing = bucket.digest(key)
        if existing is None:
            continue  # removed between the two calls (an administrator's delete): try again
        mine = sha256_of(data)
        if existing == mine:
            return "unchanged"
        raise ObjectConflict(
            f"{key} is already stored with other content (sha256 {existing[:12]}, not "
            f"{mine[:12]}); stored objects never change"
        )
    raise ObjectStoreError(f"cannot write {key}: it disappeared twice while being written")


def put_addressed(bucket: Bucket, key: str, path: Path) -> None:
    """Store a content-addressed file (its digest is in `key`): present already means stored.

    Every writer checks the digest before it creates the key, and `runstore verify` re-hashes
    the object, so a look-up spares re-reading a large input on every ingest."""
    if not bucket.exists(key):
        bucket.create(key, path)


# Settings ------------------------------------------------------------------------------------


def _credentials_set() -> bool:
    return bool(os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SECRET_ACCESS_KEY"))


def _endpoint(settings: Settings) -> str | None:
    return (
        settings.object_store_endpoint
        or os.environ.get("AWS_ENDPOINT_URL_S3")
        or os.environ.get("AWS_ENDPOINT_URL")
        or None
    )


def _without_userinfo(url: str) -> str:
    parts = urlsplit(url)
    if parts.username is None and parts.password is None:
        return url
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def location(url: str) -> tuple[str, str]:
    """(bucket, prefix) of an `s3://bucket/prefix` URL."""
    parts = urlsplit(url)
    if parts.scheme not in SCHEMES or not parts.hostname:
        raise ValueError("AVK_AGENTS_OBJECT_STORE_URL must look like s3://bucket/prefix")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("AVK_AGENTS_OBJECT_STORE_URL names a bucket and a prefix only")
    return parts.hostname, parts.path.strip("/")


def describe(settings: Settings) -> str:
    """The bucket, endpoint and whether credentials are set, for logs and command output."""
    url = settings.object_store_url
    if not url:
        return "not set (runs stay in the workspace)"
    bucket, prefix = location(url)
    endpoint = _endpoint(settings)
    where = f"s3://{bucket}/{prefix}".rstrip("/")
    via = f" at {_without_userinfo(endpoint)}" if endpoint else ""
    return f"{where}{via} (credentials {'set' if _credentials_set() else 'not set'})"


_BUCKETS: dict[tuple[str, str | None], Bucket] = {}
_LOCK = threading.Lock()


def open_bucket(settings: Settings) -> Bucket | None:
    """The configured bucket (one client per process and location), or None when unset."""
    url = settings.object_store_url
    if not url:
        return None
    endpoint = _endpoint(settings)
    key = (url, endpoint)
    with _LOCK:
        found = _BUCKETS.get(key)
        if found is None:
            found = _BUCKETS[key] = _s3_bucket(url, endpoint, describe(settings))
        return found


def _s3_bucket(url: str, endpoint: str | None, description: str) -> Bucket:
    from obstore.store import S3Store  # its config types exist for type checking only

    bucket, prefix = location(url)
    config: S3Config = {}
    if endpoint:
        config["endpoint"] = endpoint
    if not os.environ.get("AWS_CHECKSUM_ALGORITHM"):
        # Every upload carries its SHA-256: the server checks the body, and a bucket with
        # object lock and default retention requires a checksum on each put.
        config["checksum_algorithm"] = "sha256"
    if not (os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")):
        config["region"] = "us-east-1"
    options: ClientConfig = {}
    if endpoint and endpoint.startswith("http://"):
        options["allow_http"] = True
    store = S3Store(bucket, prefix=prefix or None, config=config, client_options=options)
    return Bucket(store, description)


def memory_bucket(name: str = "memory") -> Bucket:
    """An in-process bucket with the same create-only semantics (tests and dry runs)."""
    from obstore.store import MemoryStore

    return Bucket(MemoryStore(), f"memory://{name}-{uuid.uuid4().hex[:8]}")
