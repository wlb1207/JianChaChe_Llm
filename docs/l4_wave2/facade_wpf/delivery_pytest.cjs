// The locked delivery package resolves absolute paths in its generated receipt.
// Use CPython's POSIX runtime with *separate* workspace and test-output mounts.
// Preserve the original checkout name for its dynamic forbidden-brand assertion.
// NODEFS maps both trees to their real E: locations. No fixture or test replacement.
const path = require("node:path");
const fs = require("node:fs");
const root = path.resolve(__dirname, "../../..");
const build = path.join(root, "LlmWpfPrototype/.build_out");
const audit = path.join(build, "audit/python");
const tmp = fs.mkdtempSync(path.join(build, "temp/delivery-"));
const {loadPyodide} = require(path.join(build, "wasm/node_modules/pyodide"));

(async () => {
    const py = await loadPyodide({env: {TMPDIR: "/out", PYTEST_DISABLE_PLUGIN_AUTOLOAD: "1"}});
    await py.loadPackage(["numpy", "scipy", "jsonschema"]);
    const FS = py.FS;
    const mount = (folder, dest) => {
        FS.mkdirTree(dest);
        FS.mount(FS.filesystems.NODEFS, {root: folder}, dest);
    };
    const repo = "/workspace/" + path.basename(root);
    mount(path.join(root, "IntelligentDesignEngine"), repo + "/IntelligentDesignEngine");
    mount(path.join(build, "pytest"), "/test-tools");
    mount(tmp, "/out");
    py.globals.set("project", repo);
    const code = await py.runPythonAsync([
        "import sys, os",
        "sys.dont_write_bytecode=True",
        "sys.path[:0]=[project,'/test-tools']",
        "os.chdir(project)",
        "import pytest",
        "print(sys.version, pytest.__version__, flush=True)",
        "pytest.main(['--capture=sys','-vv','--tb=short','-p','no:cacheprovider','--basetemp=/out/temp',",
        "             '--junitxml=/out/results.xml','IntelligentDesignEngine/tests/test_l4_delivery.py'])"
    ].join("\n"));
    fs.copyFileSync(path.join(tmp,"results.xml"), path.join(audit,"test_l4_delivery.xml"));
    process.exitCode = Number(code);
})().catch(err => { console.error(err.message); process.exitCode = 1; });
