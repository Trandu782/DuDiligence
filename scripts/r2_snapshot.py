"""Operator and CI CLI for Cloudflare R2 SQLite snapshots and Supabase export.

Commands:
    python scripts/r2_snapshot.py export-from-pg --pg-url <url> --out <path.db>
    python scripts/r2_snapshot.py pull --out <path.db> [--allow-missing]
    python scripts/r2_snapshot.py push <path.db> [--promote] [--compression zstd|gzip] [--keep 30]
    python scripts/r2_snapshot.py list
    python scripts/r2_snapshot.py rollback --version <version>
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import zstandard as zstd
from alembic.config import Config as AlembicConfig
from sqlalchemy import Engine, func, select, text

from alembic import command as alembic_command

ROOT = Path(__file__).resolve().parents[1]
for _pkg in (ROOT / "packages" / "core", ROOT / "packages" / "data"):
    if str(_pkg) not in sys.path:
        sys.path.insert(0, str(_pkg))

from data.db.base import create_engine_for  # noqa: E402
from data.db.models import Base  # noqa: E402
from data.db.r2_client import R2Client, R2NotFoundError  # noqa: E402
from data.db.r2_snapshot import SnapshotError, SnapshotManifest, _StreamDecompressor  # noqa: E402
from data.settings import get_settings  # noqa: E402

_ALEMBIC_INI = ROOT / "packages" / "data" / "alembic.ini"
_SNAPSHOTS_PREFIX = "snapshots/"
_WARN_UNCOMPRESSED_BYTES = 450 * 1024 * 1024
_SQLITE_HEADER = b"SQLite format 3\x00"


class ExportVerificationError(RuntimeError):
    """Raised when a Postgres-to-SQLite export fails integrity or parity checks."""


def _run_alembic_upgrade(sqlite_path: Path) -> None:
    """Apply every Alembic revision to a fresh SQLite file."""
    target_url = f"sqlite:///{sqlite_path.as_posix()}"
    prev_db_url = os.environ.get("DATABASE_URL")
    prev_vnopt_db_url = os.environ.get("VNOPT_DATABASE_URL")
    os.environ["DATABASE_URL"] = target_url
    os.environ.pop("VNOPT_DATABASE_URL", None)
    get_settings.cache_clear()
    try:
        cfg = AlembicConfig(str(_ALEMBIC_INI))
        cfg.set_main_option("script_location", str(ROOT / "packages" / "data" / "alembic"))
        alembic_command.upgrade(cfg, "head")
    finally:
        if prev_db_url is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = prev_db_url
        if prev_vnopt_db_url is not None:
            os.environ["VNOPT_DATABASE_URL"] = prev_vnopt_db_url
        get_settings.cache_clear()


def _verify_row_counts(src_engine: Engine, dst_engine: Engine) -> dict[str, int]:
    """Compare exact per-table row counts between source and destination."""
    counts: dict[str, int] = {}
    with src_engine.connect() as src_conn, dst_engine.connect() as dst_conn:
        for table in Base.metadata.sorted_tables:
            src_count = int(src_conn.execute(select(func.count()).select_from(table)).scalar() or 0)
            dst_count = int(dst_conn.execute(select(func.count()).select_from(table)).scalar() or 0)
            if src_count != dst_count:
                raise ExportVerificationError(
                    f"Row count mismatch on {table.name}: source={src_count}, sqlite={dst_count}"
                )
            counts[table.name] = dst_count
    return counts


def _check_sqlite_integrity(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()
        if not result or str(result[0]).lower() != "ok":
            raise ExportVerificationError(f"PRAGMA integrity_check failed: {result}")
        fk_violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_violations:
            raise ExportVerificationError(f"PRAGMA foreign_key_check failed: {fk_violations[:5]}")
    finally:
        conn.close()


def export_database_to_sqlite(
    *,
    source_url: str,
    out_path: Path,
    batch_size: int = 5000,
) -> dict[str, int]:
    """Export all ORM tables from ``source_url`` into a verified Alembic-migrated SQLite DB."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = out_path.with_suffix(f"{out_path.suffix}.part")
    part_path.unlink(missing_ok=True)

    _run_alembic_upgrade(part_path)

    src_engine = create_engine_for(source_url)
    dst_engine = create_engine_for(f"sqlite:///{part_path.as_posix()}")
    try:
        with src_engine.connect() as src_conn, dst_engine.begin() as dst_conn:
            dst_conn.execute(text("PRAGMA foreign_keys = OFF"))
            for table in Base.metadata.sorted_tables:
                stream = src_conn.execution_options(stream_results=True).execute(select(table))
                copied = 0
                for partition in stream.mappings().partitions(batch_size):
                    rows = [dict(row) for row in partition]
                    if not rows:
                        continue
                    dst_conn.execute(table.insert(), rows)
                    copied += len(rows)
                print(f"  exported {table.name:<24} {copied} rows", flush=True)
            dst_conn.execute(text("PRAGMA foreign_keys = ON"))

        counts = _verify_row_counts(src_engine, dst_engine)
    finally:
        src_engine.dispose()
        dst_engine.dispose()

    _check_sqlite_integrity(part_path)
    os.replace(part_path, out_path)
    return counts


def _r2_client_from_settings() -> R2Client:
    settings = get_settings()
    if not settings.r2_configured:
        raise RuntimeError(
            "R2 credentials are missing; set R2_ACCOUNT_ID, R2_BUCKET, "
            "R2_ACCESS_KEY_ID, and R2_SECRET_ACCESS_KEY."
        )
    return R2Client(
        endpoint_url=settings.resolved_r2_endpoint_url,
        bucket=settings.r2_bucket,
        access_key_id=settings.r2_access_key_id,
        secret_access_key=settings.r2_secret_access_key,
        timeout_seconds=120.0,
    )


def _detect_data_as_of(db_path: Path) -> date | None:
    conn = sqlite3.connect(db_path)
    try:
        for query in (
            "SELECT MAX(date) FROM v2_daily_prices",
            "SELECT MAX(data_as_of) FROM v2_ticker_master",
        ):
            try:
                val = conn.execute(query).fetchone()
                if val and val[0]:
                    return date.fromisoformat(str(val[0])[:10])
            except sqlite3.Error:
                continue
        return None
    finally:
        conn.close()


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def _compress_snapshot(src_db: Path, dst_archive: Path, compression: str) -> None:
    if compression == "zstd":
        cctx = zstd.ZstdCompressor(level=6)
        with src_db.open("rb") as fin, dst_archive.open("wb") as fout:
            cctx.copy_stream(fin, fout)
        return
    if compression == "gzip":
        with src_db.open("rb") as fin, gzip.open(dst_archive, "wb", compresslevel=6) as fout:
            shutil.copyfileobj(fin, fout, length=1024 * 1024)
        return
    raise ValueError(f"Unsupported compression {compression!r}")


def _sidecar_manifest_key(version: str) -> str:
    return f"{_SNAPSHOTS_PREFIX}vnopt-{version}.manifest.json"


def _cmd_export_from_pg(args: argparse.Namespace) -> int:
    out_path = Path(args.out).resolve()
    print(f"Exporting Postgres -> {out_path} ...", flush=True)
    counts = export_database_to_sqlite(
        source_url=args.pg_url,
        out_path=out_path,
        batch_size=args.batch_size,
    )
    total = sum(counts.values())
    print(f"Verified export complete: {len(counts)} tables, {total} total rows.")
    return 0


def _cmd_pull(args: argparse.Namespace) -> int:
    settings = get_settings()
    out_path = Path(args.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = out_path.with_suffix(f"{out_path.suffix}.part")
    part_path.unlink(missing_ok=True)

    with _r2_client_from_settings() as client:
        try:
            raw_manifest, _ = client.get_json(settings.r2_manifest_key)
        except R2NotFoundError:
            if args.allow_missing:
                print(
                    f"No {settings.r2_manifest_key} in bucket yet (--allow-missing); "
                    "starting from fresh schema."
                )
                return 0
            raise
        if raw_manifest is None:
            raise SnapshotError("Manifest fetch returned empty response")
        manifest = SnapshotManifest.from_dict(raw_manifest)
        print(f"Pulling R2 snapshot {manifest.version} ({manifest.key}) ...", flush=True)

        decoder = _StreamDecompressor(manifest.compression)
        hasher = hashlib.sha256()
        header = bytearray()
        with client.stream_download(manifest.key) as resp, part_path.open("wb") as fout:
            for chunk in resp.iter_bytes(chunk_size=65536):
                plain = decoder.decompress(chunk)
                if plain:
                    if len(header) < len(_SQLITE_HEADER):
                        need = len(_SQLITE_HEADER) - len(header)
                        header.extend(plain[:need])
                    hasher.update(plain)
                    fout.write(plain)
            tail = decoder.flush()
            if tail:
                if len(header) < len(_SQLITE_HEADER):
                    need = len(_SQLITE_HEADER) - len(header)
                    header.extend(tail[:need])
                hasher.update(tail)
                fout.write(tail)

        digest = hasher.hexdigest().lower()
        if digest != manifest.sha256.lower():
            part_path.unlink(missing_ok=True)
            raise SnapshotError(
                f"SHA-256 mismatch on pulled snapshot: expected {manifest.sha256}, got {digest}"
            )
        if bytes(header[: len(_SQLITE_HEADER)]) != _SQLITE_HEADER:
            part_path.unlink(missing_ok=True)
            raise SnapshotError("Pulled snapshot is not a valid SQLite 3 file")

    _check_sqlite_integrity(part_path)
    os.replace(part_path, out_path)
    print(f"Pulled {manifest.version} -> {out_path} ({out_path.stat().st_size} bytes)")
    return 0


def _cmd_push(args: argparse.Namespace) -> int:
    settings = get_settings()
    db_path = Path(args.db_path).resolve()
    if not db_path.exists():
        print(f"Database file not found: {db_path}", file=sys.stderr)
        return 2

    # Switch journal_mode=DELETE, verify integrity, and VACUUM for minimal snapshot size.
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("VACUUM")
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if not integrity or str(integrity[0]).lower() != "ok":
            raise ExportVerificationError(f"PRAGMA integrity_check failed: {integrity}")
    finally:
        conn.close()

    uncompressed_bytes = db_path.stat().st_size
    if uncompressed_bytes > _WARN_UNCOMPRESSED_BYTES:
        mb = uncompressed_bytes / (1024 * 1024)
        print(
            f"WARNING: uncompressed DB is {mb:.1f} MB (approaching Vercel 512 MB /tmp ceiling)!",
            file=sys.stderr,
        )

    sha256 = _sha256_file(db_path)
    data_as_of = _detect_data_as_of(db_path)
    now_utc = datetime.now(UTC)
    version = now_utc.strftime("%Y%m%dT%H%M%SZ")
    ext = "zst" if args.compression == "zstd" else "gz"
    key = f"{_SNAPSHOTS_PREFIX}vnopt-{version}.db.{ext}"
    content_type = "application/zstd" if args.compression == "zstd" else "application/gzip"

    with tempfile.TemporaryDirectory() as tmp_dir:
        archive_path = Path(tmp_dir) / f"vnopt-{version}.db.{ext}"
        _compress_snapshot(db_path, archive_path, args.compression)
        compressed_bytes = archive_path.stat().st_size

        manifest = SnapshotManifest(
            version=version,
            key=key,
            sha256=sha256,
            compression=args.compression,
            data_as_of=data_as_of,
            uncompressed_bytes=uncompressed_bytes,
            compressed_bytes=compressed_bytes,
            created_at=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

        with _r2_client_from_settings() as client:
            print(
                f"Uploading {key} ({compressed_bytes} bytes compressed, "
                f"{uncompressed_bytes} bytes raw) ...",
                flush=True,
            )
            client.put_file(key, archive_path, content_type=content_type)
            client.put_json(_sidecar_manifest_key(version), manifest.to_dict())
            if args.promote:
                client.put_json(settings.r2_manifest_key, manifest.to_dict())
                print(f"Promoted {settings.r2_manifest_key} -> {version}")

            if args.keep is not None and args.keep > 0:
                _prune_old_snapshots(client, keep=args.keep, preserve_key=key)

    return 0


def _prune_old_snapshots(client: R2Client, *, keep: int, preserve_key: str) -> None:
    objects = client.list_objects(_SNAPSHOTS_PREFIX)
    archives = sorted(
        (obj for obj in objects if obj.key.endswith((".db.zst", ".db.gz"))),
        key=lambda obj: obj.key,
        reverse=True,
    )
    for stale in archives[keep:]:
        if stale.key == preserve_key:
            continue
        client.delete_object(stale.key)
        # Also remove sidecar manifest if present
        stem = stale.key.rsplit(".db.", 1)[0]
        client.delete_object(f"{stem}.manifest.json")
        print(f"Pruned old snapshot {stale.key}")


def _cmd_list(_args: argparse.Namespace) -> int:
    settings = get_settings()
    with _r2_client_from_settings() as client:
        active_version: str | None = None
        try:
            raw, _ = client.get_json(settings.r2_manifest_key)
            if raw:
                active_version = str(raw.get("version") or "")
        except R2NotFoundError:
            pass
        objects = client.list_objects(_SNAPSHOTS_PREFIX)
        archives = sorted(
            (obj for obj in objects if obj.key.endswith((".db.zst", ".db.gz"))),
            key=lambda obj: obj.key,
            reverse=True,
        )
        print(f"Active manifest ({settings.r2_manifest_key}): {active_version or '(none)'}")
        for obj in archives:
            ver = obj.key.removeprefix(f"{_SNAPSHOTS_PREFIX}vnopt-").rsplit(".db.", 1)[0]
            marker = "*" if ver == active_version else " "
            mb = obj.size / (1024 * 1024)
            print(f" {marker} {ver:<18} {mb:6.2f} MB  {obj.key}")
    return 0


def _cmd_rollback(args: argparse.Namespace) -> int:
    settings = get_settings()
    version = args.version.strip()
    with _r2_client_from_settings() as client:
        raw, _ = client.get_json(_sidecar_manifest_key(version))
        if raw is None:
            raise SnapshotError(f"Snapshot sidecar manifest missing for version {version!r}")
        manifest = SnapshotManifest.from_dict(raw)
        client.put_json(settings.r2_manifest_key, manifest.to_dict())
        print(f"Rolled back {settings.r2_manifest_key} -> {manifest.version} ({manifest.key})")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Cloudflare R2 SQLite snapshot manager")
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export-from-pg", help="One-time export from Postgres to SQLite")
    exp.add_argument("--pg-url", required=True, help="PostgreSQL SQLAlchemy URL (session pooler)")
    exp.add_argument("--out", required=True, help="Output SQLite file path")
    exp.add_argument("--batch-size", type=int, default=5000, help="Streaming batch size")

    pull = sub.add_parser("pull", help="Pull latest snapshot from R2 to a local SQLite file")
    pull.add_argument("--out", required=True, help="Output SQLite file path")
    pull.add_argument(
        "--allow-missing",
        action="store_true",
        help="Exit 0 when manifest.json does not exist yet (initial bootstrap)",
    )

    push = sub.add_parser("push", help="Verify, VACUUM, compress, and upload SQLite snapshot")
    push.add_argument("db_path", help="Local SQLite file to snapshot")
    push.add_argument("--promote", action="store_true", help="Atomically update manifest.json")
    push.add_argument("--compression", choices=("zstd", "gzip"), default="zstd")
    push.add_argument(
        "--keep",
        type=int,
        default=30,
        help="Retain the newest N snapshots in R2 (0 = keep all)",
    )

    sub.add_parser("list", help="List available snapshots in R2")

    rb = sub.add_parser("rollback", help="Repoint manifest.json to a prior snapshot version")
    rb.add_argument("--version", required=True, help="Snapshot version timestamp to activate")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    if args.command == "export-from-pg":
        return _cmd_export_from_pg(args)
    if args.command == "pull":
        return _cmd_pull(args)
    if args.command == "push":
        return _cmd_push(args)
    if args.command == "list":
        return _cmd_list(args)
    if args.command == "rollback":
        return _cmd_rollback(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
