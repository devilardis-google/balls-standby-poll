# balls-standby-poll — BALLS 云端调度仓（public）

这是 BALLS 的「GitHub 服务器」本体：**公共调度仓跑 Actions，私有数据仓存数据**。
原来那套在 `devilardis/*` 名下，账号被封后链接与 Actions 全部永久失效；
本仓是 2026-12-12 在新账号 `devilardis-google` 下重建的同构服务，流水线逻辑未改。

```
GitHub Actions（本仓，public = 无限分钟）
├─ standby-poll.yml    cron */5    CF Worker /poll 抓 20 拍 → tar.gz → git push 私有数据仓
├─ standby-archive.yml cron 每月2日 05:00(北京)  上月 data/ 打 Release 附件 → 压平 main 历史
└─ presstest.yml       手动 dispatch 数据源频控边界压测（ramp→decay→soak，产物 artifact）
                                    ↓
        devilardis-google/balls-standby-data（private）
        data/YYYYMMDD/poll-<ts>.tar.gz   ← 每 5 分钟一个包，主程序回补从这里取
```

## 一、Secrets（本仓 Settings → Secrets and variables → Actions）

| Secret | 必填 | 值 | 作用 |
|---|---|---|---|
| `DATA_REPO` | ✅ | `devilardis-google/balls-standby-data` | 私有数据仓全名 |
| `DATA_REPO_TOKEN` | ✅ | 有该私有仓 `contents:write` 的 token | git push / Release 上传 |
| `WORKER_URL` | ✅ | `https://balls-poll.<子域>.workers.dev` | CF Worker 地址 |
| `POLL_TOKEN` | ✅ | 与 Worker 的 `POLL_TOKEN` 完全一致 | 抓取口令（头 `x-poll-token`） |
| `SCORE_POLL` | 可选 | `1` | 二期：每轮多抓一拍 www 列表页，包进 `scores/` 前缀 |

写 Secrets 的两条命令（本机，token 从环境变量取，不落盘）：

```bash
# 用 REST API（需 PyNaCl 加密）
python screener/standby/_deploy_gh_server.py --secrets
```

`POLL_TOKEN` / `WORKER_URL` 若还没迁移，先在 CF 侧确认 Worker 仍在线：
`curl -sS -o /dev/null -w '%{http_code}\n' -H "x-poll-token: $POLL_TOKEN" $WORKER_URL/poll`

## 二、验证三步

```bash
export GH=ghp_xxx          # 新账号 classic token（repo + workflow）
R=devilardis-google/balls-standby-poll

# 1) 手动跑一轮采集（8 分钟内出结果）
curl -sS -X POST -H "Authorization: Bearer $GH" \
  https://api.github.com/repos/$R/actions/workflows/standby-poll.yml/dispatches \
  -d '{"ref":"main"}'

# 2) 看 run 结论
curl -sS -H "Authorization: Bearer $GH" \
  "https://api.github.com/repos/$R/actions/runs?per_page=3" \
  | grep -E '"(name|status|conclusion|html_url)"'

# 3) 看数据仓是否落包
curl -sS -H "Authorization: Bearer $GH" \
  "https://api.github.com/repos/devilardis-google/balls-standby-data/commits?per_page=1" \
  | grep -E '"message"|"date"'
```

判定：run `conclusion=success` + 数据仓最新 commit 是 `poll poll-*.tar.gz` + 时间戳在 8 分钟内。

## 三、压测（presstest.yml）

```bash
# 一次派发多站（同一 runner IP 串行，族内顺序可控）—— 勿逐个 dispatch
curl -sS -X POST -H "Authorization: Bearer $GH" \
  https://api.github.com/repos/$R/actions/workflows/presstest.yml/dispatches \
  -d '{"ref":"main","inputs":{"sites":"jihai_apinode,jihai_apilive,jihai_www","phase":"auto"}}'

# 取报告（artifact 需鉴权，直接 curl 会 302 到签名 URL）
RUN=$(curl -sS -H "Authorization: Bearer $GH" \
  "https://api.github.com/repos/$R/actions/runs?per_page=1" | grep -m1 '"id"' | tr -dc 0-9)
curl -sSL -H "Authorization: Bearer $GH" \
  "https://api.github.com/repos/$R/actions/runs/$RUN/artifacts" | grep archive_download_url
```

硬顶写在 `presstest/probe.py`：速率 ≤3 req/s、总请求 ≤30000、首 403 即停 ramp。
**`phase=auto` 会真发请求**；只想验证流水线通不通，用 `sites` 填一个站并观察
`Dry-run plan` 步骤即可（该步不带 `--go`）。

## 四、本地主程序怎么接（改完要发版才生效）

`config.json` 的 `standby` 块：

```json
"standby": {
  "enabled": true,
  "data_repo": "devilardis-google/balls-standby-data",
  "poll_repo":  "devilardis-google/balls-standby-poll",
  "token_env":  "BALLS_GH_TOKEN",
  ...
}
```

- `BALLS_GH_TOKEN`：容器环境变量里的新账号 token（写数据仓 + dispatch 自愈用）。
- 只改仓库名 → 属配置变更，按仓库惯例外加 `APP_VERSION` 自增与 CHANGELOG 一行；
  不涉及代码改动，不需要重建镜像。

## 五、与旧仓的差异 / 迁移须知

| 项 | 旧（已失效） | 新 |
|---|---|---|
| owner | `devilardis` | `devilardis-google` |
| 数据仓 | `devilardis/balls-standby-data` | `devilardis-google/balls-standby-data`（private，已建，空仓） |
| 调度仓 | `devilardis/balls-standby-poll` | `devilardis-google/balls-standby-poll`（public，本仓） |
| 压测仓 | `devilardis/balls-presstest` | 合并进本仓 `presstest.yml`（少一个仓，少一套 Secrets） |
| 历史数据 | 随账号封禁**不可恢复** | 从 2026-12-12 起重新累积；旧数据缺口的补采只能回源站重拉 |

## 六、故障对照

| 现象 | 判据 | 处理 |
|---|---|---|
| run 成功但没有 commit | `ok polls: 0/20` | `WORKER_URL`/`POLL_TOKEN` 错，或 Worker 未部署 |
| run 一直 queued | public 仓也排队 = GitHub 侧限流 | 等；`schedule` 是尽力而为，cron 漏拍属正常，主程序有 20 分钟滞后自愈 |
| `all polls failed` + 401 | Worker 的 `POLL_TOKEN` 与本仓不一致 | 两边改成同一个值 |
| 数据仓 push 失败 | `DATA_REPO_TOKEN` 无 `contents:write` | 换 token 或给该仓补权限 |
| 压测 run 6 小时才完 | `phase=auto` + `max_rate=3.0` + 六档 ×10 分钟 × 多站 | 正常；用 `sites` 一次给全，别逐个 dispatch（同 concurrency 组会把前一个 pending 挤掉） |

诛冬群 · QQ群 **994974110** · https://qm.qq.com/q/IR15E9xWkS · 暗号「诛冬」
