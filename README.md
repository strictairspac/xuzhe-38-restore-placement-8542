# 回汐声学·水声基准带分卷重建

基础设施 / 数据库 · 条带化备份的 XOR 单片恢复与完整性裁决 · 小型纯后端服务

回汐声学的 6 人校准岗按卷留存岸站水声基准带。归档交接提供分卷清册、磁带片段和校验码，盘点员先隔离缺片或误读片段，再为声学校准负责人准备可重建卷号。人工补片易把坏片当好片、在两片同时坏时误放行，或遗漏重组顺序导致全卷校验失败。

## 模块

1. 基准带分卷和介质清册
2. CRC32 与 SHA-256 片段查验
3. XOR 条带缺片重组
4. 整卷放行签收

## 核心机制

每个等宽条带由多个数据片和一个 XOR 校验片组成。先按 CRC32 与 SHA-256 剔除坏片，最多修复一片，核对零尾填充后按条带号拼成整卷，再用卷级 SHA-256 验证。MySQL SHA2 与 CRC32 独立回算可放行卷。

单请求最多 40 条带和 8 个分卷，采用等宽单校验片；校验清册在导入前由归档岗签收。服务交付恢复裁决，不写入真实磁带设备。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18277`。直接后端端口为 `19277`，数据库端口为 `17777`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行和运行证据 |
| db | MySQL 8.0 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18277/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`。对 ACOUSTIC-1129 的 BASELINE-014 恢复缺失的 Tape 31 分片，核对 27 字节结果和每片校验记录。
7. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队和完成记录。

```json
{
  "label": "交班验证",
  "data": {
    "restore_ticket": "ACOUSTIC-1129",
    "data_shards": 2,
    "shard_bytes": 8,
    "volumes": [
      {
        "code": "BASELINE-014",
        "data_sha256": "dae17331a6809bdf1a8187e836664c35303f7fda787475edc1ba2cfe2a892dc0",
        "stripes": [
          {
            "ordinal": 0,
            "data_bytes": 16,
            "shards": [
              {
                "index": 0,
                "cartridge": "TAPE-31",
                "crc32": 1023693146,
                "sha256": "425fb66ed65e32ba94d515989b55237636ad057e3ab08e967ea59f71ff9ef3ff",
                "body_hex": null
              },
              {
                "index": 1,
                "cartridge": "TAPE-32",
                "crc32": 1829752907,
                "sha256": "561485e49a022360319312dda47402609f0fc5933f9a4b7a1e11c27306b6f2e1",
                "body_hex": "2d31312d32393a3a"
              },
              {
                "index": 2,
                "cartridge": "TAPE-33",
                "crc32": 891903608,
                "sha256": "39201c0b3791d72056c452622c8fe03d5b803a479642e04ee681fa0951040dd7",
                "body_hex": "6e707d000009080c"
              }
            ]
          },
          {
            "ordinal": 1,
            "data_bytes": 11,
            "shards": [
              {
                "index": 0,
                "cartridge": "TAPE-31",
                "crc32": 2949419572,
                "sha256": "d65b447c18c86d0292506a840639ec19ad1652bc877c1cd4a775c7d22090f75f",
                "body_hex": "50494e472d303134"
              },
              {
                "index": 1,
                "cartridge": "TAPE-32",
                "crc32": 1551186457,
                "sha256": "a9b1aab3cea71e876876e53efe3c53074872aec8d757a4192b5e47cf3e412b21",
                "body_hex": "3a41310000000000"
              },
              {
                "index": 2,
                "cartridge": "TAPE-33",
                "crc32": 2526771012,
                "sha256": "709856e2d3b979dff0655691222ed42661ecbd5a2a9718df80fac5ea0329d3d4",
                "body_hex": "6a087f472d303134"
              }
            ]
          }
        ]
      }
    ]
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/models.py` 定义用户、批次、任务、运行证据与审计表。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。
