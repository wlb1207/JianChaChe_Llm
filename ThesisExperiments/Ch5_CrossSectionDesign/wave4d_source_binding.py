"""Read-only revision bindings for replaying the 3C/4A/4B receipts on Wave 4D-1.

A release hash is never taken from a working tree instead of reading the Git blob.
Only paths with an explicit second digest below can have two different versions.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

REVISION = "52ee193aa9736e523d64b40e7413ef6bb6bf8c65"
RECEIPT = "docs/wave4b_kb_evidence.json"
RECEIPT_SHA256 = "7f0ef692869aaa7be1eddd3507e61749d2748568386e269fc9b6783bfebd3de2"
# Raw bytes of the reviewed 4D-1 files that also occur in an earlier source map.
CURRENT = {
    "LlmWpfPrototype/MainWindow.xaml": "dfdae73cf09cb28c78fb745b0bb86aab30decc0dbe79bcccb135a1b41219acb0",
    "LlmWpfPrototype/MainWindow.xaml.cs": "c55141cdfa8726d1434fc84bc6b3c30f86cb88aa85579f7db317d113741ed5ef",
    "LlmWpfPrototype/Models/DesignProjectModels.cs": "b7ca9e30c96c0a055eb54cfa0382841071708e407ad92bbc0e435485b6f18f27",
    "LlmWpfPrototype/Presentation/BridgeSectionSchematic.cs": "5a6486130c18147a281e8376f609446bcb8620bd6989e9f1da4a05e3ff9cb218",
    "LlmWpfPrototype/Services/Chat/ChatTurnRouter.cs": "947e24528dccc5f79f7b04e63940409455fb9f60f2c95c6945dcf867dcf70bbd",
    "LlmWpfPrototype/Services/Design/CrossSectionClosedLoopBridgeService.cs": "e05b6686afe4358c292e2bd9d08aee9726eee560bb7ca9b0bf50b2568918157f",
    "LlmWpfPrototype/Services/Design/LlmDesignAgentService.cs": "56dd25735311f2ba4fcf2214b2708548156c9c97372830986b2ad5bbc5f33b11",
    "LlmWpfPrototype/Services/Design/VehicleMaterialCatalogService.cs": "61125dda1b2638bf816805ad4dc82e569af0a432f13357d6bdad51fe98cb9301",
    "LlmWpfPrototype/Services/Knowledge/IWebKnowledgeFallbackService.cs": "6b093aa3ed8512b9c8cce35d92f10ed8de3c25f285a8cdcff74c46eef4e2ee8a",
    "LlmWpfPrototype/Services/Knowledge/WebKnowledgeFallbackService.cs": "024272021f26c81fe559b686d03be1fde38f7ac84b0e09d340e5a3e0a9b34edc",
    "LlmWpfPrototype/Services/Knowledge/UnifiedEngineeringKnowledgeService.cs": "ea79df1d8591c3413fe1fbbcb0a693275bd72d4dbcc112527d5b801d11af0f02",
    "LlmWpfPrototype/Services/Rag/AutomaticKnowledgeChatService.cs": "8b13df0750617dc4ac0230e7ef20f25174ed436cedc255c289c54ffff8d6d2e8",
    "LlmWpfPrototype/Services/Rag/LocalKnowledgeChatService.cs": "86f79ff77d540febacafa1bbd28d6ab2d572a1795c5a424b8ea9ee25d988ec20",
    "LlmWpfPrototype/Services/Rag/LocalKnowledgeSearchService.cs": "e0c40f16940082737febd9fadbd2f490a5d6a21feb70b432ae63ba02567d100f",
    "LlmWpfPrototype/ViewModels/MainViewModel.AdaptiveLayout.cs": "327d827e2364aad2e61dfc4df85d1539b99a98bb038d6e653d04ffff46300ea6",
    "LlmWpfPrototype/ViewModels/MainViewModel.CrossSection.cs": "b4b02c6d7e88f328d72c90309e850bf755f3222c96941a3f2fbc76693f8066f1",
    "LlmWpfPrototype/ViewModels/MainViewModel.cs": "69081a4a4485da9adae8a1fc5b178033adeb67f418ab820450c1db7cd6895e12",
    "LlmWpfPrototype/ViewModels/MainViewModel.DesignCanvas.cs": "0e3f3426d689b449277a941a52af3ea44eaa8a64987b32a8eb5769f4b169c193",
    "LlmWpfPrototype/ViewModels/MainViewModel.LocalKnowledge.cs": "b9a0ae88c50686e643edc5872d31ac06353ac100c4aff7b81f92cf1e2b98281a",
    "LlmWpfPrototype/ViewModels/MainViewModel.Projects.cs": "3a8da132ff0089a93b8b15177fcbcdb2cc84e57ffc8208b6856cc964e67a5eb8",
    "LlmWpfPrototype/ViewModels/MainViewModel.SectionConversation.cs": "6e00487612eedf57825cf7a538dd8f5e0027bff143773d001ed1c0cac9d610fa",
    "LlmWpfPrototype/ViewModels/MainViewModel.TaskIsolation.cs": "de9f0ac41fff7cf8e3760605feab09f1ce262ecfb4f05425e494955d941bf765",
    "LlmWpfPrototype/ViewModels/MainViewModel.UnifiedKnowledge.cs": "8f47a26288fdd2621c281e3e754460a26f1caff7dc77741cb19decb72412276b",
    "Tests/PairedV3Checks/Check.cs": "0a9c2da2ffc1d7ec3f2eb06bd3d9f2cfa9d9582dd6276eb112d011dbc8391651",
    "Tests/PairedV3Checks/PairedV3Checks.csproj": "7e1b2933a626f9e7cb1bc9bf01857a7b1d76f6ac6de180c441b1efb29167a8ac",
    "Tests/RagEntryChecks/Wave4BKnowledgeChecks.cs": "12ae3d8009bdf68af17d509957cd81b0adbe04da24f86b2dafb15cdc76cd669d",
    "Tests/RagEntryChecks/Program.cs": "7e0eceb9a1b533f60533f87a16cf7661fc5807e9f306141e1010e9d94143d8ef",
    "ThesisExperiments/Ch5_CrossSectionDesign/decision_v4.py": "b98f8d708fc8a94cbfe91b3f29921ad7dbd481159cad4ed3cec8102520fc018c",
    "ThesisExperiments/Ch5_CrossSectionDesign/joint_candidates.py": "ff2ed7114dd3894cc21cbd736db51b726b5f7c912481bef1f30251362032bcfd",
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4b_kb_evidence.py": "da537d52fa25588406aa59aeb2d484101cdfde72662208a843f77450f76b08f6",
    "ThesisExperiments/Ch5_CrossSectionDesign/wave4b_layout.py": "40cf2067c58265f38cab40354ba081e41782000e3eb88c17d92e4a0ff7614a5f"
}


def _sha(blob):
    return hashlib.sha256(blob).hexdigest()


def _release_blob(root, name):
    return subprocess.check_output(["git", "cat-file", "blob", REVISION + ":" + name], cwd=root)


def verify_versions(root: Path, sealed_3c: dict):
    """Require an unchanged complete 4B receipt and both file versions for each shared path."""
    published_bytes = _release_blob(root, RECEIPT)
    if _sha(published_bytes) != RECEIPT_SHA256 or (root / RECEIPT).read_bytes() != published_bytes:
        raise ValueError("4B receipt differs from its published Git revision")
    published = {**sealed_3c, **json.loads(published_bytes)["source_sha256"]}
    versions = {}
    for name, reviewed in CURRENT.items():
        if name not in published or not name.endswith((".cs", ".csproj", ".xaml", ".py")):
            raise ValueError("Unexpected 4D-1 source binding: " + name)
        working = _sha((root / name).read_bytes())
        if working != reviewed:
            raise ValueError("Unreviewed 4D-1 working source: " + name)
        blob = _release_blob(root, name)
        historical = _sha(blob)
        if historical != published[name]:
            # Earlier Windows receipts include the CRLF checkout convention.
            historical = _sha(blob.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        if historical != published[name]:
            raise ValueError("Historical source mismatch at 4B: " + name)
        versions[name] = (working, historical)
    return versions


def replay_sources(current, versions):
    """Return the historical *input* of the earlier verifier, retaining its exact inventory."""
    restored = current.copy()
    for name in current.keys() & versions.keys():
        expected, historical = versions[name]
        if current[name] != expected:
            raise ValueError("Working source changed during replay: " + name)
        restored[name] = historical
    return restored
