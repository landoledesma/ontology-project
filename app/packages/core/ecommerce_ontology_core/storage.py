from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Iterable

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient

from ecommerce_ontology_core.models import StorageContainer
from ecommerce_ontology_core.settings import Settings, get_settings

REQUIRED_CONTAINERS: tuple[StorageContainer, ...] = (
    "bronze",
    "silver",
    "gold",
    "evidencia",
)


def _validate_safe_path(path: str) -> str:
    normalized = path.replace("\\", "/").lstrip("/")
    if not normalized or ".." in normalized.split("/"):
        raise ValueError(f"Unsafe storage path: {path!r}")
    lowered = normalized.lower()
    if "expected.json" in lowered:
        raise PermissionError(
            "expected.json is strictly forbidden in StoragePort and agent-accessible containers."
        )
    return normalized


class StoragePort(ABC):
    """Decoupled storage interface: Azurite/Azure Blob Storage or Local FS."""

    @abstractmethod
    def ensure_containers(self) -> None: ...

    @abstractmethod
    def write_bytes(
        self, container: StorageContainer, path: str, data: bytes
    ) -> str: ...

    @abstractmethod
    def read_bytes(self, container: StorageContainer, path: str) -> bytes: ...

    def read_raw(self, path: str) -> bytes:
        """Read a raw artifact from the bronze container."""
        return self.read_bytes("bronze", path)

    @abstractmethod
    def exists(self, container: StorageContainer, path: str) -> bool: ...

    @abstractmethod
    def list_paths(
        self, container: StorageContainer, prefix: str = ""
    ) -> list[str]: ...

    @abstractmethod
    def delete_path(self, container: StorageContainer, path: str) -> None: ...

    def sha256_of(self, container: StorageContainer, path: str) -> str:
        return hashlib.sha256(self.read_bytes(container, path)).hexdigest()

    def materialize_to_local(
        self, container: StorageContainer, path: str, cache_root: Path
    ) -> Path:
        """Ensure an object from storage is present on local disk for DuckDB/RDFLib."""
        safe = _validate_safe_path(path)
        local_path = cache_root / container / safe
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(self.read_bytes(container, safe))
        return local_path

    def materialize_prefix(
        self, container: StorageContainer, prefix: str, cache_root: Path
    ) -> list[Path]:
        paths = self.list_paths(container, prefix=prefix)
        result: list[Path] = []
        for p in paths:
            result.append(self.materialize_to_local(container, p, cache_root))
        return result


class LocalFsStorage(StoragePort):
    def __init__(self, root: Path) -> None:
        self.root = root
        self.ensure_containers()

    def ensure_containers(self) -> None:
        for c in REQUIRED_CONTAINERS:
            (self.root / c).mkdir(parents=True, exist_ok=True)

    def _target(self, container: StorageContainer, path: str) -> Path:
        safe = _validate_safe_path(path)
        return self.root / container / safe

    def write_bytes(
        self, container: StorageContainer, path: str, data: bytes
    ) -> str:
        target = self._target(container, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return f"local://{container}/{_validate_safe_path(path)}"

    def read_bytes(self, container: StorageContainer, path: str) -> bytes:
        target = self._target(container, path)
        if not target.exists():
            raise FileNotFoundError(f"{container}/{path}")
        return target.read_bytes()

    def exists(self, container: StorageContainer, path: str) -> bool:
        return self._target(container, path).exists()

    def list_paths(
        self, container: StorageContainer, prefix: str = ""
    ) -> list[str]:
        base = self.root / container
        if not base.exists():
            return []
        clean_prefix = prefix.replace("\\", "/").lstrip("/")
        results: list[str] = []
        for p in base.rglob("*"):
            if p.is_file():
                rel = p.relative_to(base).as_posix()
                if not clean_prefix or rel.startswith(clean_prefix):
                    results.append(rel)
        return sorted(results)

    def delete_path(self, container: StorageContainer, path: str) -> None:
        target = self._target(container, path)
        if target.exists():
            target.unlink()

    def materialize_to_local(
        self, container: StorageContainer, path: str, cache_root: Path
    ) -> Path:
        return self._target(container, path)


class AzuriteBlobStorage(StoragePort):
    def __init__(self, connection_string: str) -> None:
        self.connection_string = connection_string
        self.client = BlobServiceClient.from_connection_string(connection_string)
        self.ensure_containers()

    def ensure_containers(self) -> None:
        for c in REQUIRED_CONTAINERS:
            try:
                self.client.create_container(c)
            except ResourceExistsError:
                pass

    def write_bytes(
        self, container: StorageContainer, path: str, data: bytes
    ) -> str:
        safe = _validate_safe_path(path)
        blob = self.client.get_blob_client(container=container, blob=safe)
        blob.upload_blob(data, overwrite=True)
        return f"azblob://{container}/{safe}"

    def read_bytes(self, container: StorageContainer, path: str) -> bytes:
        safe = _validate_safe_path(path)
        blob = self.client.get_blob_client(container=container, blob=safe)
        try:
            return blob.download_blob().readall()
        except ResourceNotFoundError as exc:
            raise FileNotFoundError(f"{container}/{safe}") from exc

    def exists(self, container: StorageContainer, path: str) -> bool:
        safe = _validate_safe_path(path)
        blob = self.client.get_blob_client(container=container, blob=safe)
        return blob.exists()

    def list_paths(
        self, container: StorageContainer, prefix: str = ""
    ) -> list[str]:
        clean_prefix = prefix.replace("\\", "/").lstrip("/")
        container_client = self.client.get_container_client(container)
        blobs: Iterable = container_client.list_blobs(
            name_starts_with=clean_prefix or None
        )
        return sorted(b.name for b in blobs)

    def delete_path(self, container: StorageContainer, path: str) -> None:
        safe = _validate_safe_path(path)
        blob = self.client.get_blob_client(container=container, blob=safe)
        try:
            blob.delete_blob()
        except ResourceNotFoundError:
            pass


def get_storage(settings: Settings | None = None) -> StoragePort:
    cfg = settings or get_settings()
    if cfg.storage_backend == "local_fs":
        return LocalFsStorage(cfg.resolve_local_storage())
    return AzuriteBlobStorage(cfg.azure_storage_connection_string)
