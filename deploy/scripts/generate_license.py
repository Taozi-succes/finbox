"""FinBox 私有化离线 License（Ed25519）密钥对生成、签发与验签 CLI。

示例：
  python deploy/scripts/generate_license.py --gen-keys --out-dir ./keys
  python deploy/scripts/generate_license.py --sign \
    --private-key ./keys/license_private.pem \
    --licensee "上海星辰信息技术有限公司" \
    --plan ON_PREMISE --days 365 --max-books 100 --max-members 200 --storage-mb 102400 \
    --out ./finbox.lic
  python deploy/scripts/generate_license.py --verify \
    --public-key ./keys/license_public.pem --token-file ./finbox.lic
"""

import argparse
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api" / "src"))

from finbox.core.features import get_plan_features
from finbox.core.license import generate_keypair, sign_license, verify_license


def main() -> int:
    parser = argparse.ArgumentParser(description="FinBox Ed25519 离线 License 工具")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--gen-keys", action="store_true", help="生成 Ed25519 密钥对")
    mode.add_argument("--sign", action="store_true", help="使用私钥签发离线 License")
    mode.add_argument("--verify", action="store_true", help="使用公钥验证离线 License")

    parser.add_argument("--out-dir", type=Path, default=Path("./keys"), help="密钥输出目录")
    parser.add_argument("--private-key", type=Path, help="Ed25519 私钥 PEM 路径")
    parser.add_argument("--public-key", type=Path, help="Ed25519 公钥 PEM 路径")
    parser.add_argument("--licensee", type=str, help="被授权企业名称")
    parser.add_argument(
        "--plan",
        choices=["FREE", "STARTER", "PRO", "ENTERPRISE", "ON_PREMISE"],
        default="ON_PREMISE",
    )
    parser.add_argument("--deployment-mode", choices=["SAAS", "ON_PREMISE"], default="ON_PREMISE")
    parser.add_argument("--days", type=int, default=365, help="有效天数")
    parser.add_argument("--max-books", type=int, default=100)
    parser.add_argument("--max-members", type=int, default=200)
    parser.add_argument("--storage-mb", type=int, default=102400)
    parser.add_argument("--fingerprint", type=str, default="", help="可选绑定硬件指纹")
    parser.add_argument("--license-id", type=str, default="")
    parser.add_argument("--out", type=Path, help="License 输出文件路径")
    parser.add_argument("--token-file", type=Path, help="待验签 License 文件路径")

    args = parser.parse_args()

    if args.gen_keys:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        priv_pem, pub_pem = generate_keypair()
        priv_path = args.out_dir / "license_private.pem"
        pub_path = args.out_dir / "license_public.pem"
        priv_path.write_text(priv_pem, encoding="utf-8")
        pub_path.write_text(pub_pem, encoding="utf-8")
        print(f"私钥已生成：{priv_path}（严禁提交至代码仓库或放入客户端镜像）")
        print(f"公钥已生成：{pub_path}")
        return 0

    if args.sign:
        if not args.private_key or not args.licensee:
            parser.error("--sign 模式必须指定 --private-key 与 --licensee")
        now = datetime.now(UTC)
        payload = {
            "license_id": args.license_id or f"LIC-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}",
            "licensee_name": args.licensee.strip(),
            "deployment_mode": args.deployment_mode,
            "plan": args.plan,
            "max_books": args.max_books,
            "max_members": args.max_members,
            "storage_quota_mb": args.storage_mb,
            "features": get_plan_features(args.plan),
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(days=args.days)).isoformat(),
            "hardware_fingerprint": args.fingerprint.strip().upper(),
        }
        token = sign_license(payload, args.private_key.read_text(encoding="utf-8"))
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(token + "\n", encoding="utf-8")
            print(f"License 已签发至：{args.out}")
        else:
            print(token)
        return 0

    if not args.public_key or not args.token_file:
        parser.error("--verify 模式必须指定 --public-key 与 --token-file")
    token = args.token_file.read_text(encoding="utf-8")
    verified = verify_license(
        token,
        public_key_pem=args.public_key.read_text(encoding="utf-8"),
        machine_fingerprint=args.fingerprint.strip().upper() or None,
    )
    print(f"验签通过：{verified.license_id} | {verified.licensee_name} | {verified.plan}")
    print(
        f"配额：账套 {verified.max_books} / 成员 {verified.max_members} / 存储 {verified.storage_quota_mb} MB"
    )
    print(f"到期时间：{verified.expires_at.isoformat()}（剩余 {verified.days_remaining} 天）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
