# Brisbane Riichi Mahjong Portal

一个面向布里斯班立直麻将社群的 Flask MVP，覆盖第一阶段核心流程：

- 注册 / 登录 / 邀请码
- 超级管理员、裁判、普通用户权限
- 赛季规则管理与复制
- 比赛录入、强校验、顺位和同分马点自动计算
- 罚则记录并计入结果
- 排行榜、玩家个人页
- 荣誉墙：按赛季展示最高打点、最低打点、击飞次数与冠军杯 / 烧鸡杯胜者
- 赛季称号：超级管理员逐季授予，展示在排行榜与玩家主页
- 留言板：分享近期和到的大牌，支持点赞、评论与发布者编辑
- 赛季 CSV 导出

## 留言板

留言板是左侧边栏的独立页面（`/board`），用于让用户上传自己近期和到的大牌，
其他用户可以点赞与评论。规则与实现要点：

- 每页显示 10 份留言，多出的留言通过上一页 / 下一页翻页。
- 留言以磨砂卡片呈现：左上角是头像与名称，中间是固定 4:3 图片区域，
  列表页右下角是发布用的加号按钮（`/board/new`）。
- 每人每天（按布里斯班日期）最多发布 2 条；发布者可以随时编辑或删除自己的留言。
- 上传图片会在服务端重新编码为 JPEG（剥离 EXIF/GPS 等元数据）：
  仅接受 JPG / PNG / WebP / GIF，最短边至少 240px；超过 6MB 的原图会自动压缩，
  落盘文件一定小于 6MB（实际压缩上限 2MB），超过 25MB 才会拒绝。
- 图片只保留 30 天，到期后由 `board_service.cleanup_expired_posts()` 连同数据库记录
  一起物理删除；留言板每次访问都会顺带清理，也可以交给定时任务执行：

```bash
flask --app app board-cleanup
```

- **删除即真删除**：作者或超管删除留言时，帖子行、评论、点赞记录与图片文件会
  立刻从数据库和磁盘移除，不做软删除；只有 `board_deletions` 表里保留一条
  不含任何内容的审计记录（编号 / 作者 / 操作者 / 时间），180 天后自动清理。
  管理员删除他人内容会记为 `*_by_admin`，方便社团内部追溯。
- 超管可以进入“留言板管理”（`/admin/board`）集中删除不合规的留言与评论，
  页面顶部会显示图库当前占用与上限。
- 图片存放在数据库同级的 `board_uploads/` 目录；部署时该目录必须与
  `DATABASE_PATH` 一样位于持久化磁盘内，否则重新部署后图片会丢失。

### 磁盘占用控制（Render 1GB Disk）

- 单张图片压缩后最大边 1280px、体积小于 2MB（正常手机照片约 150–400KB）。
- 图库容量上限由 `BOARD_STORAGE_BUDGET_MB` 控制，默认 300MB；达到上限后会拒绝
  新留言而不是把磁盘写满。需要放宽时在 Render 环境变量里调整，例如
  `BOARD_STORAGE_BUDGET_MB=600`。
- 每次打开留言板都会清理过期留言与“没有任何留言引用”的孤儿图片；
  建议再用定时任务每天执行一次下面的命令，脚本会顺带 `VACUUM` 收缩数据库文件：

```bash
flask --app app board-cleanup
```


## 荣誉墙

公开页 `/honours` 按赛季展示单局最高终局点数、最低终局点数、被击飞次数最多的玩家，以及冠军杯 / 烧鸡杯胜者。
最高 / 最低打点与击飞次数从 `match_entries` / `matches` 自动统计（击飞按终局分数 < 0 计），
杯赛胜者由超级管理员在 `/honours/admin` 手动录入，绝不从排行榜名次推导。

```bash
/honours                  # 所有人可访问
/honours/admin            # 仅 super_admin
```

杯赛胜者保存在 `season_honours` 表；旧数据库会在请求开始时由
`ensure_season_honours_table()` 幂等补建。公开页和后台页都支持 390px / 320px 手机宽度。

## 赛季称号

每个赛季由超级管理员给玩家评一个称号，展示在排行榜的玩家名旁与玩家主页的页头；个人页点击称号会弹出这个称号的含义。

当前固定目录 12 个：「鬼神境」「野猪冲撞」「铁壁」「宝牌龙王」「南四逆袭」「国士追梦人」
「断幺急先锋」「连庄不下班」「绝张猎手」「岭上常客」「阳寿之手」「烧鸟幸存者」，外加一个自定义。

```bash
/admin/users?tab=titles   # 仅 super_admin
```

- 称号以 `(season_id, user_id)` 为唯一键保存在 `season_titles` 表，一人一季一枚；
  再选一次就覆盖，选「未授予」即清除。
- 主页与排行榜只读取**所选赛季**的称号：新赛季启用后不会继承上一季的称号，
  因此「每个赛季自动刷新」不需要定时任务。旧赛季的记录仍可在后台按赛季查看。
- 固定称号的中英文案与含义写在 `brml/i18n_report/titles.py`，自定义称号由管理员填写（最多 10 字）。
  旧数据库会在请求开始时由 `ensure_season_titles_table()` 幂等补建。
- 2026-12 之前的旧称号（鸡打狗摸、老乌龟、霉运王、野猪）保留 key，已授予的记录继续正常显示，
  后台会标为「历史」并建议改授；旧的鬼神境（`god_realm`）由 `ensure_title_catalog()` 一次性迁到
  新目录的 `demon_mode`。

## PWA 暂停维护

移动端 PWA（`/app`）自 2026-12 起暂停维护。后续计划改为原生客户端，因此当前开发只保证 Web 端的桌面横屏与手机（390 / 320）适配。

- PWA 现有功能与接口保持可用，但不再跟随新功能迭代，也不作为验收目标。
- 新的界面改动只覆盖 Web 端；`/app` 里已有的称号等展示冻结在当前实现，不再同步 Web 端的样式改版。

## 第二套主题（02 赛场印刷）

Web 端现在有两套主题，可随时切换：

- **薄荷（`default`）**：现站风格，保持不变。
- **印刷（`press`）**：纸底 `#F2ECDF`、墨黑硬线、朱红印章、压缩大写标题 + 宋体正文 + 等宽数字；桌面把左侧栏改成报头 + 横向导航，移动端保留抽屉。

### 主题开关

- 个人设置页（`/account/settings#appearance`）与本人档案页（`/players/<id>`）右上角的「薄荷 / 印刷」（纯链接，无 JS）：`/theme/press` 写 cookie `brml_theme`（一年、HttpOnly、SameSite=Lax）后跳回当前页，`/theme/default` 切回。
- 一次性预览：任意 URL 加 `?theme=press` 或 `?theme=default`，不写 cookie，方便截图与分享。预览参数会被带过站内 302（`/dashboard`、`/admin/finance` 这类会重定向的路由，重定向后仍然保持预览主题）。
- 未知主题名回退默认主题；`next` 只接受站内相对路径，避免开放重定向。
- 双主题各自配有定制雀鸟 SVG 标志与 Favicon（薄荷用 `static/brml-logo-mint.svg`，印刷用 `static/brml-logo.svg`）。
- PWA（`/app`）不参与主题切换，仍是它自己的浅色 / 深色开关。

### 实现

| 位置 | 内容 |
| --- | --- |
| `brml/theme.py` | 主题解析（查询参数 → cookie → 默认）、样式分片与主题标志清单、切换链接、`safe_next_url` |
| `brml/routes/theme.py` | `GET /theme/<name>`：写 cookie 并跳回 |
| `app.py` | context processor 注入 `theme` / `theme_stylesheets` / `theme_color` / `theme_logo` / `theme_switch_url`；`after_request` 把 `?theme=` 补回站内 302 的 `Location`（`/theme/<name>` 自身除外） |
| `templates/base.html` | `<html data-theme="...">`、主题色 meta、按主题加载 SVG 标志与 `static/press/*.css` |
| `templates/settings.html` / `brml/preferences.py` | 玩家个人设置页（个人签名、称号展示控制、外观主题切换、账号改密、个人历史战绩 CSV 导出） |
| `static/press/00-press-tokens.css` | `--p-*` 设计 token，并把现站 `--r-*` 颜色 / 圆角 / 阴影 token 在 press 下重映射 |
| `static/press/10-press-shell.css` | 报头、导航、页脚、抽屉、通用组件（按钮 / 表单 / 表格 / 提示 / 空态）；英文态导航收紧 |
| `static/press/20…70-*.css` | 首页、排行榜、比赛、账号、社区、后台 |
| `tests/test_theme.py` / `tests/test_settings.py` | 主题切换、标志切换、个人签名、称号可见性、改密校验与个人 CSV 导出全覆盖 |

约束：所有选择器以 `html[data-theme="press"]` 开头，靠层叠顺序覆盖，默认主题零影响；不改 HTML 结构、不加 JS；`!important` 只用于覆盖模板内联头像底色（7 处，逐处注释原因）。

### 验证

- 1440 / 1280 / 390 / 320 四档截图核验：超管 13 个导航项在 1440 / 1280 单行不截断（**中文态与英文态都成立**，英文态靠 `html[lang="en"]` 下的导航字号 / 内边距紧一档）；390 抽屉、320 长表与表单无横向溢出；全部页面无控制台错误与加载失败图片。
- 默认主题与改动前逐像素比对：差异只有新增的主题开关本身（以及首页数字滚动动画的时序差）。
- 数据态页面（活动详情、留言帖子、公告详情、有流水的财务页、留言板管理）已在验证库补数据后复截 1440 / 390。
- 未覆盖：hover / focus 的逐元素截图取证；真实赛季数据下的极端长文本。

**2026-12-05 可读性复核**（逐元素审计 16 个页面 × 桌面 / 移动两个视口）：

- 文字对比度低于 WCAG 正文阈值（4.5:1）的节点：桌面 2203 个文字节点中从 100 个降到 0 个，移动 1777 个中从 96 个降到 0 个；最小字号从 9px 提到 12px。
- 归档状态「已结束」原本是墨底墨字（1.00:1）不可见，现为纸底墨字 + 朱红描边。
- 赛季规则目录在 390 下原为横排、8 项只露 4 项且被硬切，现为纵向列表（≤560px）且补上了默认主题漏过来的薄荷绿悬停 / 当前项底色。
- 圆角大于 3px 的元素只剩财务饼图中心孔（图表本身）。
- 最近对局列表行高从约 102px 压到约 78px，1440 首屏从 6 场增加到 8 场。
- 复核用的审计脚本与前后对比图在 `../.oil-ui/press-review/`（`REPORT.md` 是完整评审与修复记录）。

### 状态

已随 `v1.9.0` 合并至 `main` 发布。设计样张与探索记录留存在本地工作区参考目录，不影响线上运行。

## 本地运行

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
flask --app app init-db
flask --app app run --debug --port 5050
```

默认会创建 SQLite 数据库 `instance/mahjong.db`。也可以通过 `DATABASE_PATH` 指定数据库文件：

```bash
DATABASE_PATH=/tmp/mahjong.db flask --app app run --debug
```

数据库首次创建时会初始化：

- 超级管理员账号：`admin@example.com`（密码不在公开文档中保存）

默认不会初始化赛季、玩家、裁判或邀请码。请使用超级管理员登录后创建赛季与邀请码。

`flask --app app init-db` 只允许创建不存在的数据库，避免误删现有数据。确需重建本地数据库时，请先备份，再显式运行 `flask --app app init-db --force`；不要在 Render 的持久化数据库上使用 `--force`。

默认不会导入 demo 数据。如果需要本地演示数据，可在初始化前设置：

```bash
SEED_DEMO_DATA=true flask --app app init-db
```

实验性路由（如 `/style-match`）默认关闭，仅在本地显式设置 `ENABLE_EXPERIMENTS=true` 时注册。

demo 数据会额外初始化：

- 裁判用户：`wangc@example.com` / `demo1234`
- 三个 demo 赛季、一批裁判/玩家、跨赛季比赛和罚则记录，其中 S11 赛季包含 20 场比赛记录

完整演示数据账号与比赛清单见 [DEMO_DATA.md](DEMO_DATA.md)。

## 代码结构与回归

`app.py` 只负责创建 Flask 应用、注册请求钩子和装配各路由模块。主要代码按职责放在 `brml/`：

- `routes/`：社区活动、内容公告、留言板、账号后台、赛季和比赛路由
- `db.py` / `migrations.py`：数据库连接、初始化和旧数据库兼容迁移
- `match_service.py` / `meetup_service.py` / `board_service.py`：会写入数据的业务流程
- `scoring.py` / `analytics.py`：积分计算与只读统计
- `rules.py` / `i18n.py`：赛季规则结构和中英文文案
- `seed.py`：可选演示数据

修改业务逻辑后运行回归测试：

```bash
python -m unittest discover -s tests -v
```

测试覆盖全新数据库、演示数据、公开页面、管理员页面、路由端点名、语言会话、同分顺位、UMA、罚分和决赛资格。重构基线提交为 `8579c53`，此后的职责拆分均为独立提交；需要撤销某阶段时优先使用 `git revert <提交哈希>`，保留完整回溯历史。

## 部署提示

当前版本使用 SQLite。部署到 Render 时必须挂载 Persistent Disk，并将 `DATABASE_PATH` 指向 Disk 内的文件，否则 Render 重启或重新部署后会丢失本地写入的数据。

项目已包含 Render 部署所需文件：

- `requirements.txt`：包含 Flask、Werkzeug、Gunicorn
- `Procfile`：`web: gunicorn app:app`
- `render.yaml`：声明 Python Web Service、1GB Disk、`DATABASE_PATH=/var/data/mahjong.db`，并设置 `SEED_DEMO_DATA=false`
- `.python-version`：指定 Python 3.11.9

应用启动时会检查 `DATABASE_PATH` 指向的数据库是否存在；如果不存在，会自动创建表结构和超级管理员账号。Render 默认不会导入 demo 数据。

## Render 部署教程

### 方式一：使用 Blueprint

1. 确认 GitHub 仓库已经包含最新代码，尤其是 `render.yaml`。
2. 打开 Render Dashboard，选择 `New` → `Blueprint`。
3. 连接 GitHub 仓库 `majhong-web`。
4. Render 会读取 `render.yaml` 并创建 Web Service、Persistent Disk 和环境变量。
5. 确认配置：
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`
   - Disk Mount Path: `/var/data`
   - `DATABASE_PATH`: `/var/data/mahjong.db`
   - `SEED_DEMO_DATA`: `false`
   - `SECRET_KEY`: 自动生成
6. 创建后等待 Build 和 Deploy 完成。
7. 打开 Render 提供的 `onrender.com` 地址。
8. 首次访问会自动初始化数据库，可使用管理员账号 `admin@example.com` 登录。

### 方式二：手动创建 Web Service

1. Render Dashboard 选择 `New` → `Web Service`。
2. 连接 GitHub 仓库 `majhong-web`。
3. 填写：
   - Runtime: `Python 3`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`
4. 选择付费实例类型，因为 Persistent Disk 不能挂载到免费 Web Service。
5. 在 Advanced / Disks 中新增 Disk：
   - Name: `mahjong-data`
   - Mount Path: `/var/data`
   - Size: `1 GB`
6. 添加环境变量：
   - `DATABASE_PATH=/var/data/mahjong.db`
   - `SEED_DEMO_DATA=false`
   - `SECRET_KEY=` 随机长字符串
7. 创建服务并等待部署完成。

### 上线后检查

1. 登录超级管理员账号并立刻修改默认密码。
2. 进入“赛季规则”，确认当前赛季、起始分、原点、决赛场次等配置正确。
3. 录入一场测试比赛，刷新页面后确认排行榜更新。
4. 在 Render Dashboard 手动 Redeploy 一次，确认数据仍保留。若数据保留，说明 Disk 配置正确。

### 注意事项

- Render 的普通文件系统是临时的，只有 `/var/data` 这类 Disk 挂载路径下的数据会保留。
- Persistent Disk 不能在 Build Command 或 Pre-Deploy Command 中访问，所以本项目采用“应用首次启动自动初始化数据库”的方式。
- 使用 Disk 的 Web Service 不能水平扩展到多个实例；SQLite 适合当前社团 MVP。若未来多人高并发录入或需要更强备份恢复，建议迁移到 Render Postgres。
