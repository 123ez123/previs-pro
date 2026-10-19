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
