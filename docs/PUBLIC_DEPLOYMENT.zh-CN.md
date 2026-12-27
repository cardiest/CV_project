# 手机 3DGS 公网部署与运行

公网入口为 [https://3d.wyrnm.top](https://3d.wyrnm.top)。中转机运行 frps，Windows 电脑运行 frpc、Caddy 和单卡重建服务。只有这台电脑开机、联网且服务运行时，手机才能提交和下载新任务。已经完整缓存的模型可在原浏览器离线重开。

```text
手机 HTTPS → 公网服务器 TCP 443 → frps ⇄ frpc → Caddy 127.0.0.1:8443 → FastAPI 127.0.0.1:8417
```

HTTPS 在 GPU 电脑终止。中转服务器只转发 TCP。网页、API、上传、下载使用同一域名，不需要给用户增加登录、邀请码或设置页面。知道地址的人都能提交视频并消耗算力。现有匿名会话 cookie 隔离各浏览器的任务，不能防止公开服务被占满。只在需要演示时运行隧道。

## 上线条件

1. 域名解析到中转服务器。独占入口由 frps 监听 TCP 443 和 7000，共享入口通过已有的 Nginx 网关分流 TCP 443。无需开放本机端口、开发服务或数据库。
2. 在本机 `%LOCALAPPDATA%\Programs\Caddy\caddy.exe` 安装 [Caddy](https://github.com/caddyserver/caddy/releases/tag/v2.11.9)。通过 [TLS-ALPN-01](https://letsencrypt.org/docs/challenge-types/#tls-alpn-01-challenge) 在 TCP 443 完成域名验证。[Caddyfile](../deploy/Caddyfile) 禁用 HTTP 验证和跳转，不需要开启 80。Caddy 自动申请及续期证书，须在原 Windows 用户下运行并保留 `%APPDATA%\Caddy` 中的证书和私钥。续期期间需保持隧道在线。
3. 两端使用来源可信、系统允许的同版本 frp，支持 [tokenSource 文件](https://gofrp.org/en/docs/features/common/authentication/) 和 [配置模板](https://gofrp.org/en/docs/features/common/configure/)。由运维生成随机长令牌，两端各保存一份相同的非空内容，仅运行账户可读。它只用于连接隧道。避免把令牌放在命令行、前端、Git 或聊天中。
4. 先按[服务器说明](../server/README.md)装好推理环境与依赖。一个作业目录只能由一个服务进程管理。一台 GPU 只运行一个重建服务。正式启用前先停掉原局域网实例。下例使用独立目录隔开旧测试数据。

## 启动和停止公网服务

**当前公网中转机的 frps 随服务器开机启动，Windows 本机服务按需手动启动。** 在当前中转机上执行 `systemctl is-enabled frps` 和 `systemctl is-active frps`，预期分别为 `enabled` 和 `active`。已退役的旧中转机保持停用。

在项目根目录运行下面的命令。`data/public.domain` 只填域名。启动程序按 `data/frp.server` 和 `data/frp-secondary.server` 是否存在选择线路，至少配置一条。地址、令牌和证书均放在 Git 忽略的 `data/` 下。首次运行自动构建，随后直接复用 `data/public-web`。前端代码变更后应先停止服务，等待退出，再带 `-Build` 启动。

```powershell
./deploy/Start-Public.ps1
```

[启动脚本](../deploy/Start-Public.ps1) 在后台运行 [server.public](../server/public.py)，等待域名 HTTPS 检查通过。已启动的实例无需另行启动 frpc 或 Caddy。

停止时在本机执行 `./deploy/Start-Public.ps1 -Stop`，等待队列排空并释放隧道。中转机的 frps 保持运行。

| 排查内容 | 路径 |
| --- | --- |
| 独占入口和共享入口的注册、重连 | `data/relay/frpc.log`、`data/relay/frpc-secondary.log` |
| ACME 验证、签发和续期 | `data/relay/caddy.log` |
| 启动错误、Python 异常 | `data/relay/service.err.log` |
| 公网任务和传输日志 | `data/public-jobs/access.log` |

公网构建保留首页预览图，不打包教室 SOG，测速和开发接口关闭。应用仅信任来自回环的代理头。公网任务与旧的 `data/jobs` 分开保存。不要将仓库、日志、凭据或作业目录映射为静态网站。

## 隧道

### 共享 443 的入口

当前共享入口使用 Nginx 1.29.8 和 frp 0.72.1。Docker 将宿主机 443 映射到网关的 8443。[分流配置](../deploy/secondary-stream.conf) 用 [ssl_preread](https://nginx.org/en/docs/stream/ngx_stream_ssl_preread_module.html) 读取 TLS 域名，再用 [pass](https://nginx.org/en/docs/stream/ngx_stream_pass_module.html) 将连接交给对应监听器。

| TLS 域名 | 目的地 |
| --- | --- |
| `3d.wyrnm.top` | 网桥上的 frps 数据端口 18443，最终由本机 Caddy 处理 HTTPS |
| `frpc.3d.wyrnm.top` | 网桥上的 frps 控制端口 7000。frpc 直连中转机 IP，仅用这个名称分流和校验证书，无需添加 DNS 记录 |
| 其他 | 网关原有 HTTPS 站点移到容器内 `127.0.0.1:8444`，继续处理原域名并拒绝未知域名 |

[共享入口的 frps 配置](../deploy/frps-secondary.toml) 只绑定 Docker 前端网桥地址。网桥重建后需核对网关 IP 与两个配置中的地址。systemd 单元在 Docker 启动后运行，移除了低端口绑定能力，设置了 `MemoryMax=64M` 和 `GOMEMLIMIT=32MiB`。无需在公网放行 7000 或 18443。

网关的只读配置在 `/etc/mobile-3dgs-gateway/`。**后续重新部署 WebPoker 网关时，在原 Compose 文件之后加上 `-f /etc/mobile-3dgs-gateway/override.yml`**，否则容器重建会移除分流。升级网关镜像前先对照原模板、启动脚本和网桥地址，保留新增路由。网关每六小时检查原网站证书，证书变化时重载，旧进程最多等待一小时退出。首次切换的备份和回滚脚本在 `/var/backups/3d-gateway-*/`，仅适用于备份对应的部署版本。

Windows 的 [第二个 frpc](../deploy/frpc-secondary.toml) 使用 `data/frp-secondary.server` 中的中转机 IP、独立的 `data/frp-secondary.token` 以及从该机 `/etc/frp/relay.crt` 复制的 `data/frp-secondary.crt`。控制连接证书与网站证书分开维护。当前控制证书于 2029-12-18 到期，须提前更新服务端证书及本机信任文件，私钥只留在中转机。

两条隧道可以同时指向同一个 Caddy 和任务队列。配置验证后，只要一条线路在 30 秒内注册成功，本机服务就会启动，另一条线路可继续重连。DNS 仍决定用户访问哪台机器。切换前可用以下命令单独验证共享入口，保留旧隧道直至 DNS 缓存过期。只需新入口时，将 `data/frp.server` 改名备存，下一次启动就只开启共享入口。

```powershell
./deploy/Start-Frpc.ps1 -Secondary -VerifyOnly
$ip = (Get-Content -Raw data/frp-secondary.server).Trim()
curl.exe --noproxy '*' --resolve "3d.wyrnm.top:443:$ip" -fsS -o NUL -w '%{http_code}\n' https://3d.wyrnm.top/
```

### 独占 443 的入口

中转服务器使用 [frps.toml](../deploy/frps.toml) 和 [frps.service](../deploy/frps.service)。已在 OpenCloudOS 9.4 上用 [frp 0.72.1](https://github.com/fatedier/frp/releases/tag/v0.72.1) 验证。以下命令供首次安装使用。先在服务器的私有临时目录中准备好经 SHA-256 校验的 `frps`、上述两个文件和 `mobile.token`。以 root 在该目录执行，不要覆盖已有实例或令牌。

```sh
useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /sbin/nologin mobile-frp
install -m 0755 frps /usr/local/bin/frps
install -d -m 0750 -g mobile-frp /etc/frp
install -m 0640 -g mobile-frp frps.toml mobile.token /etc/frp/
install -m 0644 frps.service /etc/systemd/system/frps.service
systemctl daemon-reload
systemctl enable --now frps
```

服务使用独立账户运行，每次启动前自动检查配置。用 `systemctl status frps` 检查运行状态，`journalctl -u frps -n 30` 查看最近日志。仅 frps 启动时应看到 TCP 7000 监听。frpc 成功注册 `mobile-3dgs` 后才会出现 TCP 443 监听，断开后自动释放。

云服务器还需在实例入站规则中放行 TCP 7000 和 443。7000 的来源尽量限定为 GPU 电脑的公网出口 IP，443 允许预期的手机网络访问。腾讯云可参考 [CVM 安全组](https://cloud.tencent.com/document/product/213/112614) 或 [轻量应用服务器防火墙](https://cloud.tencent.com/document/product/1207/44577)。如有多台机器共享规则，请先核对影响范围。

#### 独占入口的 Windows 客户端

在本机用普通用户运行 frpc，与服务器保持相同版本。当前使用上游 [frpc 0.72.1](https://pkg.go.dev/github.com/fatedier/frp/cmd/frpc@v0.72.1) 命令行客户端，未配置开机自启。启动脚本使用以下三个本机文件。

| 路径 | 用途 |
| --- | --- |
| `%LOCALAPPDATA%\Programs\frp\frpc.exe` | 本机受信任的客户端程序 |
| `data/frp.server` | 单行中转服务器 IP 或主机名，不带协议和端口。设置了 `FRP_SERVER` 时使用环境变量 |
| `data/frp.token` | 与服务器一致的隧道令牌，仅当前用户可读 |

`data/` 不进入 Git。若安全软件告警，请核对来源和本机安全审核结果。仅当客户端获准运行后再启动。以下[单独启动客户端的命令](../deploy/Start-Frpc.ps1)仅用于独立调试，配置检查不会连接中转服务器。请勿与公网启动脚本同时运行。

```powershell
./deploy/Start-Frpc.ps1 -VerifyOnly
./deploy/Start-Frpc.ps1
```

[frpc.toml](../deploy/frpc.toml) 将公网 TCP 443 转发到本机 `127.0.0.1:8443`。日志中应先出现 `login to server success`，再出现 `[mobile-3dgs] start proxy success`。首条表示令牌认证成功，第二条表示代理注册成功。还需经公网访问 HTTPS 页面来确认本机服务和证书可用。

用手机移动网络打开 `https://实际域名/`。确认无证书告警，上传非敏感样片，等待两个档位保存完成，再关闭标签页、断网、重开同一地址从仓库切换档位。另一浏览器应看不到该任务。测试结束先停 frpc，确认本机队列清空后再停重建服务。

## 数据与资源

| 对象 | 默认行为 |
| --- | --- |
| 上传 | 每个视频最多 200 MiB、1–60 秒、最高 4096 × 2160。最多 2 路并发，全服务每分钟最多 12 次上传尝试。连续 75 秒没有数据或接收超过 15 分钟会结束请求 |
| 处理 | 启动时后台加载常驻模型。最多 3 个任务分阶段处理，另有 4 个等待位置。抽帧最多 2 路，推理、预剪枝和 WebGPU 合并互斥。接收前检查作业盘至少留有 5 GiB 加两倍请求体大小，推理和临时文件仍会占用磁盘 |
| 原视频 | 通过校验并入队的原片保存在 `data/public-jobs/<任务编号>/input.mp4`。重建失败、手机确认保存、任务过期和重启均不会自动删除原片。原片只能在服务器文件系统中管理，不通过模型接口提供下载 |
| 临时文件 | 处理结束后清理抽帧、PLY 和位姿等临时产物。失败任务同时清除未完成的模型。处理中断由下次启动恢复，清理失败会重试 |
| 已发布模型 | 手机打开任务或在仓库同步时自动保存全部已发布档位，并在 HTTPS 下回读验证大小及 SHA-256。服务端核对清单版本和每档摘要后删除该任务的模型文件。单档成功也可保存 |
| 未确认的模型 | 完成后保留 24 小时。启动时及每 5 分钟清理到期数据，活动任务除外。服务关闭期间延至下次启动。确认后保留少量去重记录至到期。旧任务不追溯删除，打开旧任务时可保存本地副本 |
| 手机仓库 | IndexedDB 保存清单和 SOG，localStorage 记录列表与文件名。生产构建首次保存时用 Service Worker 缓存页面和渲染器，排除 API、视频和模型。原始视频不会写入站点仓库 |
| 日志 | `access.log` 记录请求、任务编号和传输统计，按 2 MB 轮转，保留两个备份。独立于模型清理 |

原片会持续占用磁盘。限制任务目录的本地访问权限，定期检查剩余容量。任务记录过期后，可在任务根目录按 `j_*/input.mp4` 查找原片。局域网服务默认使用 `data/jobs/`，可通过 `JOBS_DIR` 指定其他位置。

浏览器存储按协议、主机和端口隔离。从局域网地址切换到域名不会迁移以前的仓库。隐私浏览、空间不足、[浏览器回收](https://developer.mozilla.org/zh-CN/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria)或清理站点数据可能导致本机模型丢失。请保留重要原片。若保存失败，在服务器副本到期前重开任务或仓库可重试。离线重开需要同一浏览器完成过[页面缓存](https://developer.mozilla.org/zh-CN/docs/Web/API/Service_Worker_API)和模型保存。
