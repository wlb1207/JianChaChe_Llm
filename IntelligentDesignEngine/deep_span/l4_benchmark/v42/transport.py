"""One optional network transaction. Never imported by an offline experiment."""
from __future__ import annotations

import json
import urllib.request

from ..llm_budget_guard import canonical


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_once(system, user, model):
    # Imported lazily so the offline path doesn't even resolve local credentials.
    from ThesisExperiments.Ch5_CrossSectionDesign.run_ablation1_parser import (
        _extract_json_obj, resolve_llm_config,
    )
    url, _, credential = resolve_llm_config()
    body = dict(model=model, temperature=0.0, max_tokens=1200, response_format={"type": "json_object"},
                messages=[dict(role="system", content=system), dict(role="user", content=user)])
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=canonical(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + credential})
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=120) as resp:
        payload = json.loads(resp.read(2_000_000))
    usage = payload.get("usage") or {}
    try:
        raw = payload["choices"][0]["message"]["content"]
        if credential in raw:
            return None, usage
        return _extract_json_obj(raw), usage
    except (ValueError, TypeError, IndexError, KeyError, AttributeError):
        return None, usage
