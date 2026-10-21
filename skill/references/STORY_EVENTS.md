# 剧情事件要求与实际执行核对

在故事指定的信息落点需要跨导演、摄影、动作、美术、QA交接时使用。导演定义观众何时需要知道什么、为什么；摄影与动作/美术确认同一事件在几何与时间上拍得到。只对明确声明的事件检查，不从景别、情绪或台词猜测必须拍谁，不设手法/景别配额。

项目写story_events.json（模板templates/story_events.template.json），事件须有唯一id、seq、intent、剧本/用户约束中的实际来源原句、关联shots。导演和DP对应镜头的story_events数组都引用同一id。跨镜事件列出所有覆盖窗口的镜头。新项目合同启用story_events_required；无受支持自动事件时填实际no_events_reason，并保留视觉审核责任。旧项目不自动注入。

当前自动能力有严格边界：

- visibility：单一不透明道具网格，指定window（seq秒）、ref=prop:ID、min_fraction、min_run_frames，可选min_width_px/min_height_px。阈值由故事和代理尺度决定，并标明是项目功能条件；不是行业识别标准。持物者身体不能自动免于遮挡计算。当前只支持凸物体的三角形/平面四边形表面采样；透明、VFX和复杂感知不可称已验证。
- handover：道具prop、from/to、接触部位、预定at、contact_tolerance_m、max_transfer_step_m；可显式给双方from_offset_world/to_offset_world或from_offset_local/to_offset_local作为已设计握持锚点（local随部位旋转）。检查实际编译的换持有人时间、当时两锚点与道具的距离、跨帧跳变；release指定后续时刻、原持物者清离距离，同时确认接收者仍持有。它不验证手指抓握、摩擦、力学或生物力学。

只在导演明确要求可见的窗口写visibility。画外对白、有意暂时遮挡、反应镜头可以合法成立。allow_occlusion不应偷偷覆盖另一个显式剧情要求；有冲突时回导演重述窗口或改方案并记录理由。

timing后运行review_story_events.py PROJECT --stage plan --output REPORT检查来源、交接和编译状态。Blender在已烘焙的实际网格上逐帧测声明窗口，写story_event_geometry.json，保留逐帧比例、投影尺度、遮挡者和达标连续帧。--stage measured --geometry PATH验证源SHA与覆盖；pipeline及accept对启用项目检查证据。既有G1–G13保留。计划通过的状态含geometry_pending，formal_pass始终为false；实际成片与导演/摄影视觉审核仍须完成。

需要更清楚的手部代理时，可在sets.actors.ID中显式写：
```json
{"hand_proxy":{"R":{"shape":"palm","size":[0.035,0.03,0.07],"offset":[0,0.047,-0.025]}}}
```
这是本地手部模型的可选语法示例，不是默认人体尺寸或所有握持动作模板。size/offset为米，offset在肘关节局部坐标系中相对原手端点；只在对应侧应用，另一侧保留原球体。未声明时旧球体代理不变。attach.orient=true用于跟随实际部位旋转；FK现提供手/肘/肩矩阵，手部附件不再回退为躯干方向。默认orient=false旧项目不变。结合实际相机、手臂、道具和桌面检查支持/穿模/遮挡，不能靠隐藏物体掩盖问题。

先验证交接前、接触、换持有人、收手关键帧，再渲染必要的短原速片段；注入提前换手、关键物体出画检验误报/漏报。正例没成立时不扩大复杂场面，也不能给导演艺术水平评分。数值、抽帧、连续播放、主观听音、独立评审分别如实报告。
