# previs-pro：Blender 三维预演技能

把剧本与角色、场景概念图转成可审片的三维灰盒预演。工作流：**统筹／剧本资产理解 → 导演 → 摄影指导 → 场景设计 → 搭景 → 动作物理 → QA → 导出**。

支持低清预览、审片和正式三个档位；主会话负责审核，子 agent 可按 JSON 文件分工修改。输出完整预演视频、接触表、分镜片段与首帧、临时声音及视频生成模型交接提示词。它生成灰盒参考，不是最终精修动画。

## 当前 Agent 进度（2026-10-21）

已同步资产交接、导演与摄影视觉复审、v2生产门禁、按需资源库、摄影合同、剧情事件审核、现实尺寸审核及实验性非人形代理。完整状态、验证范围和未解决问题见[Agent进度记录](docs/AGENT_PROGRESS.md)。

- 最新Windows代码回归：215项运行，214通过、1项既有符号链接测试跳过；[本次发布副本验证记录](docs/validation/2026-10-21-unittest.txt)。
- 钥匙交接的指定三镜局部通过G1–G13与S STORY，不能外推为整片通过。
- 新动物场面已跑到31秒、744帧、720P/24fps带声视频及完整验收，结果仍为`preview_needs_fixes`，G1/G3/G13失败；转向、多角色避碰及表演可读性仍待修正。
- DSH Blender插件仅完成只读比较，尚未集成。当前不宣称电影制作Agent已稳定。

## 文件结构

- [`skill/SKILL.md`](skill/SKILL.md)：技能入口与命令。
- `skill/roles/`：各阶段规则；`skill/tools/`：执行工具。
- `skill/templates/`：JSON起点；`skill/example/`、`skill/example_v7_market/`：自带示例。
- [`skill/LOCAL_CHANGES.md`](skill/LOCAL_CHANGES.md)：部署和本机增强的完整修改记录。
- [`skill/NOTICE`](skill/NOTICE)：保留的第三方声明。

本仓库不含个人 T12 项目、虚拟环境、实际 env.sh、API密钥或本机渲染缓存。示例自带的概念图、接触表、首帧和提示词保留。

## Mac 安装

本机已验证 Blender **5.2.2**、Python **3.10.11**、FFmpeg **9.0.2**。建议 Blender 5.0+、Python 3.10+。FFmpeg必须含 `drawtext`；EEVEE长片性能未在本次技能升级中重新测量。

```bash
git clone <本仓库地址> ~/previs-pro
cd ~/previs-pro
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Blender、FFmpeg需另行安装。Mac如使用Homebrew，可安装 `ffmpeg-full`；环境示例的PATH已包含其位置。用 `ffmpeg -filters` 检查有 `drawtext`。

```bash
cp env.example.sh env.sh
# 编辑env.sh，将BLENDER改成实际可执行文件路径，例如：
# /Applications/Blender 5.2.2.app/Contents/MacOS/Blender
source env.sh
"$BLENDER" --version
ffmpeg -version
python3 --version
mkdir -p ~/.agents/skills
ln -s "$HOME/previs-pro/skill" "$HOME/.agents/skills/previs-pro"
```

已有同名安装时保留现有注册，不覆盖它。之后对代理说「用 previs-pro 做预演」，按 `skill/SKILL.md` 工作流执行。RunningHub生图为可选功能，凭据通过本机环境变量/配置读取，勿提交密钥。

## 运行市场示例

复制示例，所有产物写入副本；示例原件不改。

```bash
source ~/previs-pro/env.sh
cd ~/previs-pro
mkdir -p projects
cp -R skill/example_v7_market projects/market_demo
PROJ="$HOME/previs-pro/projects/market_demo"
T="$HOME/previs-pro/skill/tools"
python3 "$T/preflight.py" "$PROJ" --output "$PROJ/preflight.json"
# 首/中/末帧接触表与QA：
"$T/run_pipeline.sh" "$PROJ" out_r1 contact
python3 "$T/accept.py" "$PROJ" "$PROJ/out_r1" --stage contact --spec "$PROJ/spec.json"
# 阅读接触表和QA后，一键输出完整低清视频：
caffeinate -i "$T/run_pipeline.sh" "$PROJ" preview_r1 final --profile preview --deliver
```

视频位于 `projects/market_demo/preview_r1/previs.mp4`。同输入可重跑同一命令续渲；JSON、工具或参数改变后换新输出目录，防止混入旧帧。

| 档位 | 分辨率 | 默认引擎 | 用途 |
|---|---|---|---|
| preview | 480×270 | Workbench | 尽早查看完整草稿 |
| review | 960×540 | EEVEE | 中清审片 |
| final | 1280×720 | EEVEE | 正式档技术验收，仍须视觉QA |

通过 `--profile review` 或 `--profile final` 选择后两个档位。所有档位保持24fps，禁止冻结、复制、补帧。预览可以保留标注质量缺陷的视频；正式失败不能伪装通过。`full_technical_pass`只表示完整技术验收，不代表视觉审批。

## 验证与已知边界

```bash
source ~/previs-pro/env.sh
python3 -W ignore::ResourceWarning -m unittest discover -s skill/tools/tests -v
```

历史验证（2026-10-19、当时版本）：**51项测试通过**；市场示例4镜、443帧、24fps、18.458333秒，G1–G13及S min_pov全部通过。两镜24帧Blender回归中，新增进度和工程展示逻辑前后，QA报告及逐帧RGB像素一致。该结果不代表当前全部新增能力已通过长片测试；当前Windows回归与失败场面另见上方进度记录，新增修改尚未在Mac重新验证。

预检能提前识别部分动作能力限制，不会新增骑乘独立转头或阶梯贴地能力。目前没有逐镜动作/资源依赖缓存；相机标记也不动态切换每镜布景显隐。完整规则和停止条件见技能主说明及QA角色文件。

## 来源与许可说明

本仓库基于用户提供的previs-pro v7包及本机授权升级。`skill/NOTICE`中的MIT声明针对其列明的第三方来源；仓库未据此为全部previs-pro内容另行声明MIT许可。
