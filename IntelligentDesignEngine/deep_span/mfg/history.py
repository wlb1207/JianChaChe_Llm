"""Read-only provenance for the V2 and elevation archives. Never execute old code."""
import hashlib
import subprocess

from ..ansys_compiler import require


def verify_bindings(root, expected, current, revision):
    """Verify published data on disk and source bytes at the publication commit."""
    data = {k:v for k,v in expected.items() if not k.endswith(".py")}
    require(data=={k:v for k,v in current.items() if not k.endswith(".py")},"artifact signature")
    sources = sorted(k for k in expected if k.endswith(".py"))
    require(sources and all(k.startswith("IntelligentDesignEngine/") and
            k in current and ".." not in k and "\n" not in k for k in sources),"source inventory")
    request = "".join(f"{revision}:{k}\n" for k in sources)
    proc = subprocess.run(["git","--no-optional-locks","cat-file","--batch"],cwd=root,
                          input=request.encode(),stdout=subprocess.PIPE,check=True)
    pos = 0
    for name in sources:
        end = proc.stdout.index(b"\n",pos)
        _,kind,size = proc.stdout[pos:end].split()
        buf = proc.stdout[end+1:end+1+int(size)]
        pos = end+int(size)+2
        require(kind==b"blob" and expected[name] in {
            hashlib.sha256(b).hexdigest() for b in (buf,buf.replace(b"\n",b"\r\n"))},
            "archived source signature "+name)
    return dict(revision=revision,verified_source_files=len(sources),
                verified_data_files=len(data),matches_current_sources=expected==current,
                engineering_release=False)
