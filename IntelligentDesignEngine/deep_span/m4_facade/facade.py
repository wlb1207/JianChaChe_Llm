"""Wave 2 extension of the byte-sealed Wave 1B event consumer."""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Mapping

from .unified_facade import UnifiedChiefFacade as OfflineChiefFacade


class UnifiedChiefFacade(OfflineChiefFacade):
    """Both the frozen offline workflow and the opt-in L4 design endpoints."""

    def __init__(self, *, llm_proposer=None, llm_parser=None, cad_runner=None, solver_runner=None, **options):
        super().__init__(**options)
        self.llm_proposer = llm_proposer
        self.llm_parser = llm_parser
        self.cad_runner = cad_runner
        self.solver_runner = solver_runner

    def assess_cad_support_domain(self, spec_or_descriptor, **kwargs):
        if isinstance(spec_or_descriptor, Mapping):
            from .contracts import require_research_only
            require_research_only(spec_or_descriptor)
            for key in ("custom_angle_mode", "interface_lock"):
                if key in spec_or_descriptor and type(spec_or_descriptor[key]) is not bool:
                    raise ValueError(f"{key} must be boolean")
        verdict = super().assess_cad_support_domain(spec_or_descriptor, **kwargs)
        if not isinstance(spec_or_descriptor, Mapping):
            return verdict
        from ..elevation_v1.materials_and_joints import REG, ZONES
        extra = []
        web = spec_or_descriptor.get("web_topology")
        if isinstance(web, Mapping) and set(web) - {"root", "mid", "outer"}:
            extra.append("web_topology:unknown_zone")
        for zone, grade in verdict.material_zones.items():
            if zone not in ZONES or (grade in REG and REG[grade].family not in ("steel", "aluminum")):
                extra.append(f"material_zone[{zone}]:{grade}")
        if not extra:
            return verdict
        reasons = tuple(dict.fromkeys((*verdict.unsupported_features, *extra)))
        return replace(verdict, supported_by_sw_compiler=False, unsupported_features=reasons,
                       reason="Outside m4_cad_sw compiler domain: " + ", ".join(reasons))

    @staticmethod
    def _request(request, inputs):
        if request is not None and inputs:
            raise ValueError("provide a request or keyword fields, not both")
        return inputs if request is None else request

    def parse_dxf(self, request=None, *, output_dir=None, **inputs):
        from .envelopes import parse_request
        from .universal import request_model
        return parse_request(request_model(self._request(request, inputs)), output_dir)

    def design_universal(self, request=None, **inputs):
        from .universal import design
        return design(self, self._request(request, inputs), llm_parser=self.llm_parser)

    def import_pdf(self, pdf_path, **options):
        from .imports import analyze_envelope
        return analyze_envelope(pdf_path=pdf_path, pdf_only=True, **options)

    def analyze_envelope(self, **options):
        from .imports import analyze_envelope
        return analyze_envelope(**options)

    def steering(self, steering_text, **kwargs):
        from .universal import steer
        kwargs.setdefault("llm_parser", self.llm_parser)
        return steer(steering_text, facade=self, **kwargs)

    steer_design = steering

    def evolution_panel(self, *, surrogate_events_path=None, evolution_events=None, persistent_store_path=None):
        from .decisions import evolution
        return evolution(self, surrogate_events_path=surrogate_events_path,
                         evolution_events=evolution_events,
                         persistent_store_path=persistent_store_path)

    def cad_manifest(self, design, *, output_dir=None):
        from .universal import cad_manifest
        return cad_manifest(self, design, output_dir=output_dir)

    def submodel_extract(self, design, *, output_dir=None):
        from .universal import submodel_extract
        return submodel_extract(self, design, output_dir=output_dir)

    def build_sw_dual(self, design, *, output_dir, confirm_live_cad=False, runner=None):
        from .live import run
        return run(self, design, output_dir, cad=True, confirmed=confirm_live_cad,
                   runner=self.cad_runner if runner is None else runner)

    def run_submodel(self, design, *, output_dir, confirm_live_solver=False, runner=None):
        from .live import run
        return run(self, design, output_dir, cad=False, confirmed=confirm_live_solver,
                   runner=self.solver_runner if runner is None else runner)

    def adjudicate_norms(self, request=None, **inputs):
        from ..l4_delivery.norm_bridge import adjudicate_normative_contract
        return adjudicate_normative_contract(self._request(request, inputs))

    def export_delivery(self, design, *, output_dir, run_uq=True, **review):
        from .delivery import export
        return export(self, design, output_dir, run_uq=run_uq, **review)

    def verify_replay(self, manifest_path, *, expected_provenance=None, expected_manifest_sha256=None):
        from .delivery import verify
        return verify(manifest_path, expected_provenance=expected_provenance,
                      expected_manifest_sha256=expected_manifest_sha256)

    def execute(self, command: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Single JSON boundary shared by the Python CLI and the desktop bridge."""
        from .contracts import require_research_only, _to_plain
        from .envelopes import output_folder
        require_research_only(payload)
        args = dict(payload)
        if set(args) & {"runner", "engine", "facade", "llm_parser", "llm_proposer", "transport"}:
            raise ValueError("runtime callbacks are not JSON fields")
        args.pop("engineering_release", None)
        args.pop("allow_live_solvers", None)
        if command in ("v5-design", "v5-negotiate"):
            # V5 loads the local mechanics stack only on an explicit V5 request.
            from .v52_bridge import run_v5_design, run_v5_negotiate
            operation = run_v5_design if command == "v5-design" else run_v5_negotiate
            return operation(**args)
        if "output_dir" in args:
            args["output_dir"] = output_folder(args["output_dir"])
        if command == "cad-support":
            return self.assess_cad_support_domain(args).to_dict()
        if command == "parse-dxf":
            return self.parse_dxf(args, output_dir=args.pop("output_dir", None))
        if command in ("import-pdf", "parse-pdf", "analyze-envelope"):
            from .imports import analyze_envelope
            return analyze_envelope(pdf_only=command in ("import-pdf", "parse-pdf"), **args)
        if command == "design-universal":
            return self.design_universal(args)
        if command in ("steer-design", "steer_design"):
            command = "steering"
        operations = {"steering": self.steering, "evolution-panel": self.evolution_panel,
                      "adjudicate-norms": self.adjudicate_norms,
                      "build-sw-dual": self.build_sw_dual, "run-submodel": self.run_submodel,
                      "export-delivery": self.export_delivery, "verify-replay": self.verify_replay,
                      "cad-manifest": self.cad_manifest, "submodel-extract": self.submodel_extract}
        if command not in operations:
            raise ValueError(f"unknown command: {command}")
        if command == "steering" and "instruction" in args:
            if "steering_text" in args:
                raise ValueError("duplicate instruction and steering_text")
            args["steering_text"] = args.pop("instruction")
        if command == "evolution-panel" and "events" in args:
            if "evolution_events" in args:
                raise ValueError("duplicate events and evolution_events")
            args["evolution_events"] = args.pop("events")
        return _to_plain(operations[command](**args))
