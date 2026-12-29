"""Immutable, content-addressed copies of self-contained, native v26 part documents."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import shutil
import uuid

from .bundle import digest, read, write
from .hierarchy import require
from .schema import (DEFAULT_EXPORTS_DIR, DEFAULT_MODELS_DIR, SW_VERSION_TARGET,
                     cad_path, canonical_sha256)


def cache_key(part, context):
    """Omit assembly paths and quantities. Retain all local geometry and custom properties."""
    shape = asdict(part)
    for field in ("instance_ids", "instance_count", "part_path"):
        shape.pop(field)
    return canonical_sha256(dict(part=shape, context=context, engineering_release=False))


def cache_context(database, template):
    return dict(database=digest(database), template=digest(template), version=SW_VERSION_TARGET,
                features=digest(Path(__file__).with_name("features.py")),
                driver=digest(Path(__file__).with_name("com_driver.py")), engineering_release=False)


def _paths(key):
    binary = Path(DEFAULT_MODELS_DIR)/"part_cache"/key[:2]/(key+".SLDPRT")
    index = Path(DEFAULT_EXPORTS_DIR)/"part_cache"/key[:2]/(key+".json")
    require(cad_path(binary,DEFAULT_MODELS_DIR,".SLDPRT")==binary and
            cad_path(index,DEFAULT_EXPORTS_DIR,".json")==index,"redirected template cache")
    return binary,index


def _copy(source, target, sha):
    """Publish a separate document. No link to the cache or to another assembly."""
    require(cad_path(target,DEFAULT_MODELS_DIR,".SLDPRT")==target and not target.exists(),
            "unsafe template destination")
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp=target.with_suffix("."+uuid.uuid4().hex+".partial")
    try:
        with source.open("rb") as inp, tmp.open("xb") as out:
            shutil.copyfileobj(inp,out,1024**2)
        require(digest(tmp)==sha,"changed native cache bytes")
        tmp.rename(target)
    finally:
        tmp.unlink(missing_ok=True)


def store(part,context,target,evidence):
    key=cache_key(part,context)
    binary,index=_paths(key)
    require(evidence["rebuild"]["clean"] and evidence["save"]["ok"] and
            evidence["save"]["warning_mask"]==evidence["save"]["error_mask"]==0 and
            evidence["grade"]==part.material_grade and target==Path(part.part_path),
            "invalid source for native cache")
    sha=digest(target)
    _copy(target,binary,sha)
    item=dict(key=key,sha256=sha,part_sha256=part.part_sha256,context=context,
              source_save=evidence["save"],engineering_release=False)
    write(index,dict(item,record_sha256=canonical_sha256(item)),True)
    return dict(key=key,hit=False,native_sha256=sha,engineering_release=False)


def _validated_entry(part,key):
    require(len(key)==64 and all(c in "0123456789abcdef" for c in key),"invalid cache key")
    binary,index=_paths(key)
    require(binary.is_file() and index.is_file(),"incomplete native template cache "+key)
    item=read(index)
    seal=item.pop("record_sha256")
    saved=item["source_save"]
    require(canonical_sha256(item)==seal and cache_key(part,item["context"])==key and
            item["key"]==key and item["engineering_release"] is False and
            item["part_sha256"]==part.part_sha256 and item["sha256"]==digest(binary)
            and saved["ok"] and saved["error_mask"]==saved["warning_mask"]==0,
            "invalid native template cache "+key)
    return binary,item


def validate_copy(part,rec,db_sha):
    """Replay a cache receipt without starting native CAD or changing the cache."""
    data=rec["evidence"]
    cache=data["cache"]
    key=cache["key"]
    binary,item=_validated_entry(part,key)
    context=item["context"]
    target=Path(part.part_path)
    require(cache["engineering_release"] is False and cache["native_sha256"]==rec["sha256"]
            ==item["sha256"] and not binary.samefile(target) and
            context["version"]==SW_VERSION_TARGET and context["database"]==db_sha and
            context["features"]==digest(Path(__file__).with_name("features.py")) and
            context["driver"]==digest(Path(__file__).with_name("com_driver.py")) and
            item["source_save"]==data["save"],"native part copy provenance "+part.part_key)
    if cache["hit"]:
        require(data["copy_verified"] and data["cache_open_mask"]==0 and
                cache["source_save"]==data["save"],"unverified cached part")
    return context


def restore(part,context,target):
    key=cache_key(part,context)
    binary,index=_paths(key)
    if not binary.exists() and not index.exists():
        return None
    binary,item=_validated_entry(part,key)
    require(item["context"]==context and target==Path(part.part_path),
            "template target or factory changed "+key)
    _copy(binary,target,item["sha256"])
    return dict(key=key,hit=True,native_sha256=item["sha256"],source_save=item["source_save"],
                engineering_release=False)


def read_restored(driver,part,target,hit):
    """Independently reopen and force-rebuild the copy before any assembly can consume it."""
    from .com_driver import _open,_rebuild,_units,SW_DOC_PART
    from .features import get,inspect_part
    doc,mask=_open(driver.sw,target,SW_DOC_PART)
    try:
        _units(doc)
        props=driver._read_custom_properties(doc,("part_sha256","part_key","engineering_release"))
        require(props==dict(part_sha256=part.part_sha256,part_key=part.part_key,engineering_release="false"),
                "foreign cached part "+part.part_key)
        audit=_rebuild(doc)
        values=inspect_part(doc,part)
        require(mask==0 and digest(target)==hit["native_sha256"],"cache copy changed during inspection")
        # Keep the original SaveAs provenance. No fresh SaveAs is claimed for a cache hit.
        return dict(values,rebuild=audit,save=hit["source_save"],cache=hit,
                    cache_open_mask=mask,copy_verified=True)
    finally:
        driver.sw.CloseDoc(str(get(doc,"GetTitle")))
