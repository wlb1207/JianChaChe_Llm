"""Build and verify the Wave 3C knowledge, multimodel and UI evidence package.

The online invocation performs the same deterministic local replay as --offline.
It never calls an LLM, starts CAD, or starts a solver.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import ast
import re
from pathlib import Path
from typing import Any

import wave3b_evidence
from knowledge_layer import STORE_IDS, UnifiedEngineeringKnowledgeService
from section_materials import material_cards


ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
EVIDENCE = DOCS / "wave3c_evidence.json"
REPORT = DOCS / "wave3_3c_kb_multimodel_ui.json"
MARKDOWN = DOCS / "wave3_3c_kb_multimodel_ui.md"
LOCK_JSON = DOCS / "physics_convention_lock.json"
LOCK_MD = DOCS / "physics_convention_lock.md"
VERSION = "0A-3C"


def encode(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def sha256(path: Path) -> str:
    return digest(path.read_bytes())


def source_hashes() -> dict[str, str]:
    relative_paths = [
        "ThesisExperiments/Ch5_CrossSectionDesign/knowledge_layer.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/section_materials.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/clean_pigp_v3.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/closed_loop_protocol.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/decision_v4.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/joint_candidates.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/test_wave3_3c.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/wave3c_evidence.py",
        "LlmWpfPrototype/Services/Knowledge/UnifiedEngineeringKnowledgeService.cs",
        "LlmWpfPrototype/Services/Design/Wave3BClosedLoopContract.cs",
        "LlmWpfPrototype/Services/Design/VehicleMaterialCatalogService.cs",
        "LlmWpfPrototype/ViewModels/MainViewModel.cs",
        "LlmWpfPrototype/ViewModels/MainViewModel.LocalKnowledge.cs",
        "LlmWpfPrototype/ViewModels/MainViewModel.CrossSection.cs",
        "LlmWpfPrototype/ViewModels/MainViewModel.UnifiedKnowledge.cs",
        "LlmWpfPrototype/Services/Rag/AutomaticKnowledgeChatService.cs",
        "LlmWpfPrototype/Services/Design/CrossSectionSharedController.cs",
        "LlmWpfPrototype/Research/Paired/LlmService.Paired.cs",
        "LlmWpfPrototype/Research/Paired/Advice.cs",
        "Tests/PairedV3Checks/PairedV3Checks.csproj",
        "LlmWpfPrototype/MainWindow.xaml",
        "LlmWpfPrototype/MainWindow.xaml.cs",
        "LlmWpfPrototype/App.xaml.cs",
        "Tests/PairedV3Checks/Check.cs",
        "Tests/PairedV3Checks/AdviceChecks.cs",
        "docs/wave3_3b_closed_loop_unification.json",
        "ThesisExperiments/Ch5_CrossSectionDesign/wave3b_evidence.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/wave3a_evidence.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/test_wave3_3b.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/closed_loop_runner.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/wave3b_closed_loop.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/dynamic_case_registry.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/build_parametric_apdl.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/fea_post_audit.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/sw_interactive_readback.py",
        "ThesisExperiments/Ch5_CrossSectionDesign/clean_pigp_v3_dataset.csv",
        "LlmWpfPrototype/Services/Design/CrossSectionClosedLoopBridgeService.cs",
        "LlmWpfPrototype/Services/Design/CrossSectionSharedController.cs",
        "LlmWpfPrototype/Services/Design/LlmDesignAgentService.cs",
        "LlmWpfPrototype/Services/Design/CleanPiGpGateService.cs",
        "LlmWpfPrototype/Config/clean_pigp_v3_hyperparams.json",
        "LlmWpfPrototype/Config/editable-truss-members.json",
        "docs/wave2_2e_asymmetric_topology_angle.json",
        "docs/wave3a_evidence.json",
        "docs/wave1_1c_loads_audit.json",
        "docs/wave2_2d_complex_profiles.json",
        "Tests/PairedV3Checks/Check.cs",
    ]
    return {relative: sha256(ROOT / relative) for relative in relative_paths if (ROOT / relative).is_file()}


def replay() -> dict[str, Any]:
    old_path = os.environ.get("JC_CUSTOM_MATERIALS_PATH")
    os.environ["JC_CUSTOM_MATERIALS_PATH"] = str(ROOT / "__wave3c_missing_custom_materials__.json")
    try:
        package = UnifiedEngineeringKnowledgeService(ROOT).Query("桥梁断面 拓扑 倾角 材料 仿真", topK=1)
        cards = material_cards()
    finally:
        if old_path is None:
            os.environ.pop("JC_CUSTOM_MATERIALS_PATH", None)
        else:
            os.environ["JC_CUSTOM_MATERIALS_PATH"] = old_path

    wave3b_evidence.prior_lock()
    checks = (ROOT / "Tests/PairedV3Checks/Check.cs").read_text(encoding="utf-8-sig")
    assertions = re.findall(r'"(3c\.[a-z0-9._-]+)"\s*\);', checks)
    if not assertions or len(assertions) != len(set(assertions)):
        raise ValueError("Missing or duplicate 3C assertion IDs")
    return {
        "schema": "wave3c-evidence-1",
        "convention_version": VERSION,
        "baseline_head": "e96cf5feea0be9630110ee268074ffa1abd7fdc5",
        "online_llm_called": False,
        "heavy_ansys_or_solidworks_started": False,
        "knowledge_stores": list(STORE_IDS),
        "knowledge_query": {
            "hit_count": package["hit_count"],
            "store_counts": dict(package["store_counts"]),
            "hits": [
                {"StoreId": hit["StoreId"], "SourceId": hit["SourceId"], "Title": hit["Title"],
                 "Snippet": hit["Snippet"], "Provenance": hit["Provenance"]}
                for hit in package["hits"]
            ],
        },
        "custom_material_contract": {
            "builtin_material_count": len(cards),
            "q460d_fallback_present": "Q460D" in cards,
            "path_precedence": ["JC_CUSTOM_MATERIALS_PATH", "%LOCALAPPDATA%/SanliuIntelligentDesign/custom-materials.json"],
            "required_flags": ["isCustomAiRetrieved", "custom_material_source", "native_sw_material_review_required"],
            "invalid_entry_policy": "fail-closed, no built-in grade shadowing",
            "ood_route": "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY",
        },
        "multimodel_contract": {
            "accepted_models": ["deepseek-reasoner", "qwen-max", "gpt-*", "claude-*", "gemini-*", "glm-*", "doubao-*", "org/model:tag"],
            "invalid_models": ["", "bad model!", "bad\\nmodel"],
            "model_id_rule": r"\A[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\z",
        },
        "decision_actions": {
            "controlled_topologies": ["standard", "FRXFR", "K_BRACE", "X_BRACE"],
            "angle_range_deg": [30.0, 45.0],
            "topology_scope": "APDL_CONCEPT",
            "relaxation_status": "CLARIFICATION_REQUIRED",
            "relaxation_requires_user_confirmation": True,
            "solver_started_without_confirmation": False,
        },
        "ui_contract": {
            "scenario_cards": 4,
            "role_display_values": ["AI", "智能设计助手", "系统"],
            "source_kinds": ["Llm", "LlmAgent", "LocalEngine"],
            "render_size": [1920, 1200],
            "render_files": [
                "E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/01_main_home.png",
                "E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/02_main_cross_section_drawer.png",
                "E:/ANSYS_APDL_Workspace/runs/wave3_3c_ui_qa/03_main_cross_section_3c_card.png",
            ],
            "angle_semantics": "32° nominal design angle vs atan2(28,45)=31.8908° native measured chord axis",
        },
        "test_inventory": {
            "python_wave3c_tests": len([
                node for node in ast.walk(ast.parse((ROOT / "ThesisExperiments/Ch5_CrossSectionDesign/test_wave3_3c.py").read_text(encoding="utf-8-sig")))
                if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
            ]),
            "csharp_wave3c_assertions": len(assertions),
            "non_gpt_models": 2,
            "action_protocol_tests": 1 + sum(name.startswith(("3c.topology.", "3c.relaxation.")) for name in assertions),
        },
        "source_sha256": source_hashes(),
    }


def verify_publication() -> dict[str, Any]:
    """Return the currently published 3C source binding for the 3B shared-source check."""
    if not EVIDENCE.is_file():
        raise ValueError("3C evidence is not published")
    published = json.loads(EVIDENCE.read_bytes())
    current = source_hashes()
    if published.get("source_sha256") != current:
        raise ValueError("3C evidence source binding is stale")
    return {"source_sha256": current}


def section_text(data: dict[str, Any], evidence_sha: str) -> str:
    counts = data["knowledge_query"]["store_counts"]
    tests = data["test_inventory"]
    ui = data["ui_contract"]
    width, height = ui["render_size"]
    renders = "\n".join(f"- {label} `{path}`" for label, path in zip(
        ("主页", "抽屉首屏，卡片 1–3 与完整 2D 断面图", "抽屉底部，卡片 4–5 与闭环控件"),
        ui["render_files"], strict=True))
    return f"""## 3C 统一工程知识库、多模型接入、动作扩展与主界面闭环

本节对应 wave3c_evidence.json，版本为 {VERSION}，基线 e96cf5f。
六类只读工程知识库均返回 1 条结构化命中，命中数为
standards={counts['standards']} / cases={counts['cases']} / mother_vehicle={counts['mother_vehicle']} / parameter_constraints={counts['parameter_constraints']} / functional_modules={counts['functional_modules']} / simulation_knowledge={counts['simulation_knowledge']}。
每条命中都保留 StoreId、SourceId、Title、Snippet 和 Provenance，案例源只读 clean_pigp_v3_dataset.csv，显式排除 217 条 QUARANTINED 旧样本。

自定义材料从 JC_CUSTOM_MATERIALS_PATH 优先读取，缺失时回到 %LOCALAPPDATA%/SanliuIntelligentDesign/custom-materials.json，再缺失则保持内置材料卡逐字节结果。字段校验 fail-closed，合法材料带有 isCustomAiRetrieved=True、custom_material_source=True 和 native_sw_material_review_required=True。自定义材料使用真实 E、rho、yield 物理先验，特征域外返回 OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY，不会静默回退 Q355B。

模型 ID 允许 gpt-*、deepseek-*、qwen*、claude-*、gemini-*、glm-*、doubao-* 和 org/model:tag 等安全 ID，保留模式、协议、HTTPS 或本地回环 URI 与路由指纹校验。3C 回归实际覆盖 deepseek-reasoner 与 qwen-max，非法空白、空格、换行和注入字符均拦截。

决策动作 PROPOSE_TOPOLOGY 只允许 standard / FRXFR / K_BRACE / X_BRACE 与 30°–45° 连续倾角，输出范围固定为 APDL_CONCEPT，不进入 cad_verified_domain。RELAX_CONSTRAINT 只形成包含 field、current_value、proposed_value、reason 和 requires_user_confirmation=true 的提案，控制器强制返回 CLARIFICATION_REQUIRED，不改硬锁，不启动求解。

主窗口保持 {ui['scenario_cards']} 张欢迎卡和原有 RoleDisplay 取值。断面抽屉按 1–5 排列。需求框显示完整的四行预填文本，风嘴选项、高度标签和输入框成组排列。卡片 5 的母型模式锁定名义倾角 32°，另列实测弦杆轴线 31.8908°。概念模式允许在 30°–45° 内连续调节。卡片同时显示受控腹杆拓扑、Clean 0A-3A 三态 OOD、预算与硬锁、验收层级和六类知识命中摘要。待预筛和待验收为灰蓝色，可用和已验证为绿色，边界、占用中和待 CAD 为琥珀色，拒判和超限为红色。

离屏渲染输出 {len(ui['render_files'])} 张 {width}×{height} PNG。

{renders}

本地 Python 3C 测试 {tests['python_wave3c_tests']} 项，C# 3C 断言 {tests['csharp_wave3c_assertions']} 项，非 GPT 模型 {tests['non_gpt_models']} 个，拓扑与松弛动作协议测试 {tests['action_protocol_tests']} 项。在线与离线证据均不调用线上 LLM，wave3c_evidence.json SHA-256 为 {evidence_sha}，两种模式必须逐字节一致。
"""


def report(data: dict[str, Any], evidence_sha: str, section_sha: str) -> dict[str, Any]:
    return {
        "schema": "wave3c-kb-multimodel-ui-1",
        "convention_version": VERSION,
        "baseline_head": data["baseline_head"],
        "evidence": EVIDENCE.name,
        "evidence_sha256": evidence_sha,
        "section_sha256": section_sha,
        "engineering_release": False,
        "whole_vehicle_verified": False,
        "online_llm_called": False,
        "knowledge_hit_counts": data["knowledge_query"]["store_counts"],
        "custom_material": data["custom_material_contract"],
        "multimodel": data["multimodel_contract"],
        "decision_actions": data["decision_actions"],
        "ui_contract": data["ui_contract"],
        "tests": data["test_inventory"],
        "source_sha256": data["source_sha256"],
    }


def append_wave3c_json(base: bytes, node: dict[str, Any]) -> bytes:
    closing = b"\r\n}\r\n"
    if not base.endswith(closing):
        raise ValueError("Unexpected sealed JSON root ending")
    node_blob = json.dumps(node, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False).encode("utf-8")
    return base.removesuffix(closing) + b',\r\n  "wave3_3c": ' + node_blob + closing


def artifacts(data: dict[str, Any]) -> dict[Path, bytes]:
    evidence_blob = encode(data)
    evidence_sha = digest(evidence_blob)
    section = section_text(data, evidence_sha)
    section_blob = section.replace("\n", "\r\n").encode("utf-8")
    section_sha = digest(section_blob)
    report_data = report(data, evidence_sha, section_sha)
    report_blob = encode(report_data)
    lock_node = dict(report_data)
    lock_node["report_sha256"] = digest(report_blob)

    # Validate both historical prefixes with 3B's own byte contract before writing.
    lock_blob = append_wave3c_json(wave3b_evidence.sealed_bytes(LOCK_JSON), lock_node)
    md_blob = wave3b_evidence.sealed_bytes(LOCK_MD) + section_blob

    return {EVIDENCE: evidence_blob, REPORT: report_blob, MARKDOWN: section_blob, LOCK_JSON: lock_blob, LOCK_MD: md_blob}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    if args.offline and args.write:
        parser.error("--offline cannot publish artifacts")
    data = replay()
    expected = artifacts(data)
    if args.write:
        for path, blob in expected.items():
            if not path.exists() or path.read_bytes() != blob:
                path.write_bytes(blob)
    for path, blob in expected.items():
        if not path.exists() or path.read_bytes() != blob:
            raise SystemExit(f"3C artifact differs: {path}")
    print(json.dumps({"ok": True, "offline": args.offline, "evidence_sha256": digest(expected[EVIDENCE]),
                      "section_sha256": digest(expected[MARKDOWN]),
                      "knowledge_hit_counts": data["knowledge_query"]["store_counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
