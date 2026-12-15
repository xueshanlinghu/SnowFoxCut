<p align="center">
  <img src="./assets/readme/timeline.svg" width="100%" alt="SnowFoxCut · AI 视频剪辑工作台。时间线示意，缩短两段口播之间的停顿。">
</p>

**SnowFoxCut** 可以缩短录屏中的长停顿。遇到讲错重录时，它会对照前后两遍口播，剪去重复的部分。打开 Camtasia 工程后，已有剪口会保留。你可以在时间线上对照原录和剪后效果，逐帧调整剪口，或恢复删掉的内容。

## 快速开始

当前版本针对中文口播优化。支持 Camtasia 2025 的 30 fps 单轨连续工程。可以使用一份或多份 TREC 录屏（H.264 视频、AAC-LC 音频），打开时沿用工程里的片段顺序和剪口。将 `.tscproj` 和它引用的 `.trec` 放在同一目录。

### 首次安装

准备好 uv、Node.js（22.12 或更高版本）和 FFmpeg。在项目根目录执行以下命令。

```sh
uv venv --python 3.12
uv pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
```

自动剪辑使用 MLX Whisper 做本地转写，需要兼容 MLX 的运行环境。安装 Codex CLI 后，下载模型并用 ChatGPT 账号登录。

```sh
uv run hf download mlx-community/whisper-large-v3-turbo
codex login
```

### 剪辑与保存

在项目根目录启动服务，保持终端打开。

```sh
uv run --directory backend python -m snowfoxcut.server
```

1. 打开 [本地工作台](http://127.0.0.1:8765/)。
2. 从 **文件 → 打开 Camtasia 工程** 选择工程。打开时只准备预览和波形，点击 **自动剪辑**，核对本次预设和保存方式，再点 **开始剪辑**。临时切换预设不会更改默认设置。
3. 点击 **连续试听**，按顺序听每个建议剪口前后的内容。拖选波形后，可用 **编辑 → 剪去选区** 补剪，也可以用 **编辑 → 撤销** 恢复。
4. **自动保存** 默认开启。首次改写前会在原目录备份一次，之后按原名保存工程。需要成片时选择 **文件 → 渲染 MP4**。

手动添加、恢复、采用或微调的剪口会自动锁定。再次复核会保留这些决定。点击剪口详情的锁图标可解除保护。

在 **设置 → 剪辑偏好** 中选用或另存预设，调整留白、重录检测和试听范围。**设置 → 剪辑 Agent** 可检查环境、下载转写模型、选择 Codex 模型和推理强度，查看当前工程的调用和 Token 记录。

> 音视频留在本机。自动剪辑和选区 AI 复核会向剪辑 Agent 发送转写、时间和声音特征，并使用账号额度。处理私密内容时请先确认可以发送这些信息。

## 项目结构

| 路径 | 用途 |
| --- | --- |
| `frontend/` | 工作台界面和时间线 |
| `backend/snowfoxcut/` | 本地服务、工程读写和剪辑引擎 |
| `backend/tests/` | 后端测试 |
| `.agents/skills/` | 剪辑 Agent 的复核规则 |
| `assets/` | 品牌图标和文档插图 |
| `VERSION` | 应用版本号 |

[MIT License](LICENSE) · © 2026 雪山凌狐
