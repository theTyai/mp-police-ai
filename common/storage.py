"""Storage for original files.

STORAGE_MODE=s3    -> Neon Object Storage (S3-compatible, path-style), private bucket. Prototype only.
STORAGE_MODE=local -> data/originals on this machine.

Files are stored by SHA-256 so names can never collide or escape the storage area. The database
keeps the reference ("s3://bucket/key" or a local file name); the API only serves a file after
Row-Level Security has confirmed the user may see that document.
"""
import shutil
from pathlib import Path

from . import config

_client = None


def _s3():
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        if not (config.AWS_ENDPOINT_URL_S3 and config.AWS_ACCESS_KEY_ID and config.AWS_SECRET_ACCESS_KEY):
            raise RuntimeError("STORAGE_MODE=s3 needs AWS_ENDPOINT_URL_S3, AWS_ACCESS_KEY_ID and "
                               "AWS_SECRET_ACCESS_KEY in .env")
        if config.AWS_ACCESS_KEY_ID.startswith("<") or config.AWS_SECRET_ACCESS_KEY.startswith("<"):
            raise RuntimeError("Replace the <nak_live_...> / <nsk_live_...> placeholders in .env with your "
                               "Neon storage credential")
        _client = boto3.client(
            "s3",
            endpoint_url=config.AWS_ENDPOINT_URL_S3,
            region_name=config.AWS_REGION,
            aws_access_key_id=config.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=config.AWS_SECRET_ACCESS_KEY,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                          retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=15, read_timeout=60),
        )
    return _client


def ensure_ready() -> str:
    """Create the bucket if needed (S3) or the folder (local). Returns a short status line."""
    if config.STORAGE_MODE == "local":
        config.ORIGINALS_DIR.mkdir(parents=True, exist_ok=True)
        return f"local folder {config.ORIGINALS_DIR}"
    from botocore.exceptions import ClientError
    s3 = _s3()
    try:
        s3.head_bucket(Bucket=config.S3_BUCKET)
        return f"bucket '{config.S3_BUCKET}' exists"
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code not in ("404", "NoSuchBucket", "NotFound"):
            raise
    s3.create_bucket(Bucket=config.S3_BUCKET)
    return f"bucket '{config.S3_BUCKET}' created"


def save(path: Path, sha256: str) -> str:
    """Store an original file; returns the reference saved in documents.storage_path."""
    name = f"{sha256}{path.suffix.lower()}"
    if config.STORAGE_MODE == "local":
        config.ORIGINALS_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, config.ORIGINALS_DIR / name)
        return name
    key = f"originals/{name}"
    _s3().upload_file(str(path), config.S3_BUCKET, key,
                      ExtraArgs={"Metadata": {"sha256": sha256, "original-name": path.name.encode("ascii", "replace").decode()}})
    return f"s3://{config.S3_BUCKET}/{key}"


def read(reference: str) -> bytes | None:
    """Return file bytes for a stored reference, or None if missing."""
    if reference.startswith("s3://"):
        bucket, _, key = reference[len("s3://"):].partition("/")
        if bucket != config.S3_BUCKET or not key.startswith("originals/") or ".." in key:
            return None
        from botocore.exceptions import ClientError
        try:
            return _s3().get_object(Bucket=bucket, Key=key)["Body"].read()
        except ClientError:
            return None
    base = config.ORIGINALS_DIR.resolve()
    path = (base / Path(reference).name).resolve()
    if base not in path.parents or not path.exists():
        return None
    return path.read_bytes()


def usage() -> dict:
    """Object count and total size, for the resource report."""
    if config.STORAGE_MODE == "local":
        files = list(config.ORIGINALS_DIR.glob("*")) if config.ORIGINALS_DIR.exists() else []
        return {"location": config.STORAGE_LOCATION, "objects": len(files),
                "mb": round(sum(f.stat().st_size for f in files) / 2**20, 2)}
    count, total = 0, 0
    for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=config.S3_BUCKET, Prefix="originals/"):
        for obj in page.get("Contents", []):
            count += 1
            total += obj["Size"]
    return {"location": config.STORAGE_LOCATION, "objects": count, "mb": round(total / 2**20, 2)}
