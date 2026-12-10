# 拾知

个人知识库，把视频讲义、学习笔记和字幕放在一个地方阅读。保留原有搜索、分 P、PDF.js 中文阅读、文本总结和材料下载功能。

从原「片刻书架」的 `web/` 抽取，使用 Python 标准库 MVC。程序与材料分开：仓库和镜像只装应用，作者、合集和自建资料集目录是唯一内容来源，通过独立读写目录挂载；不包含视频生成、下载或转写工具，也没有数据库。网页上传通过独立口令保护，阅读与下载无需登录。

## 本地运行

Python 3.10+，无需 pip/npm 安装：

```sh
python3 -m web.controller --root /path/to/video-repository
# 浏览 http://127.0.0.1:8765
```

省略 `--root` 时使用 `SHIZHI_DATA_DIR`，未设置则使用本仓库的 `data/`。目录必须存在，空目录显示空书架。`--host` 默认 `127.0.0.1`，`--port` 默认 `8765`。

```sh
cp .env.example .env
# 将 .env 中的 SHIZHI_UPLOAD_TOKEN 设置为足够长的随机口令；空值会禁用上传。
SHIZHI_DATA_DIR=/path/to/video-repository docker compose up -d --build
```

本地 Compose 仅绑定 `127.0.0.1:8765`。容器以 UID 10001 运行，挂载的材料需要该用户可读写，目录需要可遍历（Linux 可用 `sudo chown -R 10001:10001 /path/to/materials` 设置专用材料目录）；不要把材料打入镜像或提交到 Git。

## 从工作机发布资料（推荐）

本地需要 Python 3.10+、Git、rsync 和 SSH；服务器需要 Python 3.10+、rsync，接收端使用 Linux `flock`。无需 pip 安装、服务器常驻进程或调整网站部署。上传工具和规则保存在本仓库，各工作机 clone/pull 后共用。

首次配置：

```sh
cd ~/app/shizhi
cp publish.example.json publish.local.json
# 修改 source（本机材料根目录）、destination（服务器绝对路径）和 SSH 配置。
python3 scripts/publish.py --dry-run
python3 scripts/publish.py
```

`publish.local.json` 被 Git 忽略，每台机器各自配置。命令可在任意目录执行，默认读取脚本所在仓库的 `publish.local.json`；`--config /path/to/config.json` 可切换配置，`--source` 和 `--destination` 可以临时覆盖。source 支持 `~`，相对路径相对于执行命令时的当前目录；服务器路径必须为绝对路径。

建议在各工作机的 `~/.ssh/config` 配置同名别名，使用自己的密钥：

```sshconfig
Host shizhi
    HostName 123.56.248.107
    User root
    IdentityFile ~/.ssh/你的服务器密钥
    IdentitiesOnly yes
    BatchMode yes
    ConnectTimeout 15
```

然后配置 `"destination": "shizhi:/root/docker/main/shizhi/data"`。也可以直接使用 `user@host:/absolute/path`，并在 JSON 的 `ssh_options` 数组中填写 SSH 参数，如 `["-i", "/absolute/path/to/key", "-o", "IdentitiesOnly=yes"]`。密钥路径使用绝对路径，密钥与口令不放进仓库。首次连接先手动运行 SSH，确认服务器主机指纹。

日常命令：

```sh
# 只读比对：列出新增和冲突，不创建远程临时文件
python3 scripts/publish.py --dry-run

# 发布一个视频（含分 P）、视频合集或 kb- 资料集
python3 scripts/publish.py --only BV144nc6KEA4

# 核对冲突后，明确覆盖该资料集中的不同内容
python3 scripts/publish.py --only BV144nc6KEA4 --overwrite
```

### 目录协议与筛选

本地材料根目录和服务器 `data/` 使用相同的相对路径。

| 类型 | 路径 |
| --- | --- |
| 独立单 P | `up-<mid>/<BV>/` |
| 同一 BV 的多个 P | `up-<mid>/<BV>/P01/`、`P02/` |
| 合集单 P | `up-<mid>/season-<合集 ID>/03_<BV>/` |
| 自建资料集 | `kb-<标识>/`，可包含分讲次 |

`mid` 为主投 UP 主标识，联合投稿也归到主投账号。先判分 P，再判合集。合集单 P 的序号是完整列表中的位置。公开书架将同一合集显示为一个条目，阅读页按原序号切换已有分集。可在合集根目录放置 `season.json`（`{"title":"合集名称"}`）。发布时会同步该文件。每集原有的 BV 阅读和下载链接继续可用，上传仍选择具体视频。

合集可关联已发布的补充笔记。在 `season.json` 中添加 `"supplements":["kb-资料标识"]`，按阅读顺序列出资料集 ID。补充笔记统一排在「选择分集」末尾，书架只展示其所属合集，原笔记阅读链接转入合集；合集分集数、视频讲义数与完整度仅按官方视频成员计算。

默认 [`.shizhiignore`](.shizhiignore) 允许 PDF、`metadata.json`、`cover.jpg/png/webp` 和 `transcript.jsonl`。发布跳过符号链接、帧目录、音视频、脚本和构建缓存。`--only` 接受 BV、`kb-标识`、`up-<mid>` 或 `up-<mid>/season-<合集 ID>`。例如，`--only up-59807853/season-7988121` 发布 Agentic Infra 已归档的子集。

在材料根目录创建 `.shizhiignore` 可追加 Git 忽略规则。模式匹配材料的相对路径。

```gitignore
!*.md
up-202224425/season-8942017/09_BV144nc6KEA4/
**/*draft*.pdf
!up-18053089/BV16M4m1m7YP/P01/final-draft.pdf
```

忽略语法与 Git 一致：重新包含被排除目录里的文件时，也必须重新包含其父目录。`--ignore-file /path/to/rules` 可指定另一个覆盖规则文件。默认不上传 ZIP、TeX、预览图片或任意下载 JSON。

上传前会把元数据裁剪为页面需要的 `title`、`owner.name`、`pages[].page/part`，本地原文件不改动。远程已有完整元数据时按这些显示字段比较，等价则保留原文件，不会仅因裁剪产生冲突。

### 自定义合集

材料根目录中的 `collections/custom-<UUID>.json` 定义主题合集，UUID 为 32 位小写十六进制。示例清单如下。

```json
{"title":"Lauren Tan","sort":"pubdate","members":["BV1q1nd6rEt5","BV157HF67Esd"]}
```

成员引用 BV，可跨 UP 主、引用官方合集成员或包含多 P 投稿。书架合并独立成员的展示，阅读页按 B 站投稿时间从早到晚排序。时间相同用 BV 排序，未知时间放在末尾，未发布的视频会标明状态。原有 BV 链接可直接打开材料。

全库发布包含合集清单。用 `scripts/publish.py --only custom-<UUID>` 可单独发布清单，已存在的不同版本先预览，再用 `--overwrite` 更新。发布从本地元数据补充投稿时间，也接受清单中的 `pubdates` 字段。导出包含合集清单及已知投稿时间。

### 多机器与发布行为

所有机器按同一协议向服务器增补资料。服务器核对每个 BV 只有一个归档位置。作者或合集排序变化时，先核对并迁移已发布目录，再发布更新。发布比较 SHA-256，相同文件跳过；不同内容默认报告冲突并返回退出码 2，核对后可用 `--overwrite` 覆盖。其他设备和网页已有的文件继续保留。

rsync 只传输新增或明确覆盖的文件，先写到 data 内隐藏的 `.shizhi-publish/<随机标识>/`。上传后，接收端在排他锁内重新检查冲突、校验内容，再逐文件原子替换。两台工作机的最终发布会串行执行；这是逐文件完整替换，不是整批目录事务。网页上传和手动 SCP 不参与这把锁，发布同一路径时请避免同时编辑。

上传中断会尝试清理本次临时目录；SSH 失联或进程被强制终止可能留下对应临时目录，不影响书架，连接恢复后可清理该次随机标识目录，勿删除仍在使用的目录或锁文件。下次运行会重新比较，已经完成的相同文件跳过。

SSH 账户必须能写入目标目录。以 root 发布时，新目录和新文件默认归属 `10001:10001`（可通过配置 `owner` 修改），目录权限 755、文件权限 644，方便容器继续网页上传；非 root 发布保持当前账户所有权，需要事先配置容器读写权限。已有目录的权限不会被递归改写。目标目录必须预先存在，也可用本地绝对路径作为目标进行离线验证。

发布完成后刷新网页即可查看，不需要重启容器或重建镜像。`--dry-run` 遇到冲突也会退出 2；可加 `--overwrite --dry-run` 预览计划中的覆盖，但仍不写入目标。


## 导出阅读材料

```sh
python3 scripts/export_data.py \
  --source /path/to/video-repository \
  --output /tmp/shizhi-data.tar.gz
```

导出程序只读取协议规定的 BV、合集单 P 和 `kb-…` 材料目录及支持的分 P 子目录中的 `metadata.json` 和阅读器允许的材料类型（PDF、文本、字幕、图片、TeX、ZIP）；不递归复制帧目录、音视频、脚本、缓存或符号链接。解压到材料目录后刷新页面即可读取。ZIP 若为已有讲义材料包会原样保留，包内内容不由导出程序筛选。

## 服务器 Docker + Nginx

站点：**https://kb.omnibbfb.top**。服务器已将拾知并入 `~/docker/main/` 的现有服务栈，统一使用主 Compose 和 Nginx：

```text
~/docker/main/
├── docker-compose.yml                  # nginx、shizhi 及其他现有服务
├── .env                                # SHIZHI_IMAGE 等全局配置（权限 600）
├── shizhi/
│   ├── .env                            # 仅上传口令 SHIZHI_UPLOAD_TOKEN（权限 600）
│   └── data/BV…/ 或 kb-…/              # 独立持久化阅读材料
└── nginx/conf/omnibbfb.top.conf          # 已包含 kb.omnibbfb.top 的 HTTP/HTTPS server
```

`deploy/compose.server.yaml` 是供合并到主 `docker-compose.yml` 的服务片段；`deploy/kb.omnibbfb.top.conf` 是供合并到现有 `nginx/conf/omnibbfb.top.conf` 的站点片段。服务器已归档原 `compose.shizhi.yaml` 和独立站点文件，日常管理使用同一个入口：

```sh
cd ~/docker/main
docker compose config --services
docker compose ps
docker compose up -d --no-deps shizhi
docker compose logs --tail 100 shizhi
docker compose restart shizhi
```

根目录 `.env` 负责选择拾知镜像，`shizhi/.env` 通过服务的 `env_file` 提供上传口令。无需额外指定 `-f` 或 `--env-file`。容器以原有 `nginx_net` 网络连接共享 Nginx，材料挂载仍为 `./shizhi/data:/data`，容器仅向网络内暴露 8765。

服务器已有 `*.omnibbfb.top` 通配符证书，复用 `/etc/letsencrypt/live/omnibbfb.top-0002/`。DNS A 记录指向 **123.56.248.107**，证书续期沿用现有流程。

构建镜像并传到服务器（以下标签只是示例，升级时使用新的唯一标签）：

```sh
docker build -t shizhi:20261029-pdf-fonts .
docker save shizhi:20261029-pdf-fonts | gzip > /tmp/shizhi-image.tar.gz
scp -o IdentitiesOnly=yes -i ~/.ssh/ecs_123_56_248_107_ed25519 \
  /tmp/shizhi-image.tar.gz root@123.56.248.107:/tmp/
```

服务器加载新镜像后，修改 `~/docker/main/.env` 中的 `SHIZHI_IMAGE` 再更新服务：

```sh
cd ~/docker/main
docker load -i /tmp/shizhi-image.tar.gz
# 修改根目录 .env 中的 SHIZHI_IMAGE=新镜像标签。
docker compose config --quiet
docker compose up -d --no-deps shizhi
```

回滚时将根目录 `.env` 的镜像标签改回旧值，再执行同一条 `up` 命令。`/healthz` 提供轻量存活检查，`/api/videos` 可检查材料目录。调整主 Nginx 配置后执行：

```sh
docker compose exec nginx nginx -t
docker compose exec nginx nginx -s reload
```

材料需要初次导入时，将导出包解压到 `shizhi/data/`，执行 `chown -R 10001:10001 shizhi/data`；日常更新通过 SCP 或网页上传，无需重建镜像。解压会覆盖同名文件，不删除源端已删除的文件；先保留备份，避免用旧快照覆盖新的上传。

阅读和下载免登录；网页写入需要上传口令。口令不进入 URL、Git、镜像或浏览器持久存储。

## 网页上传与 SCP

上传页：**https://kb.omnibbfb.top/upload**。选择已有资料集，或填写新资料集名称；支持多文件和选填讲次（例如 `P01`）。填写上传口令后提交。单文件上限 **128 MB**，同名文件返回冲突并保留原文件；传输中断时清理临时文件，完整写入后才出现在目录中。ZIP 保留为下载材料，不自动解压。口令未配置时上传返回 503，阅读仍正常。

首次部署已生成随机口令，保存在本机 `~/app/shizhi/.env` 和服务器 `~/docker/main/shizhi/.env`，均为权限 600，且被 Git 忽略。轮换口令：修改服务器 `~/docker/main/shizhi/.env` 中的 `SHIZHI_UPLOAD_TOKEN`，再运行 `docker compose up -d --no-deps shizhi` 重新创建服务；同时更新本机口令备份。

网页新建的资料集使用 `kb-<随机标识>/metadata.json`，名称保存在该文件。SCP 可以直接写入协议规定的材料目录。合集单 P 的网页上传应将讲次留空。

```sh
scp -o IdentitiesOnly=yes -i ~/.ssh/ecs_123_56_248_107_ed25519 \
  ./新笔记.pdf root@123.56.248.107:/root/docker/main/shizhi/data/up-202224425/season-8942017/09_BV144nc6KEA4/
```

也可以新建通用资料集 `kb-my-notes/`（以 `kb-` 开头，后接字母、数字、下划线或短横线），直接上传 PDF/Markdown；无元数据时使用目录名展示。若通过 root/SCP 新建目录，完成后执行 `chown -R 10001:10001 ~/docker/main/shizhi/data/kb-my-notes`，使网页端可以继续向其中上传。刷新网页即可看到新文件。

这两种方式写入同一宿主机目录；更新程序、重建镜像或重建容器不会删除材料。不要在有新上传后用旧快照覆盖整个目录；备份请同时保存材料目录和口令配置。

## 页面与 PDF 加载性能

目录列表每次请求仍实时扫描文件；体积较大的 `metadata.json` 只在文件标识、大小或纳秒修改时间发生变化时重新解析，并且仅在进程内保留标题、作者和分 P 名称。服务启动时预热这些显示字段，没有持久索引，SCP 或网页上传的新材料仍立即可见。

静态资源和阅读材料提供 ETag、Last-Modified 与重新验证缓存，未变更时返回 304，无需重传文件；变更后会获取新内容。HTML/API 不缓存。服务器 Nginx 对 JavaScript、CSS、JSON 等开启 gzip；PDF 保持原始字节和 Range 读取，避免影响分段加载。

## CI/CD 与镜像发布

`.github/workflows/ci.yml` 在 push / PR 时执行 Python 3.10、3.13 业务与部署测试、JavaScript 语法检查、Chrome 嵌入字体回归、Compose 校验、镜像构建和临时材料上的上传/阅读隔离检查。字体检查主动模拟浏览器缺少新 JavaScript API 的情况，避免字体修复回退。

主分支检查通过后，用 GitHub 内置 `GITHUB_TOKEN` 将这个已验证镜像发布至 `ghcr.io/omnibbfb/shizhi`，按固定摘要自动更新服务器；PR 不发布，`v*` 标签仍可发布版本镜像。设置一次生产部署授权后，日常只需：

```sh
git push origin main
```

拾知使用独立受限 SSH key，仅更新 `shizhi` 服务，保留材料和上传口令。部署前等待上传空闲并备份，失败恢复镜像但不覆盖新材料。详见 [自动部署说明](deploy/cicd.md)；[查看流水线](https://github.com/OmniBBFB/shizhi/actions/workflows/ci.yml)。

## 检查与结构

```sh
python3 -m unittest discover -s web/tests -v
python3 -m unittest discover -s tests -v
node --check web/static/pdf-reader.mjs
node --check web/static/upload.js
# 可选：用现有材料验证真实 PDF 阅读功能
CHROME_PATH=/path/to/chrome \
  PUPPETEER_MODULE=/path/to/puppeteer-core \
  TEST_BASE_URL=http://127.0.0.1:8765 node web/tests/pdf-reader.browser.mjs
```

- `web/material_paths.py`：定义发布、导出和服务器共用的材料路径。
- `web/model.py`：实时读取材料和解析公开 BV 文件链接。
- `web/controller.py`：阅读路由、上传鉴权、健康检查和 PDF Range 流。
- `web/uploads.py`：挂载目录中的受限上传、完整文件发布与同名保护。
- `web/view.py`、`web/static/`：页面和完整离线 PDF.js 资源。
- `scripts/export_data.py`：导出可部署材料。
- `deploy/`：供合并进服务器主配置的 Compose/Nginx 片段，以及当前部署与性能记录。

PDF.js 为第三方 Apache-2.0 资源，许可证及来源保留于 `web/static/vendor/pdfjs/`。阅读器实现细节见 [web/README.md](web/README.md)。
