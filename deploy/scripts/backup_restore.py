"""FinBox PostgreSQL + SeaweedFS S3 自动加密备份与灾备恢复工具（AES-256-GCM）。

特性：
- 使用 PBKDF2-HMAC-SHA256（600,000 次迭代）+ AES-256-GCM 认证加密；
- 同时生成 `.sha256` 校验清单，支持 `verify` 离线完整性与可解密性演练；
- 支持本机 `pg_dump`/`psql` 或 Docker 容器（`--pg-container`）两种执行方式；
- 恢复模式强制要求 `--confirm` 防止误覆盖生产库。
"""

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import time
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC_HEADER = b"FBXBK1"
SALT_LEN = 16
NONCE_LEN = 12
PBKDF2_ITERS = 600_000


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_bytes(plaintext: bytes, passphrase: str) -> bytes:
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(passphrase, salt)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, MAGIC_HEADER)
    return MAGIC_HEADER + salt + nonce + ciphertext


def decrypt_bytes(blob: bytes, passphrase: str) -> bytes:
    min_len = len(MAGIC_HEADER) + SALT_LEN + NONCE_LEN + 16
    if len(blob) < min_len or not blob.startswith(MAGIC_HEADER):
        raise ValueError("备份文件格式无效或魔数不匹配")
    offset = len(MAGIC_HEADER)
    salt = blob[offset : offset + SALT_LEN]
    nonce = blob[offset + SALT_LEN : offset + SALT_LEN + NONCE_LEN]
    ciphertext = blob[offset + SALT_LEN + NONCE_LEN :]
    key = _derive_key(passphrase, salt)
    return AESGCM(key).decrypt(nonce, ciphertext, MAGIC_HEADER)


def _parse_pg_url(db_url: str) -> dict[str, str]:
    normalized = db_url.replace("postgresql+asyncpg://", "postgresql://")
    u = urlparse(normalized)
    return {
        "host": u.hostname or "127.0.0.1",
        "port": str(u.port or 5432),
        "user": unquote(u.username) if u.username else "finbox",
        "password": unquote(u.password) if u.password else "",
        "db": (u.path or "/finbox").lstrip("/"),
    }


def _dump_postgres(*, pg_cfg: dict[str, str], pg_container: str | None) -> bytes:
    env = os.environ.copy()
    env["PGPASSWORD"] = pg_cfg["password"]
    if pg_container:
        cmd = [
            "docker",
            "exec",
            "-e",
            "PGPASSWORD",
            pg_container,
            "pg_dump",
            "-U",
            pg_cfg["user"],
            "-d",
            pg_cfg["db"],
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-acl",
        ]
        res = subprocess.run(cmd, check=True, capture_output=True, env=env)
        return res.stdout

    if not shutil.which("pg_dump"):
        raise RuntimeError("未找到 pg_dump 命令，请安装 postgresql-client 或指定 --pg-container")
    cmd = [
        "pg_dump",
        "-h",
        pg_cfg["host"],
        "-p",
        pg_cfg["port"],
        "-U",
        pg_cfg["user"],
        "-d",
        pg_cfg["db"],
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-acl",
    ]
    res = subprocess.run(cmd, check=True, capture_output=True, env=env)
    return res.stdout


def _restore_postgres(*, sql_bytes: bytes, pg_cfg: dict[str, str], pg_container: str | None) -> None:
    env = os.environ.copy()
    env["PGPASSWORD"] = pg_cfg["password"]
    if pg_container:
        cmd = [
            "docker",
            "exec",
            "-i",
            "-e",
            "PGPASSWORD",
            pg_container,
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            pg_cfg["user"],
            "-d",
            pg_cfg["db"],
        ]
        subprocess.run(cmd, input=sql_bytes, check=True, capture_output=True, env=env)
        return

    if not shutil.which("psql"):
        raise RuntimeError("未找到 psql 命令，请安装 postgresql-client 或指定 --pg-container")
    cmd = [
        "psql",
        "-v",
        "ON_ERROR_STOP=1",
        "-h",
        pg_cfg["host"],
        "-p",
        pg_cfg["port"],
        "-U",
        pg_cfg["user"],
        "-d",
        pg_cfg["db"],
    ]
    subprocess.run(cmd, input=sql_bytes, check=True, capture_output=True, env=env)


def _export_s3_objects(endpoint: str, bucket: str) -> list[tuple[str, bytes]]:
    base = endpoint.rstrip("/")
    collected: list[tuple[str, bytes]] = []
    continuation_token: str | None = None
    with httpx.Client(timeout=20.0) as client:
        while True:
            list_url = f"{base}/{quote(bucket, safe='')}?list-type=2"
            if continuation_token:
                list_url += f"&continuation-token={quote(continuation_token, safe='')}"
            resp = client.get(list_url)
            if resp.status_code == 404:
                return []
            if resp.status_code >= 300:
                raise RuntimeError(f"S3 列举失败（HTTP {resp.status_code}）")
            root = ET.fromstring(resp.content)
            keys = [el.text for el in root.findall(".//{*}Key") if el.text]
            for key in keys:
                obj_url = f"{base}/{quote(bucket, safe='')}/{quote(key.lstrip('/'), safe='/')}"
                obj_resp = client.get(obj_url)
                if obj_resp.status_code == 200:
                    collected.append((key, obj_resp.content))
            is_truncated_el = root.find(".//{*}IsTruncated")
            next_token_el = root.find(".//{*}NextContinuationToken")
            if (
                is_truncated_el is not None
                and (is_truncated_el.text or "").strip().lower() == "true"
                and next_token_el is not None
                and (next_token_el.text or "").strip()
            ):
                continuation_token = next_token_el.text.strip()
            else:
                break
    return collected


def _restore_s3_objects(endpoint: str, bucket: str, objects: list[tuple[str, bytes]]) -> None:
    if not objects:
        return
    base = endpoint.rstrip("/")
    with httpx.Client(timeout=20.0) as client:
        for key, data in objects:
            obj_url = f"{base}/{quote(bucket, safe='')}/{quote(key.lstrip('/'), safe='/')}"
            resp = client.put(obj_url, content=data)
            if resp.status_code >= 300:
                raise RuntimeError(f"S3 恢复对象 {key} 失败（HTTP {resp.status_code}）")


def _cleanup_old_backups(out_dir: Path, retain_days: int) -> int:
    cutoff = time.time() - retain_days * 86400
    removed = 0
    for f in out_dir.glob("finbox_backup_*.enc"):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)
            Path(f"{f}.sha256").unlink(missing_ok=True)
            removed += 1
    return removed


def cmd_backup(args: argparse.Namespace) -> int:
    pg_cfg = _parse_pg_url(args.database_url)
    sql_bytes = _dump_postgres(pg_cfg=pg_cfg, pg_container=args.pg_container)
    s3_objects: list[tuple[str, bytes]] = []
    if not args.skip_s3 and args.s3_endpoint:
        s3_objects = _export_s3_objects(args.s3_endpoint, args.s3_bucket)

    now = datetime.now(UTC)
    meta = {
        "created_at": now.isoformat(),
        "database": pg_cfg["db"],
        "s3_bucket": args.s3_bucket if not args.skip_s3 else None,
        "s3_object_count": len(s3_objects),
        "db_sql_bytes": len(sql_bytes),
    }

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
        meta_bytes = json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
        mi = tarfile.TarInfo("meta.json")
        mi.size = len(meta_bytes)
        tf.addfile(mi, io.BytesIO(meta_bytes))

        di = tarfile.TarInfo("db.sql")
        di.size = len(sql_bytes)
        tf.addfile(di, io.BytesIO(sql_bytes))

        for key, data in s3_objects:
            si = tarfile.TarInfo(f"s3/{key.lstrip('/')}")
            si.size = len(data)
            tf.addfile(si, io.BytesIO(data))

    plain_bytes = tar_buf.getvalue()
    enc_bytes = encrypt_bytes(plain_bytes, args.passphrase)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    ts = now.strftime("%Y%m%dT%H%M%SZ")
    out_file = args.out_dir / f"finbox_backup_{pg_cfg['db']}_{ts}.enc"
    out_file.write_bytes(enc_bytes)

    manifest = {
        "file": out_file.name,
        "created_at": now.isoformat(),
        "database": pg_cfg["db"],
        "ciphertext_sha256": hashlib.sha256(enc_bytes).hexdigest(),
        "plaintext_sha256": hashlib.sha256(plain_bytes).hexdigest(),
        "ciphertext_bytes": len(enc_bytes),
        "s3_object_count": len(s3_objects),
    }
    sha_file = Path(f"{out_file}.sha256")
    sha_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"加密备份完成：{out_file}（{len(enc_bytes)} 字节，S3 对象 {len(s3_objects)} 个）")
    print(f"校验清单：{sha_file}")
    if args.retain_days and args.retain_days > 0:
        deleted = _cleanup_old_backups(args.out_dir, args.retain_days)
        if deleted:
            print(f"已清理过期备份：{deleted} 份（保留 {args.retain_days} 天）")
    return 0


def _verify_and_extract(backup_file: Path, passphrase: str) -> tuple[bytes, list[tuple[str, bytes]], dict]:
    enc_bytes = backup_file.read_bytes()
    sha_file = Path(f"{backup_file}.sha256")
    if sha_file.is_file():
        manifest = json.loads(sha_file.read_text(encoding="utf-8"))
        actual_ct = hashlib.sha256(enc_bytes).hexdigest()
        if actual_ct != manifest.get("ciphertext_sha256"):
            raise ValueError("密文 SHA-256 与清单不一致，备份可能损坏或被篡改")
    else:
        manifest = {}

    plain_bytes = decrypt_bytes(enc_bytes, passphrase)
    if manifest and hashlib.sha256(plain_bytes).hexdigest() != manifest.get("plaintext_sha256"):
        raise ValueError("明文 SHA-256 与清单不一致")

    sql_bytes = b""
    s3_objects: list[tuple[str, bytes]] = []
    meta: dict = {}
    with tarfile.open(fileobj=io.BytesIO(plain_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            content = extracted.read()
            if member.name == "db.sql":
                sql_bytes = content
            elif member.name == "meta.json":
                meta = json.loads(content.decode("utf-8"))
            elif member.name.startswith("s3/"):
                s3_objects.append((member.name[3:], content))
    if not sql_bytes:
        raise ValueError("备份归档缺少 db.sql")
    return sql_bytes, s3_objects, meta


def cmd_verify(args: argparse.Namespace) -> int:
    sql_bytes, s3_objects, meta = _verify_and_extract(args.backup_file, args.passphrase)
    print(
        f"备份校验通过：{args.backup_file.name} | "
        f"库 {meta.get('database')} | SQL {len(sql_bytes)} 字节 | S3 对象 {len(s3_objects)} 个"
    )
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    if not args.confirm:
        raise SystemExit("安全保护：恢复操作会覆盖目标数据库，请显式传入 --confirm")
    sql_bytes, s3_objects, meta = _verify_and_extract(args.backup_file, args.passphrase)
    pg_cfg = _parse_pg_url(args.database_url)
    _restore_postgres(sql_bytes=sql_bytes, pg_cfg=pg_cfg, pg_container=args.pg_container)
    if not args.skip_s3 and args.s3_endpoint and s3_objects:
        _restore_s3_objects(args.s3_endpoint, args.s3_bucket, s3_objects)
    print(
        f"灾备恢复完成：源库 {meta.get('database')} -> 目标库 {pg_cfg['db']} | "
        f"SQL {len(sql_bytes)} 字节 | S3 对象 {len(s3_objects)} 个"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="FinBox AES-256-GCM 加密备份与恢复工具")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--passphrase",
        default=os.environ.get("BACKUP_PASSPHRASE", ""),
        help="加密口令（建议通过环境变量 BACKUP_PASSPHRASE 传入）",
    )

    p_bk = sub.add_parser("backup", parents=[common], help="执行全量加密备份")
    p_bk.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        required=not os.environ.get("DATABASE_URL"),
    )
    p_bk.add_argument("--pg-container", default=None, help="可选：通过 docker exec 执行 pg_dump")
    p_bk.add_argument("--s3-endpoint", default=os.environ.get("S3_ENDPOINT_URL", ""))
    p_bk.add_argument("--s3-bucket", default=os.environ.get("S3_BUCKET", "finbox-attachments"))
    p_bk.add_argument("--skip-s3", action="store_true", help="仅备份数据库")
    p_bk.add_argument("--out-dir", type=Path, default=Path(os.environ.get("BACKUP_DIR", "./backups")))
    p_bk.add_argument("--retain-days", type=int, default=int(os.environ.get("BACKUP_RETAIN_DAYS", "30")))

    p_vf = sub.add_parser("verify", parents=[common], help="校验加密备份完整性与可解密性")
    p_vf.add_argument("--backup-file", type=Path, required=True)

    p_rs = sub.add_parser("restore", parents=[common], help="从加密备份恢复数据库与 S3 对象")
    p_rs.add_argument("--backup-file", type=Path, required=True)
    p_rs.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL", ""),
        required=not os.environ.get("DATABASE_URL"),
    )
    p_rs.add_argument("--pg-container", default=None, help="可选：通过 docker exec 执行 psql")
    p_rs.add_argument("--s3-endpoint", default=os.environ.get("S3_ENDPOINT_URL", ""))
    p_rs.add_argument("--s3-bucket", default=os.environ.get("S3_BUCKET", "finbox-attachments"))
    p_rs.add_argument("--skip-s3", action="store_true", help="仅恢复数据库")
    p_rs.add_argument("--confirm", action="store_true", help="确认覆盖目标数据库")

    args = parser.parse_args()
    if not args.passphrase:
        raise SystemExit("缺少加密口令，请设置 --passphrase 或环境变量 BACKUP_PASSPHRASE")

    if args.command == "backup":
        return cmd_backup(args)
    if args.command == "verify":
        return cmd_verify(args)
    return cmd_restore(args)


if __name__ == "__main__":
    raise SystemExit(main())
