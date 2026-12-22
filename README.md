# DSH 潮汐玻璃 · 交互音效

一套原生嵌入 DeepSeek Harness 的界面音效。音色以玻璃马林巴、水泡和轻柔的气声为骨架，全部由脚本离线合成，运行时不联网、不读取外部音频文件。

## 听一听

- 直接打开 [试听页](assets/preview.html) 点按每个声音。
- 单独文件均在 `assets/*.wav`（32 kHz / 16-bit mono），可单独复用。
- `assets/sounds.json` 记录每个声音的时长、峰值与说明。

![试听页截图](assets/preview.png)

## 这套声音

| 声音 | 时长 | 触发时机 | 设计意图 |
|---|---:|---|---|
| `tap` | 85 ms | 轻点按钮、菜单项、标签、链接 | 玻璃质地的极短轻触，不喧宾夺主 |
| `toggle` | 175 ms | 开关、复制、模式切换 | 两枚相邻的短音，像拨动一颗小开关 |
| `send` | 440 ms | 发送按钮或输入框 Enter | 上滑水泡 + 高频玻璃点，表示消息离手 |
| `think` | 285 ms | 当前会话开始运行 | 低音区水泡，温和提示模型已接住任务 |
| `cancel` | 390 ms | 停止/取消按钮 | 下滑水泡，快速收束 |
| `done` | 1.24 s | 当前会话一轮正常结束 | D–F♯–A–D 上行玻璃琶音，结束感明确但不刺耳 |
| `notify` | 1.34 s | 需要审批、回答提问，或其他会话完成 | A–E 五度钟声加轻微回声，比完成音更“需要看一眼” |
| `error` | 0.86 s | 当前会话一轮执行失败 | 低音区下行小三度，内敛、不惊吓 |
| `startup` | 1.50 s | 仅试听用 | 开场四音动机 |

## 在 DSH 里的行为

- 会话状态来自 `uiSession.sessionStatus`，因此完成/失败/等待审批是真实状态触发的，不靠猜测 DOM。
- 当前有输入栏的会话（主对话或侧聊）的运行起止播放 `think` / `done` / `error`；别的会话完成或出现待审批请求时播放 `notify`。
- 发送声刚响过 450 ms 内不会叠加思考声；刚点过停止 1.2 s 内不会补一个完成声。
- 所有声音都设最小触发间隔，批量渲染、快速连点不会产生机关枪。
- 控制条挂在 `conversation.composer.dock`，含静音、音量滑杆、九声循环试听；设置保存在 localStorage 的 `dsh-soundscape.settings.v1`。
- 首次手势才创建/解锁 AudioContext，符合浏览器自动播放规则。

## 安装与卸载

便携发布物是 `dist/dsh-soundscape-1.0.0.tgz`（npm 风格 tarball）。在 DSH 会话里用 `plugin_manager` 的 `install_bundle` 指向该文件即可安装；开发时也可以直接指向本目录。

- DSH 版本：适配全部版本，不限制版本号。`package.json` 不声明 `engines.dsh`，也没有 DSH 的 `peerDependencies`，按 DSH 的规则任意版本都会放行加载。
- 纯客户端 bundle，无安装脚本、无第三方依赖、无需联网或构建；解包后的目录也可直接安装。
- 卸载：在插件页移除 `@local/dsh-soundscape` bundle。
- 装好后切回对话页，输入区附近会出现 `♪` 音效控制条；如果刚改过 bundle，按 `Ctrl+R` 刷新窗口。第一次点页面任意位置或按钮时解锁音频。

当前桌面配置（`E:/Dafeiyu-Bushu2/DSH_HOME/profiles/desktop`）已安装该便携 tgz 并在插件页启用。

## 便携包里有什么

- 运行时：`package.json`、`index.js`、`client.js`（内嵌全部 WAV）、`cordis.patch.yml`
- 插件页展示：`locale/en.json`、`locale/zh.json`、`icon.svg`、`docs/DETAIL.md`、`docs/preview.png`
- 复现与试听：`assets/`（WAV、试听页、截图、声音表）、`scripts/`、`src/`、本 README

## 重新打包

```powershell
npm pack --pack-destination dist
```

DSH 读取的是包内 `package.json` 的 `files` 列表；`dsh.bundle.patch` 等入口字段也在其中。

## 重新生成

```powershell
python scripts/build_sounds.py
node scripts/smoke_client.mjs
```

构建脚本会重写 `assets/*.wav`、`assets/sounds.json`、`assets/preview.html`，并把 WAV 以 base64 内嵌进 `client.js`；`src/client.template.js` 是交互逻辑源码。`smoke_client.mjs` 用 mock ctx 验证模块 id、依赖注入和 slot 注册。
