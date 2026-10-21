# previs-pro v7：本机部署与兼容性修改

部署日期：2026-10-18（Asia/Shanghai）。原始包：`/Users/ez/Desktop/previs-pro-skill_v7.zip`。

## 脚本与权限

1. `tools/export_edit.py`：Linux 字体路径在本 Mac 不存在；仅在 `sys.platform == "darwin"` 时改用实测存在的 `/System/Library/Fonts/Supplemental/Arial.ttf`，供镜头编号、景别和焦段英文标注使用。其他平台保留原 Noto 路径。未改变剪辑、编码或验收逻辑。
2. `tools/run_pipeline.sh`：恢复可执行权限（解压后为 0644，改为 0755）；脚本文字未修改。
3. `tools/accept.py`：本机 FFmpeg 9 实测对原 `-vsync vfr` 报 `Unrecognized option 'vsync'. Error splitting the argument list: Option not found`。仅在 macOS 改用等义的 `-fps_mode vfr`，其他平台保留旧参数；不改变 mpdecimate、丢帧率门限或 PASS/FAIL 判定。
4. `tools/contact_sheet.py`：初次接触表实测中文显示为方框，原因是 Linux Noto 字体路径不存在后回退到默认字体；仅在 macOS 改用已存在的 `/System/Library/Fonts/STHeiti Light.ttc`。只修正字体路径，不改变取帧、布局或 QA 内容。

## 本机环境与技能注册

5. 在 `~/previs-pro/.venv` 建立 Python 3.10.11 独立环境，安装 numpy、pillow、edge-tts 及其依赖；不覆盖原 Python 安装。
6. 新增 `~/previs-pro/env.sh`，设置 `BLENDER="/Applications/Blender 5.2.2.app/Contents/MacOS/Blender"`、`EDGE_TTS=edge-tts`、`ENGINE=eevee`、`PYTHONUTF8=1`；PATH 优先包含 `.venv/bin`、`/opt/homebrew/opt/ffmpeg-full/bin` 和 `/opt/homebrew/bin`。由此脚本原有 `python3` 可直接使用完整依赖，无需修改调用逻辑。
7. 在 `~/.zshrc` 末尾追加带 previs-pro 标记的同等配置，保留原内容。
8. 注册符号链接 `~/.agents/skills/previs-pro → ~/previs-pro/skill`，主说明名称原本就是 `previs-pro`，`SKILL.md` 保持原样。
9. 在 `~/.codex/AGENTS.md` 末尾追加技能触发语、主说明及 LOCAL_CHANGES 路径、七阶段执行顺序、环境加载方式和修改限制；保留原规则。
10. 安装 `ffmpeg-full 9.0.2`（Homebrew）：原 `ffmpeg 9.0.1` 实测没有 `drawtext` 滤镜，无法执行现有导出标注；完整版通过 PATH 供本技能使用，保留原 ffmpeg 安装。Homebrew 自动安装/升级了配套依赖，完整清单保存在部署日志。
11. 新增 `~/previs-pro/requirements-macos.lock.txt`，记录独立环境所有 pip 包的实装版本，方便复现。
12. 原样复制 `skill/example_v7_market` 到 `~/previs-pro/test_market`；测试产物仅写入副本及其子目录，示例原件不覆盖。

## 保留与核对

- 2026-10-18 初次部署时，`roles/` 全部保持原样；`tools/` 当时仅有上面列明的路径或平台兼容性修正。2026-10-19 用户另行授权升级技能本身，新增修改见下节；原部署记录保留。
- 个人配置修改前备份在本次工作目录的 `work/backups/`。
- 环境安装版本、命令、耗时与验收结果另见部署验证报告。

## 2026-10-19：用户授权的流程与可靠性升级

授权范围：用户明确“不是要修改项目内容，是要修改 skill”。本轮不修改 T12、示例原件、templates、spec.json 或任何验收阈值；不添加骑乘独立转头、阶梯贴地等未实现能力。修改前完整备份：本次工作目录 `work/skill_upgrade/previs-pro_before_20261019_074928.tar.gz`，源文件 SHA256 在 `skill_before.json`。

逐文件修改如下：

1. `SKILL.md`：技能名不变，更新描述和职责为主会话审核、子 agent 按文件分工；保留导演→摄影→场景设计→搭景→动作物理→QA→导出顺序。加入 preview/review/final 三档及可执行命令、分阶段与正式验收区别、日志/进度/耗时证据、缓存安全规则、工程查看和真实交付要求。移走冗长实现历史以减少每次加载内容。
2. `references/ENGINE_RULES.md`（新增）：保留原主说明 v4–v7 的几何、水船、声音、G13、身份、套件等技术细节及可选 BlenderMCP 说明；主说明按任务链接。原阈值和能力描述不借搬迁改写。
3. `roles/QA.md`：将旧“最多3次内部自动修正”校正为实际14次检查/13次构图修正、G13另最多4级；新增外层 JSON 复审默认3轮预算（用户上限优先），证据/字段/结果日志、单文件写入所有权、共享seq/地点回查、局部后全局复核、实际动作状态核验、草稿和正式交付区别。技能缺陷单独记录，不能在项目QA里私改工具过关。
4. `tools/run_pipeline.sh`：保留原入口参数，将调度交给同目录 `pipeline.py`，使用已激活环境的 python3 或 PREVIS_PYTHON；脚本保持可执行。
5. `tools/pipeline.py`（新增）：统一预检→TTS→时长→lint→Blender→接触表/QA；新增三档及 `--deliver` 的混音、导出、验收。默认保存可查看工程；全量交付拒绝局部范围。Blender设置 `--python-exit-code 70`，不再吞QA错误。每阶段记录耗时、退出码、日志，输出 pipeline_status.json；质量失败的preview保留视频并标preview_needs_fixes，review/final返回失败，技术PASS仍等待视觉审核。输出目录使用自动释放的进程锁；内容哈希清单覆盖项目输入/时长/音频/工具/Blender版本/参数及final曝光缓存，输入变化拒绝复用旧帧、旧产物无清单拒绝接管；不自动删除旧数据。此为保守整次缓存校验，未实现逐镜烘焙依赖缓存。
6. `tools/preflight.py`（新增）：只读四个JSON，原timing求解在内存运行，不信陈旧timing.json。检查结构/ID/引用/事件与姿态字段，识别骑乘时turn或move被车辆覆盖、三维路径Z被忽略等现有限制；ERROR阻塞、WARNING要求人工复核。明确不能替代完整动作语义和验收，不硬编码T12内容。
7. `tools/accept.py`：保留G1–G13和S判据，新增contact/final阶段、显式局部范围及视频参数。核对director/dp/timing/lint/report覆盖，缺失/损坏G12图片、头部或代理证据判技术错误；final逐镜核对实际完整JPEG帧及连续全局帧号。G13流式读取帧，已有视频重新ffprobe解码计帧/24fps时间间隔并重新mpdecimate，不信旧清单；0阶段通过、1质量失败、2技术/证据错误。contact和局部不输出正式PASS；无视频final仅帧级通过，formal_pass必须完整成片证据。
8. `tools/export_edit.py`：编码前检查全镜头全帧，禁止静默跳过缺镜；逐镜片段和成片使用真实ffprobe核对帧数及24fps，失配报错；复用accept内公共证据函数。保留原编码质量与G13阈值，mpdecimate记录实际video_path；0成功、2视频已生成但G13失败、3技术/完整性失败。保留原mac字体修正。
9. `tools/previs_blender.py`：只增加观察/保存逻辑；保存前恢复全片时间范围、第一可用相机和首帧，建立镜头边界camera markers，现有VIEW_3D保存为相机视图。新增阶段内progress.json、原子写入与5秒节流，覆盖建景/烘焙/相机QA/场景QA/运动代理/渲染/保存；不把阶段百分比当全程百分比。没有改运动、构图、修复或验收判据。相机marker不动态切每镜显隐，局部烘焙仍只包含所选镜头。
10. `tools/tests/test_accept_export.py`（新增）：用临时fixture和真实FFmpeg/ffprobe测试缺证据、缺镜/缺帧、质量失败退出码、G门与S门阈值、G13冻结/3%边界、阶段范围及成片帧数。
11. `tools/tests/test_preflight.py`（新增）：临时fixture检查结构/引用、骑乘语义、忽略高度、合法动作、别名及只读性。
12. `tools/tests/test_pipeline.py`（新增）：检查输入/设置/Blender版本/曝光变更拒绝旧缓存、保留旧产物、无来源输出拒绝接管、并发锁及失败日志/阶段状态。
13. `LOCAL_CHANGES.md`：将原“保持原样”注明为部署当天状态，追加本轮全部授权修改与测试范围。

验证：独立临时fixture的单元/集成测试，及Blender 5.2.2两地点两镜24帧check/contact/final；改前改后QA报告相同、24帧解码像素逐像素相同，重新打开工程验证首相机/全片范围/marker切镜/相机视图。自带market示例另复制到独立工作目录进行完整前向交付验证，实际结果和日志见本次输出升级报告。未实测新路径的EEVEE长片性能，不声称已加速；不把工作流升级当成动作引擎能力升级。

验证工具依赖：PyYAML 6.0.3仅安装在本次工作区 `work/skill_upgrade/validator_deps`，供skill-creator quick_validate使用，未改本机运行虚拟环境或环境锁定文件。

独立前向复核后的修正（同属上述文件）：`pipeline.py`显式解析所有受支持的Blender附加参数，规范化`--shots=SH02`，拒绝未知参数；在TTS前拒绝空/未知/重复镜头，状态记录实际范围；在昂贵步骤前校验显式spec及交付时默认spec的存在、可读JSON结构；`--deliver`拒绝关闭运动代理，`--save 0`真正不保存工程。补齐相应回归。`accept.py`的完整成片技术通过字段命名为`full_technical_pass`，避免草稿技术通过被误读为正式/视觉批准；主说明同步区分preview_ready与正式档待视觉审片状态。

最终验证结果：51项回归测试全部通过（6.343秒），quick_validate通过；原/新Blender小fixture像素一致。完整market副本4镜443帧，18.458333秒，480×270/24fps，实际JPEG、timing、ffprobe帧数一致；G1–G13和S min_pov全部PASS。同输入续跑不改写443张JPEG。修正后完整入口再次验证通过，full_technical_pass仅表技术验收，保留视觉审片待办。T12的74个文本/JSON、原示例与模板78文件哈希未变。完整报告、原始验收和备份在本次outputs/previs-pro_技能升级_20261019/。

## 2026-10-19：对白焦点与镜头语言只读诊断

用户授权：新增独立只读诊断工具和测试，并补充 DIRECTOR/DP 角色说明；不改核心工具、镜头 JSON、阈值或 EP14 项目。任务备份位于 work/skill_upgrade/handoff_review_20261019_214213/。

- 新增 tools/shot_language_review.py：命令行接受 PROJECT 与必填 --output PATH，读取 director.json、dp.json 和可选 timing.json，输出 JSON 复核报告，不写项目输入。报告检查可见对白 speaker 与 DP subject/over 的差异、明确画外对白及插入/群像等合法选择、长时间听者近景对白、连续近景和 ELS、动作节拍的窄景别/静止或仅推镜覆盖，以及情绪曲线转折处覆盖未变化。每项提供镜头证据与可选导演问题；不强制“说话拍说话者”、比例或运镜，也不自动改镜头。DP 的 OTS 元数据不作为真实肩部可见证据。可读 shot.review_note、director camera_motion.hold_reason、DP static_reason 和 moves[].hold_reason 作为明确例外说明。
- 新增 tools/tests/test_shot_language_review.py：8项临时夹具测试覆盖长句听者近景、画外道具插入、合理短反应、有意重复运镜、近景/ELS长串、动作节拍覆盖、情绪转折覆盖、CLI输出与只读性。
- DIRECTOR/DP 新增可选“空间→关系→行动/细节→反应→结果”与开场/转折覆盖思考说明；不要求每镜或每节拍齐全，不设比例配额。
- 本轮测试：test_shot_language_review.py 8 tests PASS。真实 EP14 只读运行结果另按命令输出检查；工具不会自动改写剧本或项目数据。

镜头语言诊断器（2026-10-19）：新增 `tools/shot_language_review.py` 与 `tools/tests/test_shot_language_review.py`；DIRECTOR/DP 增补可选的空间、关系、行动、反应、结果覆盖思路，以及开场/转折时摄影变化的动机原则。工具只读 `director.json`、`dp.json` 和可选 `timing.json`，提供 CLI `PROJECT --output PATH`，按场景/beat输出景别、机位角度、placement/OTS元数据、镜头运动家族及逐镜重复覆盖串；检查对白主体差异、长时间听者近景、动作beat覆盖与情绪转折覆盖。离画对白、group、insert、明确反应意图和 review_note/hold_reason 会作为合法选择或解释记录；OTS字段不证明肩部实际可见。所有结果均为带证据的复核建议，无硬性比例、强制谁说话拍谁、自动修改或G13运动要求。

验证：独立诊断器测试11项通过；全套 `tools/tests` 共84项通过、1项跳过。对 `projects/ep14_ai_rooftop` 只读运行得63镜、2场、38句对白、0项对白主体差异、0条长听者对白、1条长近景串、0条ELS串、13项合法选择，合计1项复核提示。输出报告写入系统临时目录；未启动Blender。

镜头语言诊断器回归修正（2026-10-19）：读取 `timing.json` 时现同时索引shot内嵌套lines（优先于top-level旧式lines），并采用timing实际offscreen标记。长整句占据听者CU/MCU大部分时长，无论offscreen标记或泛化“听者反应”字样都会生成REVIEW；仅独立review_note/hold_reason可解释豁免，insert、also_in_frame群像和短反应例外保留。回归覆盖嵌套时码、offscreen长反应、独立理由豁免。诊断器测试12项通过，全套共94项，93项通过、1项跳过。EP14 revision_r3_baseline检出SH14/SH16/SH39三条长听者对白；当前项目验收R4为0条，未出现当前版本过度误报。



## 2026-10-19：前四项交付优化最终整合

授权与范围：谨慎增加交付协议、独立纯净分段导出、对白/镜头语言诊断、动态实际机位轴线诊断；保留原结构与G1–G13。完整技能备份和基线SHA见 work/skill_upgrade/handoff_review_20261019_214213/。

新增工具：handoff_contract.py、export_handoff.py、shot_language_review.py、capture_camera_evidence.py、review_continuity.py及对应四个测试文件；新增handoff_contract.example.json、HANDOFF_WORKFLOW.md、STUDIO_WORKFLOW.md。原SKILL/DIRECTOR/DP/QA仅补充入口、摄影覆盖思路与职责。旧核心工具、示例和原模板未改。

最终回归：共95项，94项通过、1项Windows符号链接测试跳过。真实首段393帧/16.375秒/1280×720/24fps，无音轨或字幕轨；原EP14的262个文本、JSON及blend文件未变。旧R2检出三条长听者对白，当前R4为零；保存相机各10镜50样本，旧R3五处切镜换侧，当前零处；各有一镜证据不足，当前一处切换证据不足，未强行判PASS。源manifest缺失明确记录unverified。来源文件哈希清单包含存在的blocking.json，交付目录不能处于旧渲染目录中。

完整报告：outputs/previs-pro_交付与镜头诊断升级_20261019/升级报告.md。未改已验收工程、原渲染入口或物理/相机求解器，未声称自动丰富摄影或完成全帧轴线证明。


## 2026-10-20 统筹到导演的资产理解交接

用户要求资产数量、轮廓、状态交导演。新增roles/INTAKE.md、templates/asset_director_handoff.template.json，更新SKILL、DIRECTOR、STUDIO_WORKFLOW。区分文件/身份/形态/实例、最终外形/代理、离地高度/持续运动/事件转换，逐项保留依据、未知与冲突。ready仅为内部交接，不增加默认用户审批。备份：work/skill_intake_upgrade_20261020。仅改文档及数据模板，不改引擎、阈值、管线或已交付工程；pipeline尚未自动强制此交接。模板JSON与入口引用、三项交接字段静态验证通过，未重渲染。


## 2026-10-20 导演节奏与景别职责落实

依据用户“请帮我落实导演角色，摄影稍后再说”，仅升级导演相关规范、模板和独立只读检查。修改前备份：work/skill_director_upgrade_20261020。

- DIRECTOR删除“一次成稿”，明确分镜设计、测时、连续样片、导演复审闭环；场景rhythm_design、逐镜scale_design/edit_design、director_design.md及director_review.json。
- 模板增加节拍密度/变化理由、景别可见元素/相邻关系、进出镜事件和时长理由；修正导演模板过时的mannequin代理为box。不改摄影模板。
- review_director.py分plan/measured两阶段，只读统计场景/节拍时长、镜头密度、景别序列，检查设计结构、节拍覆盖、版本/样片哈希与复审记录。相同景别/时长只警示，不强制文慢武快、特写比例或镜头配额。退出0为结构/记录齐全，1为设计缺失/错误，2为实测视觉复审未完成；不能机器证明观看或艺术质量，不替代G1–G13。
- 工具尚未接入pipeline自动门禁，工作流要求显式调用。原lint、摄影规则、摄影模板、timing、cammoves、Blender builder和pipeline哈希均未变。
- 11项针对性测试通过（0.144s）：设计缺失/覆盖、测时未审、等长镜头保留、版本过期、连续证据、样片变更、只读性等。两份JSON模板解析与入口检查通过。
- 对第17集只读诊断定位652项新设计字段/覆盖缺失和待复审记录，输出保留在上述work目录；这是旧方案缺少新增协议的诊断，不表示旧片有652个画面错误。未修改剧集JSON、工程、视频或重新渲染。


## 2026-10-20 摄影角色：故事/情绪驱动的构图、调度与镜头语言

用户授权迭代摄影并明确“不指定一定用什么，所有东西服务故事节奏和情绪节奏”。修改前备份：work/skill_dp_upgrade_20261020。

- 新增references/CINEMATOGRAPHY_STORY.md，记录ARRI/ASC/Blender原始来源及本地能力核对。推拉摇移跟定甩、环绕、低位跟拍、滚转、推轨变焦、焦点、主观/高位/隔物/反射是可选语言，不按情绪套用，不设种类、数量、三层或偏心构图配额。
- 更新DP、dp模板与STUDIO_WORKFLOW/SKILL入口；新增cinematography_review模板。要求实际物件引用、起止构图、触发与落点、演员/摄影共同调度、视觉分离、运动极值留白、明确实现状态。
- 新增review_cinematography.py，独立只读plan/measured检查设计、真实引用、被原生忽略的参数（如orbit.angle而非deg）、能力虚报和复审来源/样片哈希。静止/中心/空层均可合法保留，重复只提示复核，不自动评分美感。没有自动接入pipeline。
- handoff_contract仅在存在新cinematography元数据时将摄影与光学要求写入提示词，并标明预演未模拟效果。原无此元数据的提示词保持兼容；完整第17集13段新旧渲染提示词逐字节一致。
- 19项摄影检查/原生相机数学测试通过（0.282s）；原handoff合同17项中16通过、1原有跳过；原handoff导出9项通过（真实FFmpeg小fixture）。额外新元数据到最终提示词的集成检查通过；两份模板JSON可解析。
- 导演手册、cammoves、Blender builder、timing、lint与pipeline哈希均未变。没有声称实现光圈/移焦动画、独立光学zoom、镜面或水面反射执行器；原生dolly_zoom仍需实图确认主体比例/透视，不能以参数存在当实现证明。
- 对第17集仅做新协议只读诊断，未修改工程/JSON/已交付提示词或视频，未启动Blender。未进行新摄影样片视觉验收，不声称画面已经提升。日志与验证JSON保存在上述work目录。


## 2026-10-20 制作Agent v2：搭景、现实运动与可追溯测试

授权：用户要求继续审核搭景/动作物理、默认现实速度、只按明确设定允许例外，并自主完成小样及评估。沿用本地previs-pro；skill-creator仅用于技能结构校验，未融合其它创作流程。备份在work/skill_production_upgrade_20261020，摄影扩展旧版本由R4渲染清单SHA复原核对；accept/export改前备份在其hold_scope_backup。未改全局配置或已交付剧集。

- 更新SCENE_DESIGN/SET_BUILD/MOTION_PHYSICS/QA及入口/工作室交接；新增REAL_WORLD_MOTION原始来源说明、agent/set/motion合同模板。
- 新增review_set.py：有来源的尺度、实际锚点、基础轴对齐净空和通路审计；修正本次新工具把seg_clear返回None(畅通)反判为碰撞的错误，真实障碍名称写入报告。复杂旋转/曲面不伪称已证明。
- physics.ballistic增加默认兼容的strict参数；realistic模式按指定出手速度解析求解，不可达报错，不自动提速。motion按blocking.physics_policy启用；move支持显式加减速度，旧项目默认不变。
- 新增review_motion_physics.py：逐事件来源/条件、明确例外原文、速度上限、解析释放速度/重力、时间顺序和初始物件支撑。依据小样发现的悬空钥匙新增支撑检查；短下落仅测首次碰撞前窗口，避免混入反弹。未定量覆盖pose/turn/attach等会明确警告，不冒充全人体物理。
- 新增production_gate.py；新项目agent_contract v2接入pipeline：渲染前资产/导演/摄影/搭景，timing后轨迹，渲染后视觉记录。未连续审片不能正式deliver；旧项目无合同保留兼容，不能宣称已过v2。
- 摄影实测发现fixed忽略位移运镜，review_cinematography增加拒绝及两项回归，文档补充本机能力。小样移除原G13自动30度环绕，保留有理由的固定观察、横移和交接环绕。
- v2 accept/export的最终MP4运动评估与原代理/JPEG声明静止范围对齐，整片raw仍可见、动态3%阈值不变、全部视频帧数/24fps仍检查；未声明冻结测试仍失败。旧无v2项目仍按原整片口径。修改的是评估范围一致性，不能描述为原规则完全未变。

最终回归：153项运行，152通过、1项既有Windows符号链接跳过（17.273秒）；含真实FFmpeg静止声明与原始raw保留/未声明冻结失败、严格投掷不可达拒绝、步速/下落、初始支撑/伪造支撑、真实阻挡/门洞、来源/例外与缓存等。quick_validate通过；PyYAML只在本任务work/validator_deps，不改运行环境锁。

实际小样projects/agent_upgrade_smoke：5次独立输出保留失败与修订；最终R5为6镜373帧、15.541667秒、1280×720/24fps，2句临时对白。原G1–G13按v2声明范围通过；完整MP4 raw近重复估计16.35%，非声明动态144帧为0%，必须同时报告。保存工程373帧轨迹与函数位置最大差约1.27e-7m；实际地面峰速约1.200005/1.200001m/s；两次换持有者前锚点间距约6.7/2.9mm。2句AAC相关性约.997/.991，处理延迟约4.98ms。声音已另打包到小样工程。

已实际查看首中末、关键动作抽帧及原工程俯视；没有连续观影/独立审核，review状态保留sampled_reviewed，production measured退出2（9项对应连续复审记录待办），不能宣称电影美感/正式视觉完成。最终报告、样片和可复现项目交用户审核。后续对焦/镜面执行器、接触力/人体动作校准与复杂场景尚未由此小样证明。原渲染后只更新accept/export只读评估口径，项目输入与原帧源一致，保留原render_manifest及release_provenance，不篡改旧清单。


## 2026-10-20：相机数学、摄影硬约束与按需资源库

用户明确同意执行上一轮方案。备份：work/camera_library_upgrade_20261020/skill_before；未修改全局技能、上游版本或第17集输入。

修复cammoves的dolly_zoom重复距离倍率、焦距平滑边界不一致、Euler-Y冒充光轴滚转。新增camera_contract/review_camera_execution：有源摄影字段默认不可改，显式数值白名单与范围、独立自动修正开关、时段QA/锚点、路径/速度/高度/瞄准/目标平面性质。Blender保留越界候选，虚拟构图中心不测物理主体遮挡，可选capture_camera_trace记录首次求解到最终适配轨迹。碰撞/G13与原验收阈值不豁免。

新增library/index与12条资源（2案例、2数学验证工具、3能力、5失败），resource_library提供词语检索、按需完整条目、现有项目事实视图、输入/资源SHA与证据依赖过期检查。新项目模板与pipeline接入资源/相机合同，缓存覆盖资源。旧项目不自动注入合同；相机数学与虚拟中心修复适用于调用对应路径的项目。

验证：修复前4个数学性质测试3失败；修复后新增20项全部通过，全套173项/172通过/1现有Windows符号链接跳过，日志all_tests_r2.txt。最初全套发现缓存未区分library路径，已修并保留失败日志；两处mock成功流程夹具补真实dp输入。两个真实CLI反向测试均在Blender前阻断。skill-creator quick_validate通过。

projects/camera_library_regression对原极端三版共1441帧实际720p/24fps复测，原故事/导演/调度/摄影创作字段一致，仅加明确合同与选择记录；三个render_manifest与当前工具资源匹配。A推轨变焦全镜头部尺寸最大/最小1.01034倍；B固定机位保持；C头部锚点入框57.7%→100%，原后半段空背景消除。逐帧保存相机误差<3.78微米。原QA仍FAIL，不删旧Lint配额/代理精度警报，A/B遮挡、B过大相对拉远、C次要人物出画、A多1帧等未包装为通过。三份工程审片副本打包声音后已重新打开。抽帧与关键对照已看，未连续播放、未做独立审美盲评或跨模型比较。详见本轮交付报告与证据包。

## 2026-10-21：定时授权的剧情事件闭环与手部附件修复

用户授权凌晨2:30自主完成小闭环修复与测试，节省额度。备份：work/story_event_upgrade_20261021/skill_before。隔离回归：projects/event_handover_fix_20261021；未修改全局skill、上游版本、已交付剧集或原冻结实验。

新增story_events/review_story_events/story_event_geometry：有来源的剧情事件跨导演与DP绑定同一ID，timing后检查实际换持有人/接触锚点/跳变/放手，Blender在声明窗口的实际不透明网格上量化近似可见比例、投影尺度与连续帧；持物者身体不豁免为主体。逐帧证据与输入/工具SHA绑定，覆盖缺失、伪造通过标记或过期证据拒绝。pipeline前后门禁与accept独立S STORY接入，旧无合同项目兼容。新模板启用story_events_required，可填写实际无事件理由；画外音/有意遮挡按故事要求处理，不加镜头配额。

proxy_hands仅显式启用palm时使用项目指定米制尺寸/局部偏移，另一侧及旧球体默认不变。修复FK缺少手/肘/肩旋转矩阵导致attach.orient=true手部附件回退到躯干的错误。原冻结场景481时刻、5种锚点/道具位置旧新最大差0；同一显式手部旋转附件在旧实现与修复实现有约4–9cm位置差。

先用关键帧标定代理，再渲两条10秒240帧720p/24fps原速样片，复用声音。两种摄影的实际人物/道具网格世界矩阵全部240帧一致。交接窗口连续24帧满足本例自定功能条件；关键帧白色遮罩投影分别约99.58%/100%。修正前臂遮挡、掌面间隙和收手扫桌角：乙先按项目选定0.6m/s退开0.35m再收手；这些是代理/调度设计，非人体测量数据。

190项回归运行，189通过、1项既有Windows符号链接跳过；17项针对测试通过，quick_validate通过。提前换手与关键物出画被阻断，合法画外音通过。局部contact技术证据齐全，S STORY通过；整体contact仍因G6/G7/G11/G13失败，尤其保留原极端SH08结尾近重复警报，不为过指标增加运镜或改阈值。

240帧钥匙对人物/台面的网格表面审计未检出交叉，持物掌面间隙估计最大2.3mm；不证明所有人体部位互相无穿插、体积嵌套、真实手指抓握、接触力或生物力学。实际MP4做时序抽帧及交接窗口逐帧图复核，两份工程已回读核对声音打包。未连续播放、未主观听音、未独立盲评，未认证电影级能力。

调试直接以相对路径调用Blender曾将接触表图片写入C:/projects/event_handover_fix_20261021/corrected/contact_final。已用绝对路径在授权项目内重做证据；自动审批拒绝删除误写的285张临时PNG（blocked by policy），文件保留，未绕过拒绝。生产pipeline本身使用绝对路径，未为此改其路径规则。用户可审核交付位于本线程outputs，详见报告。

## 2026-10-21：针对剩余四门的规则核对与结尾局部回归

用户同意“先处理剩余项、复用现有片段验证”，要求拍法服务故事而非配额。备份work/targeted_review_upgrade_20261021/skill_before；隔离项目projects/targeted_review_fix_20261021。未改全局技能、冻结原实验、剧集或先前交付。

- 证据纠正：旧G6失败来自5条hands_tier_unneeded，不是head_attach失效。保持同一手部代理及实际动作，新增逐镜proxy_reason说明持物连续性；不通过隐藏手臂消警报，不声称新增抓握精度。
- 显式story_first_v1政策接入新项目合同模板。旧项目无字段保留旧规则；未知政策拒绝。G7采用现有review_director设计结构检查，不强制每场POV/高张力CU；G11将白名单拍法/密度统计留作advisories，结构/物理/未知问题继续阻断，明确spec数量条件仍执行。accept不信任输入自行写blocking:false。qa_review及lint终端输出同步政策，避免下游文字重新要求补POV；结构通过不证明故事、情绪或美感成立。
- 原SH08为8mm升高至9m并拉远；代理末8帧报警，已交付JPEG相同范围测得最长6帧，不能说原片已证实冻帧。改为35mm略高双人全景，第一次contact仍在空尾报警。实际move轨迹在19.6333秒结束，末镜由84帧裁为76帧、最后实际画面19.6667秒，不改表演速度。第二次contact及最终实际JPEG/MP4局部G1–G13与S STORY全部通过。原阈值、现实速度、相机合同保护保留，无自动creep或伪静止声明。
- 只新增268帧11.1667秒720p/24fps视频，涵盖完整SH06/07/08；前后对照裁到共有10—19.7083秒233帧9.7083秒。人物/道具世界矩阵233/233共有帧相同，钥匙位置相对运动函数最大误差约6.4e-8m。代理/实际视频近重复丢帧比例均0.37%；额外编码1秒冻结负例为9.33%并失败。保留提前换手、道具出画负例失败及2条合法画外对白。
- 全套200项、199通过、1项既有Windows符号链接跳过；10项新回归，保留规则与QA汇总修复前红例。实际查看23张时序、交接24帧、结束24帧以及对照实帧；有重叠。没有连续播放、主观听音或独立盲评。交付.blend已在实际输出路径重新打开，206—473帧、24fps、相机切换及打包声音SHA核对通过。

这是局部final验收，full_technical_pass=false，不是整片或完整v2流程通过。既有诊断夹具的asset manifest/可读交接/摄影复审等生产输入未补建，旧resource_selection输入指纹过期被如实记录，未调用完整pipeline来声称通过。原渲染清单保留：渲图后仅调整lint终端提示与qa_review文字汇总，图像生产代码/项目/声音不变，post_render_review_provenance记录两文件变化；不以旧清单续渲当前版本。来源、失败轮及工程打包于本线程outputs/预演Agent_针对性回归_20261021。


## 2026-10-21：皮皮新剧本无资产完整流程测试（实验性动物空间代理）

用户授权简模和改编，目标区分计划、执行与审核。先备份work/pipi_scale_proxy_upgrade_20261021/skill_before；项目projects/pipi_rescue_eval_20261021。现实比例门禁新增review_scale/REAL_SCALE_PROFILES，模板physical_scale_required；已知类别仅A5薄册/海棠果，一手尺寸来源和自定厚度分开。实际组件首中末尺寸与原始数值/SHA验证，异常1m薄册计划拒绝，实际网格厚10倍在39帧检出。

新增可选proxy_geometry非人形组合及path3d米制Hermite空间路径，平移速度/加速度解析极值拒绝超限；仅运动学，不是动物解剖、步态或飞行载重模拟。修复承托轨书写在后导致jump起跳高度取错，且移动载体取真正起跳时刻世界位置；反序测试红转绿。修正raised door锚点忽略hinge.z；custom head连接实际网格审计不套人类公式；carrier-actor碰撞考虑Z与近接网格。新增本地临时合成动物/叶声，未外调TTS或付费视频生成。

215项回归运行，214通过、1项既有Windows符号链接跳过。三轮实际关键帧复审后按预算保留缺陷；完整contact与31秒/744帧720p/24fps带声MP4已由pipeline编码验收，状态preview_needs_fixes，正式验收FAIL、无技术缺证、视觉签核pending。G1/G3/G13失败未改阈值。实际MP4时序62帧、接住25帧、下背25帧审看，有重叠；工程实际回读打包声音SHA一致，未连续播放/主观听音/独立盲评。

暴露未修缺口：path3d低速切线朝向跳变、角速度未设上限，接住附近鸟转向约905°/s；多动物避碰覆盖不足，16时刻网格抽检15条角色对表面交叉；phase_deg未知字段被忽略；吃果/受惊/温情的表演分解不足；远景小主角和溪流信息不够可读。旧车辆包围盒报鸟/崖穿模，但同窗网格表面复测无交叉、采样最近距离约0.159m；旧近鸟安全带也命名成穿模，未因此改判原门通过。新动物路径仍实验性，不能用于声称现实运动整体受控或Agent稳定。

实际重力下坠误差约8.1e-7m；catch锚点gap约0、接触前相对速度0.169m/s、实际脚面至鸟背估计约7.2mm；提前0.2秒附着负例拒绝。数值是本例工程条件，非行业标准。交付位于本线程outputs/皮皮逃生_完整流程测试_20261021。最终渲图后没有再改图像生产工具/项目输入；仅本日志与离线审计/打包文件补充证据，禁止拿旧目录续渲工具变化。
