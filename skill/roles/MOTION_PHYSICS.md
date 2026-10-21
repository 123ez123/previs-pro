# MOTION & PHYSICS 动作与物理规则

交接动作读取导演story_events.json中的事件窗口和接触/换手/放手要求，按references/STORY_EVENTS.md提供实际握持锚点。手端点接近不证明代理网格没有穿模或道具可见；与摄影/美术共同检查手、前臂、道具和支撑面。手部代理尺寸是项目设计，不能冒充人体实测；接触力和手指动作仍须另审。

> 输入：导演 `actions`（verb/intent/intensity/ref_speed/预备-冲击-延续）+ sets。输出：`blocking.json`（连续动作段 sequences + 事件）。
> **原则：默认现实运动，参数必须有依据；时间由真实动作与对白求解，不能为了节奏任意变速。先读references/REAL_WORLD_MOTION.md。** 人估的时间是"步行速度赛车"的根源。

## 1. 连续动作段（sequence）
- 同一空间、时间连续的一串镜头属于一个 `seq`。动作在一条时间线上**只演一次**，各镜头是这条时间线上的时间窗（"连续镜头放在同一时间线，再分段导出"）。
- 事件时间写法：`"t": 3.2`（段内秒）/ `"t": "SH05+0.4"`（相对镜头开始）/ `"t": "@keys.impact+0.05"`（相对物理事件，如钥匙落桌后 0.05 s 碗翻）。**用相对引用把因果链锁死**，改镜头时长时动作不会错位。

## 2. 事件类型
| op | 用途 | 关键参数 |
|---|---|---|
| place | 放置人物/道具/车辆 | pos, yaw, pose |
| pose | 姿势过渡 | pose（可 "sit+offer_R" 组合）, dur 或 verb |
| move | 人物走/跑（速度由 verb 查表，自动加减速） | to / path, verb(creep/walk/run…), yaw_end |
| turn | 转身/转头 | yaw, dur |
| osc | 关节往复（敲门、发抖） | joint, amp, freq, dur, sfx |
| ride | 人物骑/坐车（跟随车辆） | vehicle, offset, pose |
| attach | 道具在手上 | actor, part |
| throw | 抛/扔/摔（弹道由出手速度+弧度解出，必落在目标点） | to, verb(toss_gentle/throw/slam_throw/hurl), bounce |
| fall | 自由落体（相框坠落） | floor_z, rot, drift |
| topple / shake | 翻倒 / 衰减震动（门框、相框余震） | rot, dur / amp, freq, dur |
| door | 门（开/推/摔/关，角速度查表；摔门自带反弹） | to(角度), verb |
| drive | 车辆沿路径行驶（梯形速度曲线、刹车点头自动） | path, verb, v0, v_end |
| sfx / mark | 声音提示 / 自定义标记 | name |

## 3. 动词 → 速度表（`tools/physics.py` VERBS，校准参照非规则）
| verb | 真实参照 | 数值 |
|---|---|---|
| creep | 蹑手蹑脚 | 0.35 m/s |
| walk_slow / walk / walk_fast | 沉重 / 正常 / 急 | 0.9 / 1.35 / 1.9 m/s（儿童按 √(身高/1.75) 缩放）|
| jog / run / sprint | 小跑 / 奔跑 / 冲刺 | 3 / 5 / 7.5 m/s |
| toss_gentle | 轻抛到床上，高弧 | 2.5 m/s，45° |
| toss | 随手丢 | 4 m/s |
| throw | 用力扔 | 10 m/s |
| slam_throw | 往桌上摔钥匙（向下） | 8 m/s，-25° |
| hurl | 全力投掷 | 20 m/s |
| door_crack / door_open / door_push / door_slam / door_close | 迟疑 / 正常 / 急推 / 愤怒摔门 / 轻关 | 25 / 90 / 200 / 650 / 80 °/s（摔门 90° ≈ 0.14 s + 反弹 6°）|
| bus_depart / bus_cruise / bus_brake_hard | 公交起步 / 巡航 / 急刹 | 40 km/h，a 1.2 / 刹车 4.5 m/s² |
| scooter_full / scooter_alley / scooter_skid | 电摩满油门 / 窄巷 / 急刹横滑 | 50 / 32 km/h / 7 m/s² |
| car_race | 赛车 | 200 km/h |
| fall | 自由落体 | g = 9.81 |
强度 1–5 对步态以外的动作乘以 0.55 / 0.8 / 1.0 / 1.35 / 1.7。

**"扔"与"抛"的区别必须在数字上可见**：同样 1.5 m，toss_gentle 飞行约 0.85 s 带高弧，slam_throw 约 0.1 s 直线向下 + 弹跳。**愤怒摔门 vs 正常开门**：0.14 s vs 1.5 s，前者有反弹、门框/墙上物体余震、镜头震动（DP `shake_on`）。

## 4. 时间与间距（timing & spacing）
- 预备（anticipation）：用 `pose` 事件做蓄力（如 throw_R_wind，0.2–0.5 s）；愤怒但突然的动作预备可以极短。
- 冲击（impact）：由物理事件自动标记 `@obj.impact`，用于 SFX、镜头震动、剪辑点。
- 延续（follow-through）：`shake`、`bounce`、`topple` 写在冲击之后；动画片可以夸大延续，但冲击本身要更快。
- 重物慢启动慢停（a 小），轻物快速改变方向。

## 5. 角色动作来源（按可行性）
1. **动作生成模型**（有 GPU 时）：Kimodo（https://github.com/nv-tlabs/kimodo）、HY-Motion、animatica-blender-plugin——文本/轨迹→SMPL 动作→重定向到代理。适合走、跑、复杂全身动作。用 blocking 的路径/时间作为约束，生成后用 `speed_check` 复核。
2. **程序化关键帧**（默认，本工具实现）：姿势库 + 步态周期（步幅随速度）+ 物理表。可靠、确定、秒级生成。
本工具在无 GPU 的环境中使用方案 2；接入方案 1 时只需替换 `motion.Scene.actor_state` 的姿势来源。

## 6. 自动速度测量
`previs_blender.py check` 对每个有期望速度的事件逐帧差分测量真实位移速度，写入 `qa_report.json.speed`；`tools/qa_review.py` 对比：期望值、导演 `ref_speed`、实测峰值，偏差 > 25% 报警。

## 7. v2 规则（第 1 轮测试教训）
- **动作必须落在它所属的镜头里**：每个被镜头"讲述"的事件写 `"show_in": "SH13"`。`timing.py` 会自动延长该镜头以包含动作和 0.35 s 延续，或缩短上一镜让动作在切点后 ≥0.12 s 开始；无法修正时报 WARN。第 1 轮：摔门发生在下一镜、钥匙在插入镜头之前已落桌、摩托在出发镜头里几乎没出现。
- 对话近景期间避免低头姿势（`sit_read` 的 neck=25° 让小满的特写只剩头顶）；需要表演"低头"时，导演应写明并接受 `back_ok`。
- 车辆急停后人物下车用 `place` 会瞬移：必须在切点之后（show_in 下一镜）。

## 8. v3 规则（第 2 轮测试教训）
- 投掷求解改为**按出手速度解飞行时间**（平抛解/吊射解两支，`arc` ≥25° 取吊射）。旧项目兼容模式中，若表中速度低于该距离的物理最小值（如 2.5 m/s 的轻抛够不到 2.3 m 外的床），自动采用最小能量解并在报告中注明（新项目realistic模式禁止此行为，改为报错）——此时应考虑让角色走近再抛，而不是让物体违反物理。


## 9. v4 规则（用户审片：穿模、四肢僵硬）
**表现方式**：默认代理是 `box`（无四肢）。行走/跑步/跳跃 = 位移 + 朝向（身体/头 yaw）+ 身体前倾（约 3°/(m/s)，跑步上限 16°）+ 轻微起伏（走 1.2 cm，跑/跳 3.5 cm）。**不要再写腿/手臂摆动的关键帧**；手部姿态（POSES 中 sh/el）只在导演标了 `box_hands` 的镜头可见。坐 = 下段在髋部前折。
**碰撞感知路径规划（自动）**：`move` / `drive` 的每段直线先对场景实体做扫掠（演员半径 0.22 m×身高比例，车辆半径=车宽/2+0.15 m）。被挡时 A* 绕行 → 视线拉直 → 转角倒圆（航向连续）。日志 `path_reroutes`。需要故意贴墙/穿越时写 `"no_plan": true` 并说明。
**QA 逐帧扫掠**：所有演员、车辆 vs 场景实体（`entity_intersections`）；车辆 vs 演员（`collisions`）；摄影机 vs 一切（每镜 `cam_intersections`）。**任何一项非空 = 必须修**：先改起点/路径/搭景开口，再考虑换机位。
## 10. v5 生命层
演员在任何时刻都有连续的微动作（呼吸、晃动、重心转移；说话时点头、前倾），由 `motion.Scene.life` 自动叠加（幅度小，不影响速度测量与碰撞）。不要为了"填满台词时间"而让演员静止；需要明显的动作就写进 blocking。

## 11. v6 水 / 船 / 躺卧（海边测试教训）
**新事件**
| op | 用途 | 关键参数 |
|---|---|---|
| get_up / lie_down | 躺→坐起→站起（或反向），自动经过"不入地"的中间姿态 | speed（fast/startled 0.6，slow 1.4），to:"sit" 只坐起，via_pose |
| board | 从岸上/浅水跨（step）或跳（jump）上船，弧线越过船舷落在座位上并坐下 | vehicle, seat（索引或 [x,y]）, via, pose（默认 sit_boat）, yaw_off |
| alight | 起身（若坐着）→ 跨/跳出船舷落到 `to` | to [x,y(,z)], via, yaw_end |
| swash（水轨） | 浪头冲上沙滩：在 `t` 时刻到达最远点；快冲→减速爬升→停顿→慢起步回落 | reach_to（如 "ahai.sole_R"，可列表）+ over（多冲几厘米）或 reach（米）, verb swash/swash_big, up/hold/down |
| crest（水轨） | 一道浪峰在 `t` 时刻正好迎上 `target`（如 "veh:boat.front"），是水面的一部分：船骑上去（船首先抬后落） | target, height, width, speed（默认 3.5 m/s）, lead, from_deg |
| burst | 特效道具（水花）在 `t` 时刻出现：在某车辆坐标系内（随船移动）或 `at` 点抛出、放大、消失 | vehicle+offset 或 at, vel（局部速度）, dur, scale |
| attach（扩展） | `part` 可为 `sole_L/R`（代理腿段末端=鞋）、`orient:true` 跟随部位旋转；`vehicle` 挂在车/船上 | actor/part/offset/orient/rot 或 vehicle/offset/rot |

水轨写法：`{"water": "sea", "events": [...]}`（每个场景一条水，名字随意）。
**锚定**：浪的到达时间用 `SH02+1.2` 或 `@ahai.sat_up-0.3`，并写 `show_in`——timing 会把"冲上来到碰到鞋"整段（从 `t-up` 起）放进该镜头；`crest` 的窗口是撞击前 0.25 s 到后 0.35 s。水花 `burst` 的 `t` 写 `@crest名.hit` / 自定义 `mark`，**不需要任何外部脚本求解撞击时刻**。
**新标记**：`<actor>.sat_up` / `.up` / `.down`（起身各阶段完成）、`.boarded`（落进船）、`.alight`/`.land`（下船落地）、`water.reach` / swash 的 `mark`（浪到最远点）、`<crest>.hit`、`<prop>.burst` / `.end`。
自定义 `mark: "beached"` 同时注册为 `@beached` 和 `@<实体>.beached`（T10 第 1 轮：模板写了 `@boat.beached` 而 mark 只登记了 `beached`，时间引用解不开）。
**涉水**：站在海岸线向海一侧的角色，根部高度自动落到斜坡海床上（`bed_depth` 默认 1.6 m / `bed_run` 18 m，与 Blender 海床网格一致），脚不会悬浮在水面上。

**躺卧姿态（box 代理不变：长方体身体 + 头，只在髋部折、整体在骨盆处俯仰/侧滚，无四肢）**
- `lie_back`（仰躺，脸朝天）、`lie_back_lookup`（仰躺抬头看脚）、`lie_elbows`（撑肘半起）、`lie_side`（右侧卧）、`sit_ground`（坐在沙上腿伸直）、`sit_ground_hunch`、`sit_boat` / `sit_boat_tiller`（船上坐座板）、`brace`（坐着抵住冲击）、`step_high`（跨船舷抬腿）。
- 躺/坐地姿态的 **root 在骨盆正下方**，`yaw` = 腿伸出的方向（= 坐起来以后面对的方向）。躺→坐：躯干绕骨盆抬起，腿不动；坐→站：脚收回到身下，骨盆按腿长×cos(髋角) 升起——代理腿段始终在地面以上。不要用 `pose` 直接从 lie_back 跳到 stand（会穿地/瞬移），用 `get_up`。

**船的速度表（physics.py VERBS）**：rowboat 1.6 m/s（6 km/h）、boat_idle 1.0、motorboat 6.0 m/s（22 km/h，a 1.2，松油门减速 0.9 m/s²——船没有刹车）、motorboat_beach 3.5（收油门冲滩）、speedboat 18 m/s。小舷外机木船默认 motorboat。上船跨步 0.75 s / 跳 0.55 s，下船 0.75 / 0.6 s，坐下 0.7 s，躺→坐 1.2 s，坐地→站 1.3 s，浪 swash 冲 1.3 s + 停 0.35 s + 退 1.9 s。
**上下船站位**：人站在船舷外 0.5–0.8 m（浅水里）再 `board`；船靠岸停稳（drive 结束，速度 0）后再 `alight`。弧线会把"越过船舷"放在动作中段，人贴着船时先抬脚后跨。QA `root_steps` 报每一帧根节点位移（乘船时按相对座位计），> 0.35 m/帧 = 瞬移。

**时长（v6 timing）**：一个镜头里多个 `show_in` **取并集**（最晚结束者 + 延续），不再叠加；每轮重新计算，所以动作提前后镜头也会缩短。镜头长 = max(台词, 时长感/min_dur/end_at, 动作窗口并集) − 借给下一镜提前动作的时间。

### 11.x T10 盲测补充（工具已实现）
- **下船从座位旁的船舷离开**：`alight` 的落点自动放在乘客座位正侧方的船舷外（跳 ≤ 半船宽 + 0.6 m）；`to` 更远时自动接一段步行（`then_verb`，默认 walk）。T10 第 1 轮：从船尾座位"跳"到 2.9 m 外的船头侧 = 9 m/s 根节点步长。
- **从静止起步的转向**：`drive` 从静止出发时，车头/船头在前 ~2 m 内从停放朝向平滑转到路径朝向（不再首帧瞬转；T10 第 1 轮船首帧转 8° = 4800°/s² 的摇摄顿挫）。
- **悬挂滞后**：加速度引起的车身俯仰取 0.4 s 滑动平均（梯形速度曲线的加速度是阶跃；车载机位继承车身俯仰后会变成镜头顿挫）。
- **浪 swash 的 `t` 是到达时刻**：冲上需 `up`（默认 1.3 s），所以写 `SHxx+≥1.5`，让冲上过程在镜头内。
- **时间轴借时**：锚定在本镜头的事件（`"SH02+1.6"`）不会再从上一镜借时间（借了也会跟着移动，T10 第 1 轮把 SH01/SH08 抽到 0.6 s）；被借的镜头保底 = max(台词, min_dur, 0.75 × duration_feel)。


## 12. 默认现实与来源审计

必须交motion_contract.json（模板见templates/motion_contract.template.json），逐event_id记录来源、模式和测量标准。非物理例外只有原文明确说明才成立；风格标签不自动授权。无依据的工程默认值不可冒充科学数据。speed显式值优先，不用身高启发式偷偷改变已指定速度。

严格物理模式在blocking.physics_policy.mode写realistic；任何普通投掷不可达都直接失败，禁止静默提高速度。交付前运行review_motion_physics.py，测量实际编译轨迹并保留名义值、理论值、测量值与差异。该工具不验证完整接触动力学/流体/空气阻力，报告必须列模型限制。事件引用或序列变化使旧报告失效。用户后续速度要求同步更新合同和受影响镜头。

速度表、身高开平方缩放、转身/起坐/上下船默认时长均为未逐项校准的程序化模型，不是现实速度定律。不得用25%旧QA容差充当用户允许的速度偏离。新审计对明确步速检查上限，对出手速度做解析核对；姿态、转身、接触和复杂交通仍须实图复核并说明未量化范围。


本地现实尺寸与动物代理补充：读取[REAL_SIZE_AND_CREATURES](../references/REAL_SIZE_AND_CREATURES.md)。无资产不意味着尺寸未知可随意缩放；新项目逐实体尺寸来源交给导演，计划与实际网格分别核对。path3d/组件简模仅证明声明范围的运动学和尺寸，不证明真实动物步态、接触力或升力。
