"""Decoupled pure-Python L4 DXF cross-section parser, envelope adapter, and SVG overlay.

Vendor-neutral, zero external dependencies, and permanently non-release
(``engineering_release=False``).
"""
from __future__ import annotations

from .dxf_parser import (
    DEFAULT_LAYER_ALIASES,
    PARSED_DXF_SCHEMA,
    DxfOpenChain,
    DxfParseError,
    DxfPolygon,
    ParsedDxf,
    is_polygon_self_intersecting,
    parse_dxf,
    parse_dxf_file,
    polygon_signed_area,
    write_ascii_dxf,
)
from .envelope_adapter import (
    COMPATIBLE_ENVELOPE_SCHEMA,
    DXF_ENVELOPE_SCHEMA,
    ODD_RAILS_SUPPORTED,
    ODD_SPAN_RANGE_M,
    DxfEnvelope,
    EnvelopeValidationError,
    build_access_spec,
    build_dxf_envelope,
    dxf_to_envelope,
    offset_polygon_outward,
    verify_l4_envelope_sha256,
    write_envelope_json,
)
from .svg_overlay import (
    render_envelope_svg,
    write_envelope_svg,
)
from .pdf_importer import (
    PARTIAL_VECTOR_NEEDS_REVIEW, RASTER_ONLY_MANUAL_REQUIRED, VECTOR_EXTRACTED,
    PdfSectionDraft, confirm_pdf_envelope, parse_bridge_pdf,
)

__all__ = [
    "PdfSectionDraft", "parse_bridge_pdf", "confirm_pdf_envelope",
    "VECTOR_EXTRACTED", "PARTIAL_VECTOR_NEEDS_REVIEW", "RASTER_ONLY_MANUAL_REQUIRED",
    "COMPATIBLE_ENVELOPE_SCHEMA",
    "DEFAULT_LAYER_ALIASES",
    "DXF_ENVELOPE_SCHEMA",
    "ODD_RAILS_SUPPORTED",
    "ODD_SPAN_RANGE_M",
    "PARSED_DXF_SCHEMA",
    "DxfEnvelope",
    "DxfOpenChain",
    "DxfParseError",
    "DxfPolygon",
    "EnvelopeValidationError",
    "ParsedDxf",
    "build_access_spec",
    "build_dxf_envelope",
    "dxf_to_envelope",
    "is_polygon_self_intersecting",
    "offset_polygon_outward",
    "parse_dxf",
    "parse_dxf_file",
    "polygon_signed_area",
    "render_envelope_svg",
    "verify_l4_envelope_sha256",
    "write_ascii_dxf",
    "write_envelope_json",
    "write_envelope_svg",
]
