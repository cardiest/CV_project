# 手机 3DGS 公网部署准备

现有服务可继续在可信局域网使用。公网方案只需要本机的 GPU 服务、frpc 和一台运行 frps 的中转服务器。域名、证书和中转服务器准备好后再执行以下步骤。仓库中没有私钥、隧道凭据或公网地址。

```text
手机 HTTPS → 公网服务器 TCP 443 → frps ⇄ frpc → 127.0.0.1:8443 → 同一个 FastAPI 进程
```

HTTPS 在 GPU 电脑终止。中转服务器只转发 TCP。网页、API、上传、下载使用同一域名，不需要给用户增加登录、邀请码或设置页面。知道地址的人都能提交视频并消耗算力。现有匿名会话 cookie 隔离各浏览器的任务，不能防止公开服务被占满。只在需要演示时运行隧道。

## 上线条件

1. 域名解析到中转服务器，服务器 TCP 443 空闲，可供 frps 绑定。另需 TCP 7000 供 frpc 连接。若已有网关占用 443，先协调入口。无需开放本机端口、开发服务或数据库。
2. 为该域名准备受手机信任的证书链和 PEM 私钥，放在 GPU 电脑的仓库外。可用 DNS 验证申请证书。续签后在无任务时重启服务。本方案只接受 HTTPS，不开 80 端口。
3. 两端使用来源可信、系统允许的同版本 frp，支持 [tokenSource 文件](https://gofrp.org/en/docs/features/common/authentication/) 和 [配置模板](https://gofrp.org/en/docs/features/common/configure/)。由运维生成随机长令牌，两端各保存一份相同的非空内容，仅运行账户可读。它只用于连接隧道。避免把令牌放在命令行、前端、Git 或聊天中。
4. 先按[服务器说明](../server/README.md)装好推理环境与依赖。一个作业目录只能由一个服务进程管理。一台 GPU 只运行一个重建服务。正式启用前先停掉原局域网实例。下例使用独立目录隔开旧测试数据。

## 本机

在项目根目录运行。先将证书路径和服务器地址换成实际值。不要把证书放进 `web/public` 或 `web/dist`。如不希望公开教室演示模型，在不含 `outputs/mobile-viewer-preview/classroom-*.sog` 的干净工作区构建并核对产物。内置示例和首页预览图是公开静态资源。

```powershell
npm run build --prefix web
$env:JOBS_DIR = Join-Path (Get-Location) 'data/public-jobs'
./envs/anysplat/Scripts/python.exe -m server.preview --port 8443 --certfile C:\certs\fullchain.pem --keyfile C:\certs\privkey.pem
```

开启 HTTPS 后只监听回环地址，关闭附加开发端口、测速接口和测速页。服务端直接判断 HTTPS 并设置 Secure cookie，忽略客户端提供的代理头。不要把开发端口或仓库根目录转发到公网。

## 隧道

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

本机将令牌放在已忽略的 `data/frp.token`。在项目根目录另开一个 PowerShell，使用 [frpc.toml](../deploy/frpc.toml)。

```powershell
$env:FRP_SERVER = 'relay.example.com'
frpc verify -c deploy/frpc.toml
frpc -c deploy/frpc.toml
```

用手机移动网络打开 `https://实际域名/`。确认无证书告警，上传非敏感样片，等待两个档位保存完成，再关闭标签页、断网、重开同一地址从仓库切换档位。另一浏览器应看不到该任务。测试结束先停 frpc，确认本机队列清空后再停重建服务。

## 数据与资源

| 对象 | 默认行为 |
| --- | --- |
| 上传 | 每个视频最多 200 MiB、1–60 秒、最高 4096 × 2160。最多 2 路并发，全服务每分钟最多 12 次上传尝试。连续 75 秒没有数据或接收超过 15 分钟会结束请求 |
| 处理 | 单 GPU 串行，最多 4 个等待任务。接收前检查作业盘至少留有 5 GiB 加两倍请求体大小。该阈值用于接收检查，推理和临时文件仍会占用磁盘 |
| 原视频与中间产物 | 新任务完成或失败后清理。处理中断由下次启动恢复，清理失败会重试 |
| 已发布模型 | 手机打开任务或在仓库同步时自动保存全部已发布档位，并在 HTTPS 下回读验证大小及 SHA-256。服务端核对清单版本和每档摘要后释放任务目录。单档成功也可保存 |
| 未确认的模型 | 完成后保留 24 小时。启动时及每 5 分钟清理到期数据，活动任务除外。服务关闭期间延至下次启动。确认后保留少量去重记录至到期。旧任务不追溯删除，打开旧任务时可保存本地副本 |
| 手机仓库 | IndexedDB 保存清单和 SOG，localStorage 记录列表与文件名。生产构建首次保存时用 Service Worker 缓存页面和渲染器，排除 API、视频和模型。原始视频不会写入站点仓库 |
| 日志 | `access.log` 记录请求、任务编号和传输统计，按 2 MB 轮转，保留两个备份。独立于模型清理 |

浏览器存储按协议、主机和端口隔离。从局域网地址切换到域名不会迁移以前的仓库。隐私浏览、空间不足、[浏览器回收](https://developer.mozilla.org/zh-CN/docs/Web/API/Storage_API/Storage_quotas_and_eviction_criteria)或清理站点数据可能导致本机模型丢失。请保留重要原片。若保存失败，在服务器副本到期前重开任务或仓库可重试。离线重开需要同一浏览器完成过[页面缓存](https://developer.mozilla.org/zh-CN/docs/Web/API/Service_Worker_API)和模型保存。
