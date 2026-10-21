# SET BUILD 搭景规则（灰盒）

> 输入：概念图 + SCENE_DESIGN 规格。输出：`sets.json`（locations / props / doors / vehicles / actors）。由 `tools/previs_blender.py` 一次生成，不在 Blender 里手摆。

## 1. 原则
- **只搭影响遮挡与调度的几何**；能被镜头看见的大面（墙、地、天花）用低饱和色块。装饰不做，除非它是剧情道具或视觉锚点。
- **比例锚定**：有用户/参考/设定尺寸先用其值；成人1.75m、门2.05m、桌0.75m仅是无资料时的显式工程校准，不是精确实测或强制规格。角色高度写在 `actors.*.height`。
- 坐标：Z 向上，米；每个场景放在独立的世界区域（相距 ≥200 m），互不入画。
- 搭一次，用多角度验证：`check` 模式会从每个镜头的首/中/末帧投影检查；第一次搭完先渲一张俯视 + 三个机位（`contact` 模式）对照概念图。
- 室内墙面：镜头需要"穿墙"拍时，不删墙——DP 用 `fixed` 把机器放在墙内侧；若必须拆墙，写 `"cutaway": true` 并在 QA 里注明。

## 2. sets.json 结构
```json
{"world_color":"#1b2233",
 "locations":{"L1":{"spec":"文本规格","prims":[{"name":"floor","type":"box","center":[0,0,-0.05],"size":[6,5,0.1],"color":"#6b6158"}],
                    "lights":[{"type":"point","pos":[0,0,2.3],"energy":120,"color":"#ffcc88"}]}},
 "props":{"jar":{"size":[0.1,0.1,0.14],"shape":"cyl","color":"#ffe9a0","emit":2}},
 "doors":{"door_bed":{"hinge":[3,0.55,0],"width":0.9,"height":2.05,"closed_yaw":90,"dir":1}},
 "vehicles":{"bus":{"type":"bus","size":[11.5,2.5,3.1],"color":"#2f7f6f","light_cone":800}},
 "actors":{"dad":{"height":1.78,"color":"#56708a","voice":{"voice":"zh-CN-YunjianNeural","rate":"-8%","pitch":"-6Hz"}}}}
```
门：`hinge` 为铰链点，`closed_yaw` 为门板关闭时的朝向，门的动画角度由 MOTION 的 `door` 事件控制。

## 3. 代理精度（v4，每镜由导演 `proxy_level` 指定）
- `box`（默认）：两段长方体身体（下段=腿，髋部可折叠表示坐/蹲/骑）+ 头球 + 鼻块 + 发块。**无四肢。**
- `box_hands`：本镜额外显示上臂/前臂/手（按姿态表 POSES 的肩/肘角度），其余镜头自动隐藏。
- POV 镜头自动隐藏观看者自己的头部（摄影机就在其眼睛位置）。

## 4. BlenderMCP（用户 Windows 机器）
1. 安装 https://github.com/ahujasid/mcp-for-blender 插件并在 Blender 侧栏启动 MCP 服务；在 Claude Code / Codex 配置 `uvx blender-mcp`。
2. 让代理执行：`exec(open(r"C:/previs-pro/tools/previs_blender_mcp.py").read())`（见 tools/ 内说明），或直接无界面：`blender -b --python tools/previs_blender.py -- 项目目录 输出目录 contact`。
3. MCP 的价值是你能在 Blender 视口里实时看到并手动微调；但**所有调整都要回写 JSON**，否则下次重建会丢失。

## 5. v2 规则（第 1 轮测试教训）
- **封闭空间要建完整四面墙**，把"可拆的墙"标 `"wild": true`。第 1 轮省掉前墙，所有反打镜头背景是黑洞。QA 遮挡检查若发现 wild 墙挡住主体，会**只在该镜头**自动隐藏它（真实片场的活动墙），其余镜头保持完整。
- 插入镜头的主体（钟、钥匙、相框）要有**可读细节**：钟要有指针（两个细长方块），相框要有裂缝/画面色块。
- 车辆、楼体是实心体：机位落在其内部会被 QA 的"camera inside"检查发现。

## 6. v3 规则
- 室内**所有墙**都标 `wild`（背墙上的钟、相框是独立物体，不受影响）。第 2 轮 SH16 人物面对背墙时，唯一能看到脸的机位在墙里。


## 7. v4 碰撞（用户审片：摩托穿墙）
- 每个实体件都是**实心障碍物**：高度跨越 0.35–2.3 m 的 prim 自动视为墙/家具；地面、路面、路缘、天花板不是。可用 `"solid": true/false` 覆盖；椅子/沙发/床/长凳自动标为 `seat`（演员可坐其上，但车辆和摄影机不能穿过）。
- **出入口必须是真实开口**：车辆/演员从院子、巷子、门里出来，院子和门洞所在的楼体必须拆成两段留出开口（不能让院子与楼体重叠）。路径规划器发现起点/终点在实体内部会报 A 级。
- 摄影机逐帧检测：在任何实体件、地面以下、车辆或角色身体内部 = A 级，必须修（wild 墙可移除除外）。
- v4.1：摄影机避障用平滑拉近包络（见 DP.md §12），避障修正本身不会再产生 jolt / stall。
- v4.1：每个场景自动在最低实体下方铺一块大地面（只渲染、不参与碰撞；`sets.auto_ground=false` 关闭）。剧本只写了 30 m 小巷时，镜头看出巷口不会再看到空背景色。

## 8. v6 水面 / 船 / 特效道具 / 声音数据（海边测试教训）
**水是场景元素，不是道具**：写在 `locations.<L>.water`，由工具生成（几何节点起伏 + 半透明材质），**不是碰撞障碍物**，不挡射线（遮挡检查穿过水面/浪沫/水花）。不用 Ocean 修改器。
```json
"water": {"level": -0.03, "area": [-150, -200, 150, 0], "color": "#2f6f8f", "alpha": 0.82,
          "shallow_color": "#86c9d2", "shallow_alpha": 0.55, "bed_color": "#8f7f5e",
          "swell": {"amp": 0.06, "wavelength": 9, "dir_deg": 0},
          "shore": {"axis": "y", "line": 0.0, "land": 1, "beach_z": 0.0, "rest": 0.3, "idle": {"amp": 0.5, "period": 7.5}}}
```
- `swell`：两列行进正弦（第二列自动 1.63 倍波数、偏 35°），振幅 4–10 cm 为"轻微起伏"，近岸 8 m 内自动衰减到 25%。
- `shore`：海岸线 `axis`=x/y、`line` 坐标、`land`=陆地方向（+1/-1）、`beach_z` 沙面高度。水面在海岸线处截止，陆侧由沙地 prim 负责；浅滩下自动铺一块倾斜湿沙海床（浅水因此更浅更透，脚和鞋在水里看得见）。
- 浪头（foam front + 浅水膜）由 MOTION 的 `swash` 事件驱动；不写事件时也有 `idle` 轻拍（G13 不会冻结）。
- 沙地本身仍是一个 box prim（顶面 = `beach_z`），`ground_color`/`sky_color` 照常。白天外景写 `"sky_color": "#9cc3e0"`（v6：workbench 也使用这个颜色，不再是默认灰）。

**船**：`vehicles.<V>.type = "boat"`（**没有轮子**）。
```json
"boat": {"type": "boat", "size": [4.6, 1.6, 0.75], "color": "#8a5a3a", "interior_color": "#b08a5e",
         "draft": 0.2, "floor": 0.12, "seats": [-1.3, 0.3], "outboard": true,
         "engine": {"kind": "boat_motor", "gain": 0.06}, "desc": "旧木质小渔船，舷外机"}
```
- 尺寸 = [长, 宽, 船舷高]；根点 = **吃水线**的船体中点；`draft` 吃水深度、`floor` 船底板高于龙骨。船体：尖而上翘的船首、方船尾、V 形底、船底板、横座板（`seats` = 座板沿船长的局部 y，正值朝船首）、可选舷外机。
- 船自动浮在水面上：升沉 = 船底几处水面高度平均，纵倾/横摇 = 水面坡度 + 速度抬首（6 m/s 约 3.5°）+ 加速下坐；船中心在岸上时（搁浅）用放置的 z（= `beach_z + draft`）。
- 船是开放的：摄影机/乘客在船舷以内、底板以上是合法空间（只有底板以下算实体）。
- 船首/船尾等点位：`veh:boat.bow` / `.front` / `.stern` / `.center`。

**特效道具（水花、溅射）**：`props.<p>.vfx = true` → 半透明、非实体、不算遮挡、初始隐藏（scale 0），只由 `burst` 事件出现与消失，不受"零穿模"约束（它本来就是水）。
**鞋子等穿戴道具**：可用 `attach` + `part: "sole_R"` + `orient: true` 挂在身体部位上，跟随身体朝向（躺下时鞋尖朝天）。

**声音数据（v6，audio_mix 不再写死任何片子）**：
- `locations.<L>.ambience`：环境床及电平，如海边 `{"sea": 0.06, "wind": 0.03}`，雨夜 `{"rain": 0.05, "clock": 0.08}`。可用：rain / sea / wind / clock。
- `locations.<L>.footsteps`：`"sand"` / `"hard"` → 该场景所有步行自动出脚步声。
- `vehicles.<V>.engine`：`{"kind": "boat_motor"|"scooter"|"bus"|"car", "gain": …}`，音高与音量跟随车辆真实速度，从第一次 `drive` 前 0.6 s 到最后一次停下后 1 s。
- `actors.*.desc` / `vehicles.*.desc` / `props.*.desc`：Seedance 第二层身份绑定文字（导出时从这里读，不再写死）。

### 8.x T10 盲测补充（工具已实现）
- 有水的地点：自动地面只铺在陆地一侧，颜色取最大的陆地 prim（以前的深色街道地面在沙滩尽头露出黑带，且会出现在海里）。
- 浪峰 `crest` 是**海面本身的 GN 位移**（加白色浪头），不再是单独的脊状网格（其水下平底在高机位大全景里显出浅色矩形）。
- 浪前沿泡沫条法线朝上（以前 Workbench 下显示为深灰色带）。
- `vfx: true` 的道具（水花）渲染为一团半透明水滴，而不是倒角盒子（以前像悬在船头的灰色板子）；仍然不是实体、不挡视线。


### 8.y v6.1 环境生命层
- 明火（prim 名含 flame/candle/fire/torch，或写 `"flicker": true`；不要可写 `false`）逐帧缩放 + 轻微摇曳（Workbench 不渲染灯光，所以由火焰本体表现）。
- 水面漂浮碎光、船体浮动、雨丝照常运行；门在同向两次推动之间持续缓慢转动。

## v7 布景套件（kit prims）
`{"type":"stall","pos":[4,-6],"facing":90,"tier":"shaped"}` 等：building（size, floors, roof）、stall（width, depth, awning）、tree、lamp（灯头自发光）、rock、parked_vehicle（车头车灯+格栅、暗红车尾）。`facing` 为度，局部 +Y 是正面。窗带、门、货物、遮阳棚、树冠、灯臂为非实体（不参与碰撞）。rough = 只有体块；shaped = 加细节。群演/车流写在 location 的 `crowd` / `traffic`（见 SKILL.md v7）。角色不写 `color` 则自动身份色。


## 可表演空间交接与验收

建立set_contract.json及set_review.md，记录真实米制规格、依据、关键锚点、门洞净空、通路和摄影观察方向。前中后景按故事需要组织，不强制填满；摄影所依赖的构件实际存在并与概念参考一致。

搭完实际查看俯视和使用中的相机：门板、门洞、墙体一致；人物身高与净空匹配；走位路线/持物空间可用；前景不吞掉表演；摄影机能放得下；身份轮廓与状态匹配统筹。不能用删除遮挡几何、allow_occlusion或no_plan去掩盖错误布景。review_set.py检查结构/来源和基础几何，实际可读性仍需画面证据，不以文档字段齐全代替审景。


本地现实尺寸与动物代理补充：读取[REAL_SIZE_AND_CREATURES](../references/REAL_SIZE_AND_CREATURES.md)。无资产不意味着尺寸未知可随意缩放；新项目逐实体尺寸来源交给导演，计划与实际网格分别核对。path3d/组件简模仅证明声明范围的运动学和尺寸，不证明真实动物步态、接触力或升力。
