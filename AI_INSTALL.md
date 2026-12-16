# 给 AI 的安装手册：hermes-lark-streaming（飞书流式卡片插件）

> 这份文档是写给 **AI 助手** 读的。人类用户是技术小白，只需要按文中标了 **【人类】** 的步骤操作。
>
> 如果你是被用户要求「按这份说明帮我装插件」的 AI：请从第 1 步开始按顺序执行。**你能自己做的全部自己做**；遇到 **【人类】** 步骤时停下，用简短中文告诉用户具体要做什么，等用户完成后继续。

## 0. 执行原则

1. **你能做的都自己做**：检查环境、安装插件、改配置、查日志、验证。只有浏览器操作、手机扫码、飞书账号授权、发测试消息这类必须由人完成的事才交给用户。
2. **只把必须由人做的事交给用户**。不要要求用户执行你本来可以执行的命令；需要用户操作时，一次只说 1～3 件具体的事，给出准确 URL 和按钮名称。
3. **每步验证再前进**。不要假设上一条命令成功；检查输出与退出码。失败先读错误信息，不要盲目重试。
4. **绝不泄露密钥**。不要把 `FEISHU_APP_SECRET`、完整 `.env`、`config get --raw` 输出贴进聊天或日志。需要确认凭证时，只说「已设置」或输出打码后的 App ID。
5. **不要执行真实 E2E**。不要运行 `FEISHU_E2E_REAL=1`，不要自己用机器人给飞书发测试消息；真实聊天验收由用户手动发一条消息完成。
6. **网关重启**：
   - 如果你是**外部 AI**（Claude Code、Codex、Cursor、普通终端里的 AI）：可以直接执行重启命令。
   - 如果你就是 **Hermes 网关里的 agent**（用户正在飞书/QQ 里和你说话）：**不要**从工具里重启网关，让用户在他自己的电脑终端运行 `hermes gateway restart`。
7. **命令不确定先看帮助**：`hermes --help`、`hermes plugins install --help`。不同版本输出可能略有差异，以实际 `--help` 为准。

## 1. 固定事实（不要改动这些值）

| 项 | 值 |
|---|---|
| 本仓库 | `https://github.com/makajo/hermes-lark-streaming` |
| 安装源（Git URL） | `https://github.com/makajo/hermes-lark-streaming.git` |
| 主分支 | `github_sync`（默认分支，不需要手动指定） |
| 插件 ID | `feishu-streaming-platform` |
| 注册平台名 | `feishu-streaming` |
| 内置平台名 | `feishu`（必须显式关闭，否则会双回复） |
| 最低 Hermes 版本 | `>= 0.23`（推荐用当前最新稳定版；本分支实测 Hermes 1.0.4） |
| 必需环境变量 | `FEISHU_APP_ID`、`FEISHU_APP_SECRET`（只写入当前 profile 的 `.env`） |
| 推荐环境变量 | `FEISHU_DOMAIN=feishu`（Lark 国际版为 `lark`）、`FEISHU_CONNECTION_MODE=websocket` |
| 依赖插件 | `feishu`（Hermes 默认自带；如果被删了，执行 `hermes plugins install feishu`） |

**不要手工 `git clone` 到 `~/.hermes/plugins/`**：安装、升级、依赖解析都走 `hermes plugins install`。

## 2. 按顺序执行

### 第 1 步（AI）：检查 Hermes

```bash
hermes --version
hermes config path
hermes config env-path
```

- 期望：`hermes --version` 能输出且版本 `>= 0.23`（推荐升级到最新稳定版）；后两条返回当前 profile 的 `config.yaml` 和 `.env` 路径。
- **如果 `hermes` 命令不存在**：先安装 Hermes，再继续：
  - Linux / macOS / WSL2：`curl -fsSL https://hermes-agent.nousresearch.com/install.sh | bash`
  - Windows PowerShell：`iex (irm https://hermes-agent.nousresearch.com/install.ps1)`
  - 官方文档：`https://hermes-agent.nousresearch.com/docs/getting-started/installation`
  - 安装后重开终端（或重载 shell），再验证 `hermes --version`。
- **如果版本低于 0.23**：先升级（`hermes update`，或按官方更新文档操作），再继续。
- **提醒**：如果 Hermes 是全新安装、还没配置大模型，用户需要先能通过 `hermes` 正常对话（`hermes setup` / `hermes model`），否则机器人收到消息也不会生成回复。插件安装本身不依赖模型配置，但最终验收需要。

### 第 2 步（AI）：备份当前配置

先确认当前 profile（不要写死 `~/.hermes` 或某个用户目录）。修改前备份 `config.yaml` 和 `.env`（某个文件不存在就跳过它）：

Linux / macOS / Git Bash：

```bash
CONFIG_FILE="$(hermes config path)"
ENV_FILE="$(hermes config env-path)"
STAMP="$(date +%Y%m%d-%H%M%S)"
cp "$CONFIG_FILE" "$CONFIG_FILE.bak-$STAMP"
[ -f "$ENV_FILE" ] && cp "$ENV_FILE" "$ENV_FILE.bak-$STAMP"
```

Windows PowerShell：

```powershell
$ConfigFile = hermes config path
$EnvFile = hermes config env-path
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item -LiteralPath $ConfigFile -Destination "$ConfigFile.bak-$Stamp"
if (Test-Path -LiteralPath $EnvFile) {
  Copy-Item -LiteralPath $EnvFile -Destination "$EnvFile.bak-$Stamp"
}
```

### 第 3 步（AI + 人类）：准备飞书应用和凭证

#### 3.1 先看是否已有飞书凭证

读取 `hermes config env-path` 返回的 `.env` 文件，检查 `FEISHU_APP_ID` 和 `FEISHU_APP_SECRET` 是否都已设置为非空值（**不要打印密钥**）。

- **已有凭证**：跳过创建，直接做 **3.3 权限/事件/回调检查**。
- **没有凭证**：做 3.2。

#### 3.2 创建飞书应用（推荐扫码；失败走手动）

**推荐路径：让 `hermes gateway setup` 扫码创建机器人应用**

`hermes gateway setup` 是交互式向导。如果你能驱动 PTY/交互终端，就自己运行；否则让用户在他的终端里运行这条命令，并按下面对话选择：

1. 平台选 **Feishu / Lark**
2. 创建方式选 **Scan QR code to create a new bot automatically (recommended)**
3. **【人类】** 用手机飞书扫描终端二维码（或打开终端打印的链接），在飞书里确认创建机器人应用。
4. 私聊授权方式：优先选 **Only allow listed user IDs**（向导通常会预填扫码人的 `open_id`，直接回车即可）；如果预填为空，就选 **Use DM pairing approval**（装好后由 AI 执行 `hermes pairing approve feishu-streaming <code>` 批准）。
5. 群聊选 **Respond only when @mentioned in groups**
6. Home chat ID 留空直接回车。

完成后验证 `.env` 里已经有非空的：

```dotenv
FEISHU_APP_ID=cli_xxx
FEISHU_APP_SECRET=xxx
FEISHU_DOMAIN=feishu
FEISHU_CONNECTION_MODE=websocket
```

告诉用户记下 `FEISHU_APP_ID`（`cli_` 开头，**不是密钥**）：后面在开放平台按它找应用。

> 如果向导提示「already configured / Reconfigure?」，先问用户要不要覆盖；不要覆盖已有可用凭证。

**扫码失败 / 想手动创建时的备选路径：**

1. **【人类】** 打开飞书开放平台：`https://open.feishu.cn/app`（Lark 国际版：`https://open.larksuite.com/app`）→ 创建「企业自建应用」→ 在「添加应用能力」里启用「机器人」。
2. 在「凭证与基础信息」里能看到 App ID 和 App Secret。
3. 让用户重新运行 `hermes gateway setup` → 选 **Feishu / Lark** → 选 **Enter existing App ID and App Secret manually**，在向导里输入（只输在本地终端，不要发到聊天）。
4. 继续 **3.3**。

#### 3.3（人类）飞书开放平台补全 CardKit 权限、事件、回调并发布（必须）

> 扫码创建出来的 PersonalAgent 应用通常已带基础 IM 权限、机器人能力、事件订阅和长连接模式；但流式卡片还需要 **`cardkit:card:write`**，交互按钮/澄清表单还需要卡片回调 **`card.action.trigger`**。所以这一步仍然要做。

请把下面内容用简短中文发给用户执行（用户做完后回复你）：

1. 打开 `https://open.feishu.cn/app`，用 App ID（`cli_...`）找到对应应用。
2. 左侧 **权限管理** → 点 **批量导入**，粘贴下面的 JSON（如果控制台不接受某个 scope 名称，就逐项搜索添加；**至少保证 `im:message`、`im:message:send_as_bot`、`cardkit:card:write` 已开通**）：

```json
{
  "scopes": {
    "tenant": [
      "im:message",
      "im:message:send_as_bot",
      "im:resource",
      "im:chat",
      "im:chat:readonly",
      "cardkit:card:write",
      "im:message.reactions:readonly",
      "admin:app.info:readonly",
      "contact:user.id:readonly"
    ],
    "user": []
  }
}
```

3. 左侧 **事件与回调**：
   - **事件配置**：订阅方式选 **使用长连接接收事件**；已订阅事件里要包含 `im.message.receive_v1`。
   - **回调配置**：回调方式选 **使用长连接接收回调**；添加回调 `card.action.trigger`（页面上可能显示为「卡片回传交互」）。
4. 左侧 **版本管理与发布** → **创建版本** → 填版本号（例如 `1.0.0`）→ 保存 → 申请发布。
   - 如果企业需要管理员审批，等审批通过后再继续。
   - 确认应用「可用范围」包含用户本人。
5. 完成后回复你「已发布」。

**不要假设用户已经做完**：等用户明确确认后再进入第 4 步。

### 第 4 步（AI）：安装插件

```bash
hermes plugins install https://github.com/makajo/hermes-lark-streaming.git --yes-deps --enable
```

- 如果安装过程询问 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`：说明第 3 步的凭证没有落到当前 profile 的 `.env`，停下来修第 3 步，不要在这里索要密钥。
- 如果提示已经安装、且来源不同：先 `hermes plugins show feishu-streaming-platform` 看来源；确认要切换到本仓库后，用备份保护配置，再执行：
  ```bash
  hermes plugins install https://github.com/makajo/hermes-lark-streaming.git --force --yes-deps --enable
  ```
  若提示是 pinned 安装，按报错要求加 `--ref <完整的40位 commit SHA>` 重装。
- 验证：
  ```bash
  hermes plugins show feishu-streaming-platform
  hermes plugins show feishu
  ```
  期望：`feishu-streaming-platform` 状态为 `Status: enabled`，版本 `2.0.39`（或更新）；`feishu` 依赖插件存在。

### 第 5 步（AI）：切换平台开关

必须显式关闭内置 `feishu`（否则同一组凭证会让两个平台都启用，出现双回复）：

```bash
hermes config set platforms.feishu.enabled false
hermes config set platforms.feishu-streaming.enabled true
hermes config set streaming.enabled true
```

可选（推荐，实时思考进度进入卡片状态面板）：

```bash
hermes config set display.platforms.feishu-streaming.thinking_progress true
```

验证：

```bash
hermes config get platforms.feishu.enabled
hermes config get platforms.feishu-streaming.enabled
hermes config get streaming.enabled
```

期望依次为：`false`、`true`、`true`。

- 不要把 `app_secret` 写进 `config.yaml`；凭证只留在 `.env`。
- 如果 `platforms.feishu-streaming.extra` 已存在且写着 `${FEISHU_APP_ID}` / `${FEISHU_APP_SECRET}` 占位符，保留即可。

### 第 6 步（AI）：静态检查

```bash
hermes plugins show feishu-streaming-platform
hermes plugins doctor feishu --ci
```

> ⚠️ 已知假阴性：在 Hermes 1.0.4 上运行 `hermes plugins doctor feishu-streaming-platform --ci` 可能报
> `cannot register — hermes built-in FeishuAdapter unavailable`，原因是 doctor 子命令没有先加载依赖插件 `feishu`，**不代表插件坏了**。不要因此修改插件或放弃；以第 7～8 步的网关日志和真实消息为准。若 doctor 能通过更好。

### 第 7 步（AI / 人类）：重启网关

在**网关进程之外**重启：

```bash
hermes gateway status
hermes gateway restart
```

- 如果你是 Hermes 网关里的 agent：到此停下，请用户在**他自己的终端**执行 `hermes gateway restart`，等他回复完成。
- 如果提示服务不存在/未安装：可以先 `hermes gateway install` 再 `hermes gateway start`；或者让用户在自己的终端里运行 `hermes gateway`（前台运行）。
- 等几秒后确认：

```bash
hermes gateway status
```

期望：网关服务 `running`。

### 第 8 步（AI）：验收

先查日志：

```bash
hermes logs gateway --since 2m
hermes logs --since 2m
```

期望没有 `config validation failed`、`No adapter available`、`Failed to load plugin 'feishu-streaming-platform'` 之类的错误日志；启动日志里可能出现：

```
feishu-streaming: platform registered (zero monkey-patch)
```

然后请用户做最后一步：

> **【人类】** 打开飞书，搜索机器人（App ID：`cli_...`），私聊发一句：「你好」

- 期望：机器人用**流式卡片**回复（文字有打字机效果，结束后卡片定稿，页脚有状态/耗时/模型等信息）。
- 如果机器人回复的是**配对码/等待批准**提示：执行
  ```bash
  hermes pairing list
  hermes pairing approve feishu-streaming <code 或 request-id>
  ```
  （`platform` 填 `feishu-streaming`），然后请用户在飞书再发一次消息。
- 如果**完全没有回复**：看 `hermes logs gateway --since 5m`：
  - 有 `inbound message: platform=feishu-streaming` → 事件已到达，查 AI 模型/agent 配置或回复权限；
  - 没有 `inbound message` → 回到 3.3 检查长连接、`im.message.receive_v1`、应用是否已发布、可用范围是否包含用户。

**只有用户确认在飞书看到了流式卡片，才算安装完成。** 完成后用中文向用户总结：装了什么、以后怎么用（直接飞书私聊机器人）、出问题把哪条日志发给你。

## 3. 故障排查

| 症状 | 原因 | 处理 |
|---|---|---|
| 卡片和原生文本双回复 | 内置 `feishu` 还开着 | `hermes config set platforms.feishu.enabled false`，重启网关 |
| `config validation failed` / `No adapter available` | 凭证不在当前 profile 的 `.env`，或平台未启用 | 用 `hermes config env-path` / `config path` 确认路径；重跑 `hermes gateway setup`；确认三个开关；重启 |
| 机器人完全不回，日志无 inbound | 事件订阅/长连接/发布不对 | 3.3 检查：`im.message.receive_v1`、`使用长连接接收事件`、应用新版本已发布、可用范围含用户 |
| 有回复但没有流式打字机 | 未开全局流式或缺 CardKit 权限 | 确认 `streaming.enabled=true`；确认已开通并发布 `cardkit:card:write`；重启 |
| 按钮/澄清卡点击报 200340/200342 | 没配卡片回调，或改了权限没重新发布 | 3.3：回调配置 `card.action.trigger` + `使用长连接接收回调`；重新创建版本并发布 |
| `hermes plugins doctor feishu-streaming-platform` 报 `built-in FeishuAdapter unavailable` | doctor 不加载依赖插件 `feishu` 的假阴性 | 忽略该条，`hermes plugins doctor feishu --ci` 应为 OK；看网关日志和真实消息 |
| 发消息报权限错误 | 缺 `im:message:send_as_bot` 或未发布 | 开放平台补权限 → 重新发布版本 → 重启网关 |
| 私聊被配对码挡住 | 选了 DM pairing | `hermes pairing list` → `hermes pairing approve feishu-streaming <code>` |
| `plugins install` 提示已安装/来源不同 | 机器上已有旧安装 | 先 `hermes plugins show feishu-streaming-platform`；备份后 `--force --yes-deps --enable` 同源重装 |
| `hermes gateway setup` 找不到 Feishu / 扫码超时 | 插件向导未加载或网络问题 | 重开终端重试；或走 3.2 手动创建路径 |

## 4. 需要人类完成的全部事情（可直接转发给用户）

1. 准备一台已安装 Hermes 并配置好模型的电脑（如未安装，让 AI 先帮你装）。
2. 在终端运行 `hermes gateway setup`，选 **Feishu / Lark** → **Scan QR code to create a new bot automatically**，用手机飞书扫码确认创建机器人。
3. 打开 `https://open.feishu.cn/app`，按 AI 告诉你的 App ID（`cli_...`）找到应用：
   - **权限管理** → **批量导入** 上面 3.3 的权限 JSON（至少要有 `cardkit:card:write`）；
   - **事件与回调** → 事件配置选 **使用长连接接收事件** 并订阅 `im.message.receive_v1`；回调配置选 **使用长连接接收回调** 并添加 `card.action.trigger`；
   - **版本管理与发布** → **创建版本** → 申请发布（等审批通过，可用范围包含自己）。
4. 回复 AI「已发布」，之后 AI 会装插件、改配置、让你重启网关。
5. 在飞书里搜索机器人并私聊发一句「你好」，看到流式卡片就成功了。

## 5. 回滚 / 停用（可选）

只停用本插件、回到内置飞书：

```bash
hermes config set platforms.feishu-streaming.enabled false
hermes config set platforms.feishu.enabled true
hermes gateway restart
```

完全卸载（确认不再需要时）：

```bash
hermes plugins uninstall feishu-streaming-platform
```

保留 `.env` 中的飞书凭证——内置平台也需要它们。
