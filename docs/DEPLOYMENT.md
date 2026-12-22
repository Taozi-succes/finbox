# FinBox 生产部署、私有化离线 License 与灾备运维手册

## 1. 架构概览

生产交付包 [docker-compose.prod.yml](../deploy/docker-compose.prod.yml) 包含 6 个核心容器：
- `nginx`：HTTPS 反向代理（TLS 1.2/1.3、安全头、25MB 批量上传上限，统一暴露 `80/443`）。
- `web`：Next.js 15 多阶段 standalone 生产镜像（非 root 运行）。
- `api`：FastAPI 生产镜像（启动时自动执行 `alembic upgrade head`，非 root 运行）。
- `postgres`：PostgreSQL 17 财务核心账务库（33 张表，持久化卷 `finbox_prod_pgdata`）。
- `redis`：Redis 7（开启 AOF 与访问密码，结账分布式锁与缓存）。
- `storage`：SeaweedFS S3 兼容对象存储（Apache-2.0，凭证附件/发票原件持久化）。

## 2. 一键启动步骤

```bash
# 1. 准备生产环境变量（务必替换全部 REPLACE_WITH_* 占位值）
cp deploy/.env.prod.example deploy/.env.prod
chmod 600 deploy/.env.prod

# 2. 生成 HTTPS 证书（公网建议替换为正式 CA / Let's Encrypt 证书）
bash deploy/nginx/gen-self-signed-cert.sh finbox.example.com

# 3. 校验配置并一键拉起全部服务
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod config --quiet
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod up -d --build

# 4. 探针健康检查
curl -fsS https://finbox.example.com/api/v1/readyz
```

## 3. 私有化离线 License 签发与激活（Ed25519）

```bash
# 厂商侧（离线保管私钥，严禁随交付包分发）
python deploy/scripts/generate_license.py --gen-keys --out-dir ./license-keys

# 将 license_public.pem 内容转义为单行 \n 后填入 .env.prod 的 LICENSE_PUBLIC_KEY_PEM
# 为客户签发授权文件（可选传入 --fingerprint 绑定客户机器指纹）
python deploy/scripts/generate_license.py --sign \
  --private-key ./license-keys/license_private.pem \
  --licensee "上海星辰信息技术有限公司" \
  --plan ON_PREMISE --days 365 \
  --max-books 100 --max-members 200 --storage-mb 102400 \
  --out ./deploy/licenses/finbox.lic

# 离线自检
python deploy/scripts/generate_license.py --verify \
  --public-key ./license-keys/license_public.pem \
  --token-file ./deploy/licenses/finbox.lic
```

客户端也可登录系统进入 **租户与设置 → 套餐配额与功能开关 → 私有化离线签名 License** 粘贴 `FINBOX-LIC-V1.xxx.yyy` 令牌一键激活，激活后自动同步账套/成员/存储配额与到期时间。

## 4. 订阅到期只读降级规则

- 到期前 15 天：老板经营驾驶舱顶部与待办中心自动提示续费。
- 到期后：保留全部 `GET` 查询、账簿穿透、报表与电子税局导出权限；业务写接口统一拦截并返回 `403 SUBSCRIPTION_EXPIRED`；仅放行 `/api/v1/tenants/subscription`（续费）与 `/api/v1/tenants/license/activate`（重新激活）。

## 5. 自动加密备份与灾备恢复演练（AES-256-GCM）

```bash
# 手动执行数据库 + SeaweedFS 全量加密备份（自动生成 .sha256 校验清单）
python deploy/scripts/backup_restore.py backup \
  --database-url "postgresql://finbox:密码@127.0.0.1:5432/finbox" \
  --pg-container finbox-prod-postgres \
  --s3-endpoint http://127.0.0.1:8333 \
  --s3-bucket finbox-attachments \
  --out-dir /var/backups/finbox \
  --retain-days 30 \
  --passphrase "$BACKUP_PASSPHRASE"

# 离线校验备份完整性与可解密性
python deploy/scripts/backup_restore.py verify \
  --backup-file /var/backups/finbox/finbox_backup_finbox_xxxx.enc \
  --passphrase "$BACKUP_PASSPHRASE"

# 灾备恢复（需显式 --confirm）
python deploy/scripts/backup_restore.py restore \
  --backup-file /var/backups/finbox/finbox_backup_finbox_xxxx.enc \
  --database-url "postgresql://finbox:密码@127.0.0.1:5432/finbox" \
  --pg-container finbox-prod-postgres \
  --s3-endpoint http://127.0.0.1:8333 \
  --s3-bucket finbox-attachments \
  --passphrase "$BACKUP_PASSPHRASE" \
  --confirm
```

建议配置 Linux 定时任务每日凌晨 2 点自动执行 [backup-cron.sh](../deploy/scripts/backup-cron.sh)：
```cron
0 2 * * * /opt/finbox/deploy/scripts/backup-cron.sh >> /var/log/finbox-backup.log 2>&1
```
