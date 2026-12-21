## 3C 统一工程知识库、多模型接入、动作扩展与主界面闭环

本节对应 wave3c_evidence.json，版本为 0A-3C，基线 e96cf5f。
六类只读工程知识库均返回 1 条结构化命中，命中数为
standards=1 / cases=1 / mother_vehicle=1 / parameter_constraints=1 / functional_modules=1 / simulation_knowledge=1。
每条命中都保留 StoreId、SourceId、Title、Snippet 和 Provenance，案例源只读 clean_pigp_v3_dataset.csv，显式排除 217 条 QUARANTINED 旧样本。

自定义材料从 JC_CUSTOM_MATERIALS_PATH 优先读取，缺失时回到 %LOCALAPPDATA%/SanliuIntelligentDesign/custom-materials.json，再缺失则保持内置材料卡逐字节结果。字段校验 fail-closed，合法材料带有 isCustomAiRetrieved=True、custom_material_source=True 和 native_sw_material_review_required=True。自定义材料使用真实 E、rho、yield 物理先验，特征域外返回 OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY，不会静默回退 Q355B。

模型 ID 允许 gpt-*、deepseek-*、qwen*、claude-*、gemini-*、glm-*、doubao-* 和 org/model:tag 等安全 ID，保留模式、协议、HTTPS 或本地回环 URI 与路由指纹校验。3C 回归实际覆盖 deepseek-reasoner 与 qwen-max，非法空白、空格、换行和注入字符均拦截。

决策动作 PROPOSE_TOPOLOGY 只允许 standard / FRXFR / K_BRACE / X_BRACE 与 30°–45° 连续倾角，输出范围固定为 APDL_CONCEPT，不进入 cad_verified_domain。RELAX_CONSTRAINT 只形成包含 field、current_value、proposed_value、reason 和 requires_user_confirmation=true 的提案，控制器强制返回 CLARIFICATION_REQUIRED，不改硬锁，不启动求解。

主窗口保持 4 张欢迎卡和原有 RoleDisplay 取值。断面抽屉按 1–5 排列。需求框显示完整的四行预填文本，风嘴选项、高度标签和输入框成组排列。卡片 5 的母型模式锁定名义倾角 32°，另列实测弦杆轴线 31.8908°。概念模式允许在 30°–45° 内连续调节。卡片同时显示受控腹杆拓扑、Clean 0A-3A 三态 OOD、预算与硬锁、验收层级和六类知识命中摘要。待预筛和待验收为灰蓝色，可用和已验证为绿色，边界、占用中和待 CAD 为琥珀色，拒判和超限为红色。

离屏渲染输出 3 张 1920×1200 PNG。

- 主页 `E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/01_main_home.png`
- 抽屉首屏，卡片 1–3 与完整 2D 断面图 `E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/02_main_cross_section_drawer.png`
- 抽屉底部，卡片 4–5 与闭环控件 `E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/03_main_cross_section_3c_card.png`

本地 Python 3C 测试 5 项，C# 3C 断言 13 项，非 GPT 模型 2 个，拓扑与松弛动作协议测试 5 项。在线与离线证据均不调用线上 LLM，wave3c_evidence.json SHA-256 为 8a5acddbb20154cf0128cf7ebe6e96b21d7dcb8dfcbfc5f5ce3264899fd11008，两种模式必须逐字节一致。
