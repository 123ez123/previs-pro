# 按需资源与摄影执行合同

只有需要选拍法、确认能力或处理已知失败时查询资源。先确定本镜信息、视点与情绪的变化，再检索候选；不要把情绪标签直接映射成固定手法。无匹配可原创并记录理由，不要求每镜引用案例。

`tools/resource_library.py search --query "持续观察 空间连续" --kind case` 仅返回简短候选与匹配词。再用 `show --id ID` 读取需要的完整条目。是本地标签/词语检索，无向量检索、语义重排或模型调用。不能声称自动理解了电影案例。别名可根据真实检索失败补充，不能悄悄把无匹配当命中。

资源包括摄影案例、可执行镜头工具、能力限制、失败回归。项目事实通过 `facts --project PROJECT` 读取现有资产交接、sets、动作/场景合同，返回来源与SHA；不在公共库复制角色事实，不把上集参数带入新项目。`case` 的已核来源不等于拍法在当前场景成立；`camera_tool` 的verified只证明列明的数学/合同性质。组合、碰撞、遮挡、美感仍需实测。

新项目从agent_contract模板启用 `camera_contract_required` 和 `resource_library_required`。填写 `resource_selection.json`：version=1、source_fingerprint（工具函数source_fingerprint生成）、shots依序包含id、story_goal、decision(use/no_match/no_resource_needed)、reason、resources([{id,sha256}])；use还须adaptation说明场景化调整。索引只引导查找；入选条目SHA与输入指纹必须匹配。运行 `validate --project PROJECT --output REPORT`，不由检索器自行决定拍法。公共资源改变后旧决定需复核，不能静默换模板。

每镜在dp.json内嵌 `camera_contract`，见模板。默认所有摄影字段为硬约束。允许QA调整的数值字段显式写入adjustment.allowed_fields，如 `{"smooth":[0,8]}`；只支持smooth/distance_mul/lens_mm/azimuth/elev/screen_x/数值height。未列字段不得改动，越界候选会记录并拒绝，保留原方案与真实失败。五个allow_*决定是否允许自动防撞拉近、creep、漂移、隐藏wild构件、曝光补偿；默认false。关闭自动调整不会豁免碰撞/G13，不会把运镜镜头声明为静止。

limits可填path_length_max_m、speed_max_mps、height_range_m、aim_error_max_deg、target_scale_ratio_max。范围来自实际拍摄方案/装置/测试意图，不统一套物理阈值。f/d只检验垂直光轴的目标平面大小，不能代替人物头部、透视、遮挡或对焦检查；手持震动、偏心构图、摇摄会有意改变瞄准方向，不能机械要求瞄准误差为零。

stages用归一化u:[起,止]、description记录起幅/中间/落幅及必看信息，required_visible是实际锚点列表，min_visible_fraction默认1；数值检查仅证明锚点投影在画框内。可选qa_subject/framing改变该时段旧QA的主体/景别判定（如甩镜起点看甲，结束看乙），**不驱动摄影机**。实际注意力转移仍由moves/whip等已支持能力执行；多目标连续切换尚无独立原生执行器。

pipeline在timing之后、Blender之前运行review_camera_execution，检查平滑后、尚未自动修正的轨迹；超出声明硬上限提前失败。该预检尚未加入对白生命层，不能假设与最终角色锚点逐帧相等。Blender对最终适配轨迹再检查合同。两者都不能证明烘焙/渲染忠实度，正式回归还须读取保存相机与画面。新合同只作用于明确采用的镜头，旧项目不自动改写；本轮相机数学与虚拟构图中心的错误修复作用于所有调用对应路径的项目。

依据：
- [工具调用：确定性工作交代码](https://developers.openai.com/api/docs/guides/function-calling)
- [技能按需加载](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)
- [属性筛选检索](https://developers.openai.com/api/docs/guides/retrieval)
- [逐阶段评估与人工校准](https://developers.openai.com/api/docs/guides/evaluation-best-practices)

这些依据支持架构原则；具体字段、数值范围和本地词语检索是本项目实现选择。模型强弱比较尚未进行，不从执行器回归推断模型排名。
