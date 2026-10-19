# 已实现的引擎约定与验收口径

保留 v4–v7 的实现细节；设计相关数据或处理相关 QA 时阅读对应段落。执行入口与交付状态以 SKILL.md 和 QA.md 为准。

## v4 硬约束（用户审片）
- 零穿模：演员/车辆/摄影机 vs 场景逐帧检测，碰撞感知路径规划；摄影机避障用平滑拉近包络（不产生顿挫）。
- 默认代理 = 长方体身体 + 头球，无四肢；走/跑/跳 = 朝向 + 前倾；坐 = 折弯；手臂只在 `box_hands` 手部近景出现。
- 主观性健康检查：情绪节拍要有 CU/ECU/INSERT/POV，每场考虑 POV、反应近景（写理由或修改，不是配额）。
- 运镜覆盖整镜、smootherstep 缓动 + 路径平滑，jolt/stall/hard stop 自动检测并修正。
- v5 逐帧运动连续：演员生命层 + 活摄影机，不允许冻结帧/隔帧更新（G13）；导出恒定 24 fps、约 6 Mbps，帧数校验。

## v6 水 / 船 / 躺卧 / 数据驱动声音（海边测试）
- **水是场景元素**：`locations.*.water`（起伏水面 + 海岸浪头 + 浅滩海床，几何节点生成，非碰撞体、不挡射线）；浪头用 `swash` 事件锚定到镜头/事件（`reach_to: "人.sole_R"` 保证冲到鞋），浪峰 `crest` 迎上船头，水花 `burst` 挂在船坐标系上随撞击出现。见 SET_BUILD §8、MOTION_PHYSICS §11。
- **船**：`vehicles.*.type: "boat"`（开放船体、无轮子、可选舷外机），自动浮在水上随起伏升沉/纵倾/横摇，速度表 rowboat/motorboat/speedboat；乘客坐在船内座板上，`board` / `alight` 用跨步或跳跃弧线，不瞬移。
- **躺卧**：`lie_back` / `lie_side` / `sit_ground` 等姿态 + `get_up` / `lie_down` 过渡（代理规则不变）；仰躺的脸用 3D 夹角检查，不再误报后脑勺。道具可挂在身体部位并跟随朝向（鞋 `sole_R` + `orient`）。
- **声音完全由数据驱动**：环境床 `locations.*.ambience`、脚步 `locations.*.footsteps`、引擎 `vehicles.*.engine`、物理事件音效（浪/水花/木板/撞击…）、导演 `sound_cue` 关键词；`audio_mix.py` 不含任何片子的写死内容，输出 `mix.wav.json` 清单。
- **导出**：`export_edit.py` 语法错误已修；Seedance 第二层身份表来自 `sets.json` 的 `desc`。
- **Workbench 成片**：使用 `world_color`/`sky_color`（不再是默认灰），与接触表同一套外观；无需 GPU。
- 所有 v4/v5 硬约束保持不变（零穿模、box 代理、主观性检查、整镜缓动运镜、无冻结帧、恒定 24 fps / 约 6 Mbps）。

## v6.1 近重复帧 = 卡顿（用户对卡顿非常敏感）
- **渲染级运动检查（自动）**：`previs_blender.py` 在 contact/final 模式下把每个镜头渲染成运动代理（640x360 渲染、盒式缩到 320x180），按 framediff 口径测：相邻帧 160x90 亮度平均差 < 0.15 连续 ≥ 8 帧 = 近重复段（自动修正在 ≥ 6 帧就启动，留余量）；并模拟 ffmpeg mpdecimate（8x8 块 SAD 口径），全片丢帧 > 3 % 失败。结果写入 `qa_report.shots[].g13_render` 与 `qa_report.g13_film`。
- **自动修正 = creep（简单、安全）**：第三人称镜头用"绕主体缓慢弧移 + 微升"（orbit + rise，不推不拉：主体位置和景别不变）；POV / 车载 / 坐标主体用"缓摇 + 眼睛微微后靠"（pan + 小幅后拉）。先试正向，再试反向，都不行强度减半；任何会新增取景/碰撞/轴线问题（G3/G5/G10，`axis_side` 变化）的变体一律拒绝，绝不拿构图换运动。按实测差值反馈放大，最多 4 级。
- 摄影机做不到时：①暗镜头（代理平均亮度 < 90/255）把该镜曝光提高 +0.5 / +1.0 EV（greybox 以可读为先；暗画面里的运动人眼和 mpdecimate 都看不出），记录在 `g13_render.exposure_lift`；②镜头保留演员生命层（呼吸/摆动/重心）、船体浮动、水面碎光、雨、烛火、门/道具延续等环境运动，并在报告中列出。
- **声明静止**：DP 写 `static_reason`（不加 creep），或导演明确要求的定格（`camera_motion: static` 且 `duration_feel: 拖长到不适`；仍先尝试 creep，解决不了才算声明静止）。声明静止的镜头不判 G13 失败，也不计入全片 mpdecimate 比例，但在 `g13_film.declared_holds` 与验收输出中逐条列出（原因 + 丢帧数）。
- **生命层延续**：同一扇门连续两次同向推开之间，手不离门，门继续缓慢转动（不再出现停顿）；明火道具（名字含 flame/candle/fire/torch，或 `flicker: true`）逐帧摇曳。
- **从不冻结、复制、补帧**。
- **验收 G13**：成片帧 framediff < 0.15 连续 ≥ 8 帧即 FAIL（声明静止除外，单独列出）；代理估计 `g13_film` / 渲染帧序列（不含声明静止镜头）/ 导出 mp4（`export/mpdecimate.json`，全片）任一 mpdecimate 丢帧 > 3 % 即 FAIL。
- 新增检查：`allow_occlusion` 的镜头若首/中/尾帧主体都被遮挡 ≥ 95 %，报"subject never visible"（镜头一直盯着遮挡物 = 静止画面）。
- 可选参数：`--motion_proxy 0` 关闭（仅调试）、`--keep_proxy 1` 保留代理帧。

## v7 身份几何 / 交接单 / 布景套件+群演车流（借鉴 scenario-labs `scenario-blender-blockout`，MIT，见 NOTICE）
- **身份颜色**：sets.json 里没写 `color` 的角色自动分配饱和身份色（`"hero": true` 优先，再按导演镜头出场顺序：红、蓝、绿、黄、紫、青）；`"extra": true` 为中灰。颜色只表示身份，不是服装。代理规则不变：方块身体+头，无四肢（box_hands 特写除外）。
- **车头/船头**：默认车型几何上标出车头（两块车灯+黑格栅）和暗红车尾；有乘客的车厢半透明（alpha 0.22）；船有白色船头标记。QA：人物 2 m 内高 0.9–2.1 m 的孤立小方块 → `v7_warnings`（视频模型会把它当成人）。
- **交接单**：`export_edit.py` 写 `RUN/export/handoff.md`（中文）：颜色图例、剪辑表（时间码+帧号）、已搭建 vs 只在文字里、每镜运动状态（静止/缓慢移动/步行/缓慢爬行/高速行驶…）、灰盒伪影及时间码、冲突裁决（文字与视频对运动不一致时以视频为准）。颜色图例同时写进 Seedance 第 2 层提示词。
- **布景套件**：sets.json prim 新类型 `building / stall / tree / lamp / rock / parked_vehicle`（`pos [x,y]`, `facing`, `tier: rough|shaped`），加载时展开成 box/cyl，所以 collide / 遮挡 / 机位碰撞自动生效（零穿插）。
- **群演/车流**：location 下 `"crowd": {count, area, speed, seed}`、`"traffic": [{lane, speed, start, count, gap, color}]`。群演是灰色方块+头，沿无碰撞的椭圆环匀速滑行（不迈步、不停顿 → 不产生近重复帧），在机位求解之后生成：避开实体、车道、主角/车辆（0.35 m+半径）、彼此、镜头（0.8 m）和每帧 摄影机→主体 视线（0.45 m）；放不下就不放并记入 `qa_report.crowd`。车流在车道上匀速行驶，若会碰到主角则推迟出发。
- **v7.1 头身相连**：骨架有 0.08·s 的脖子长度（motion.fk 的眼/头点用它）但以前没有脖子几何，导致所有姿态下头都悬在身体上方约 7 cm（侧面+行走前倾最明显）。现在加了脖子块（父级为 neck 关节，跟随前倾/倾斜/低头），并在 previs_blender 里按网格顶点逐采样帧测量 `head_attach`（头底-脖子顶、脖子底-躯干顶 > 3 cm = 脱离；头底低于躯干顶 > 3 cm = 陷入），accept 的 G6 据此判定。


## BlenderMCP（用户本机交互）
1. 安装 https://github.com/ahujasid/mcp-for-blender ，Blender 侧栏启动 MCP；Claude Code/Codex 配置 `uvx blender-mcp`。
2. 让代理调用 `execute_blender_code`，内容为：
```python
import sys; sys.argv = ["blender", "--", r"C:/proj", r"C:/proj/out", "check"]
exec(open(r"C:/previs-pro/tools/previs_blender.py", encoding="utf-8").read())
```
（`check` 模式只搭景+烘焙+求解摄影机，不渲染；随后可在视口逐个切换 `CAM_SHxx` 查看。注意脚本开头会清空场景。）
3. 视口用于查看；项目创作修正写回 JSON 后重建，不在 Blender 手工调整来修补验收。

