#!/usr/bin/env bash
set -euo pipefail

# 生成私有化内网 HTTPS 自签名证书（生产公网请替换为正式 CA / Let's Encrypt 证书）
CERT_DIR="$(cd "$(dirname "$0")" && pwd)/certs"
DOMAIN="${1:-finbox.local}"
DAYS="${2:-365}"

mkdir -p "$CERT_DIR"
openssl req -x509 -nodes -days "$DAYS" -newkey rsa:2048 \
  -keyout "$CERT_DIR/finbox.key" \
  -out "$CERT_DIR/finbox.crt" \
  -subj "/C=CN/ST=Shanghai/L=Shanghai/O=FinBox/CN=${DOMAIN}" \
  -addext "subjectAltName=DNS:${DOMAIN},DNS:localhost,IP:127.0.0.1"

chmod 600 "$CERT_DIR/finbox.key"
chmod 644 "$CERT_DIR/finbox.crt"
echo "证书已生成：$CERT_DIR/finbox.crt（域名 ${DOMAIN}，有效期 ${DAYS} 天）"
