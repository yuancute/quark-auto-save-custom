# quark-auto-save-custom

从实际 NAS 运维中剥离出的 `quark-auto-save` 独立定制镜像项目，基于官方 Docker Hub 镜像 `cp0204/quark-auto-save:latest` 自动构建并发布 `linux/amd64` + `linux/arm64` 多架构镜像到 Docker Hub（`syz789654/quark-auto-save-custom:latest`）。

以后在任何一台新 NAS 上搭建，只需复制本仓库的 [`docker-compose.yml`](docker-compose.yml) 和 `.env` 即可免源码一键部署（原生支持 NAS 检测更新）。

## 包含的 5 项核心增强

| 文件（对应容器 `/app/`） | 定制内容 |
| --- | --- |
| `overlay/app/templates/index.html` | 快捷任务弹窗、5 类影视模板（电影/电视剧/综艺/动漫/儿童）、源目录单文件勾选、选好目录后自动识别并推荐正则规则、搜索结果复用 |
| `overlay/app/run.py` | PanSou / CloudSaver 搜索源容错隔离、正则预设/自动识别/改名预览接口、勾选文件保存接口 |
| `overlay/quark_auto_save.py` | 定时及手动运行在夸克无新增文件时自动补齐 OpenList/Alist 本地缺失文件、`selected_fids` 勾选转存支持 |
| `overlay/regex_presets.py` | 13 套内置正则预设、21 个命名变量（含 8 个扩展变量）、按目录文件名智能识别规则 |
| `overlay/plugins/alist_sync.py` | OpenList/Alist 同步插件：相对/完整校验路径容错、空响应与 HTTP 异常保护、本地已有文件去重 |

## 便携部署（复制到任意 NAS 直接用）

1. 复制 `docker-compose.yml` 与 `.env.example`（重命名为 `.env`）到目标 NAS；
2. 按目标机器修改 `.env` 中的 `DATA_ROOT`、`MEDIA_ROOT`、`PUID`、`PGID`、`CLASH_PROXY`；
3. 可选：首次启动前将 `templates/quark_config.init.json` 复制为 `${DATA_ROOT}/quark-auto-save/config/quark_config.json`（已内置 13 套正则预设与 `http://pansou:8888`、`http://openlist:5244/` 内网地址）；
4. 启动：
   ```bash
   docker compose up -d
   ```

> GitHub Actions 需在仓库 Settings → Secrets 中配置 `DOCKERHUB_USERNAME`（`syz789654`）与 `DOCKERHUB_TOKEN` 以自动推送多架构镜像到 Docker Hub。

## 本地开发与回归测试

```bash
# 宿主机 Python + Node UI 回归测试
bash tests/run_tests.sh

# 本地源码构建镜像
docker compose -f docker-compose.build.yml up -d --build
```
