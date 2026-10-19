# 视频模型交接：独立附加流程

本流程只增加交接协议、纯净编码及只读摄影诊断，不替换原成片导出、运动引擎或G1–G13。所有命令从唯一工作根运行，PowerShell先 `. ./env.ps1`，Python使用 `$env:PREVIS_PYTHON`。

## 1. 一份交付协议

复制 `templates/handoff_contract.example.json` 为项目内 `handoff.json`，填写真实路径，禁止把示例占位当作可交付内容。协议记录：

- 预演：1280×720、16:9、24fps、每段不超过30秒，静音、无字幕/镜号/水印。
- 生成：真人电影与胶片质感；全程无BGM，只保留对白和音效。这是本交接入口的预设，不改变其它预演项目的风格。
- assets：项目内图片路径、同层交付文件名、外形与用途。roles：演员ID、图片ID、`voice_ref`。音色仅写 `@角色音色`，不添加声音特征或猜测文件名；纯画外角色可以没有图片。
- segments：镜头ID、对应素材和角色、整段情绪、空间站位、逐镜画面表演、瑕疵修正、音效。

提示词第一句明确 `@00_预演视频.mp4` 只作为构图与运镜参考，结合“最终的图片资产”生成视频；后文逐项@图片，说明身份色代理对应关系、最终外形和用途。代理几何不是最终人物外形。音色写 `音色参考：@角色音色。`。原始对白逐字保留，包括画外对白，不改写、不省略。静音要求仅作用于预演视频。表演用可拍摄的动作、眼神、呼吸和节奏描述，不能只堆情绪形容词。

服装状态、持物左右手、精灵悬浮高度、召唤顺序等属于项目规则，必须写进该项目的逐镜表演/修正，不硬编码到通用工具。场景和人物图片只允许使用协议里真实存在的文件。

## 2. 先定剪切落点

从实测timing的整镜边界分段，优先动作落稳、对白说完、反应完成和节拍转折。`suggest_segments()`只提供整镜候选，导演仍须检查连续表演是否被截断；不能把任意整镜边界自动视为合适落点。单镜超过30秒或对白溢出镜头时报错，回导演调整，不自动硬切。

默认要求全片镜头按时间顺序覆盖且无重复、无遗漏。用户要求先审一段时显式 `--sample`；不得将局部包称为完整交付。

## 3. 编码与包内验证

```powershell
& $env:PREVIS_PYTHON .agents/skills/previs-pro/tools/export_handoff.py PROJECT RUN OUTPUT --contract PROJECT/handoff.json --plan-only
# 用户要求先审样片时：
& $env:PREVIS_PYTHON .agents/skills/previs-pro/tools/export_handoff.py PROJECT RUN OUTPUT --contract PROJECT/handoff.json --sample
# 全片移除 --sample，使用新的输出目录。
```

默认读取 `RUN/frames/SHxx/全局帧号.jpg`。已审核的平铺帧可用 `--frames-dir PATH` 指定。工具核对原生720P尺寸、完整帧数、恒定24fps、镜头顺序和对白窗口；存在render_manifest时检查相关项目输入哈希。缺失manifest时没有来源匹配证明，须另核来源，不能宣称完整来源认证。源图自身若含烘焙文字，编码器无法识别或消除；必须实际看片确认纯净。禁止把低清帧放大充作720P，禁止插帧、复制停帧或拉伸时长。

每段目录同层放 `00_预演视频.mp4`、`01_视频生成提示词.txt`、图片、资产清单、使用说明、视频核验；总目录有索引和manifest。FFprobe实际解码核对帧数/24fps及音轨、字幕轨。已有非空目录拒绝覆盖，失败不发布半包。导出不自动渲染Blender、不变更JSON、不修改旧帧、不改变旧导出器。

技术通过仍标 `visual_review: REQUIRED`、`formal_pass: false`。人工逐段看：嘴型与说话对象、动作/台词是否完整、片尾是否自然、镜头空间连续、素材/音色占位一致、没有额外声音描述或字幕、瑕疵修正不与原表演冲突。

## 4. 摄影诊断

```powershell
& $env:PREVIS_PYTHON .agents/skills/previs-pro/tools/shot_language_review.py PROJECT --output REPORT.json
& $env:BLENDER -b SAVED.blend --python-exit-code 70 --python .agents/skills/previs-pro/tools/capture_camera_evidence.py -- --project PROJECT --rules RULES.json --output EVIDENCE.json --samples 5
& $env:PREVIS_PYTHON .agents/skills/previs-pro/tools/review_continuity.py PROJECT --rules RULES.json --evidence EVIDENCE.json --output AXIS_REPORT.json
```

规则旁文件示例：`{"groups":[{"id":"dialogue","actors":["actorA","actorB"],"shots":["SH01","SH02"],"axis_cross_shots":[]}]}`。顺序包括跨seq的相邻镜头，不能靠分seq逃避连续性检查。只检查明确指定的角色关系；需导演选择有效轴线组。

对白工具识别说话者与被拍主体差异、长句听者近景、景别/角度/运动家族重复、动作覆盖和转折覆盖。合理反应镜头、插入和画外群声可保留；长整句听者近景需具体说明，泛写“反应”不能自动豁免。不要强制每句都拍说话人。

轴线工具读取已保存相机的实际世界矩阵，演员使用同帧运动求解根位置，计算动态轴线两侧与跨镜切换，保留来源哈希。机位近轴、缺角色或采样不足给出证据不足，不能标通过；5点采样可能漏掉点间越轴，快速换位须加密采样并看片。明示越轴是需审查的选择，不自动视为合格。工具不验证遮挡、真实过肩是否入画或正反打构图质量，也不自动改机位。
