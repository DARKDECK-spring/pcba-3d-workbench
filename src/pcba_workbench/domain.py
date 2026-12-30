"""Core domain objects for Phase 1 (plain dataclasses, JSON-serialisable).

Coordinates are millimetres in the workbench assembly frame:
- right-handed, Z up;
- XY origin = centre of the board outline axis-aligned bounding box;
- Z=0 at the PCB top surface: board occupies [-thickness, 0], top parts extend +Z,
  bottom parts extend below -thickness.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

SCHEMA_VERSION = "1.0"

Status = Literal["verified", "sourced_unverified", "approx_unverified", "missing"]
STATUS_ORDER: tuple[str, ...] = ("verified", "sourced_unverified", "approx_unverified", "missing")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Hole:
    x_mm: float
    y_mm: float
    diameter_mm: float
    tool: str = ""


@dataclass
class Board:
    width_mm: float
    height_mm: float
    thickness_mm: float
    holes: list[Hole] = field(default_factory=list)
    outline_kind: str = "rectangle"
    corner_radius_mm: float = 0.0
    source_bbox_min: list[float] = field(default_factory=list)
    source_bbox_max: list[float] = field(default_factory=list)
    source_outline_closed: bool = True


@dataclass
class Instance:
    instance_id: str
    refdes: str
    side: Literal["top", "bottom"]
    x_mm: float
    y_mm: float
    rotation_deg: float
    footprint: str = ""
    supplier_part: str = ""
    manufacturer_part: str = ""
    manufacturer: str = ""
    value: str = ""
    identity_complete: bool = True


@dataclass
class ManualOverride:
    instance_id: str
    refdes: str
    dx_mm: float = 0.0
    dy_mm: float = 0.0
    drot_deg: float = 0.0
    updated_at: str = field(default_factory=utc_now)
    note: str = ""


@dataclass
class DesignSnapshot:
    schema_version: str
    source_adapter: str
    source_name: str
    source_fingerprint: str
    created_at: str
    board: Board
    instances: list[Instance]
    excluded_instances: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    bom_without_placement: list[str] = field(default_factory=list)
    placement_without_bom: list[str] = field(default_factory=list)
    content_hash: str = ""
    revision_id: str = ""
    revision_kind: str = "generic_exchange_package"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DesignSnapshot":
        board_raw = dict(data["board"])
        holes = [Hole(**h) for h in board_raw.pop("holes", [])]
        board = Board(holes=holes, **board_raw)
        instances = [Instance(**i) for i in data.get("instances", [])]
        return cls(
            schema_version=data.get("schema_version", SCHEMA_VERSION),
            source_adapter=data["source_adapter"],
            source_name=data.get("source_name", ""),
            source_fingerprint=data.get("source_fingerprint", ""),
            created_at=data.get("created_at", ""),
            board=board,
            instances=instances,
            excluded_instances=list(data.get("excluded_instances", [])),
            warnings=list(data.get("warnings", [])),
            bom_without_placement=list(data.get("bom_without_placement", [])),
            placement_without_bom=list(data.get("placement_without_bom", [])),
            content_hash=data.get("content_hash", ""),
            revision_id=data.get("revision_id", ""),
            revision_kind=data.get("revision_kind", "generic_exchange_package"),
        )

    def compute_content_hash(self) -> str:
        payload = {
            "board": asdict(self.board),
            "instances": [asdict(i) for i in self.instances],
            "excluded_instances": self.excluded_instances,
        }
        return sha256_text(canonical_json(payload))

    def finalize_revision(self) -> "DesignSnapshot":
        """Assign deterministic content hash + unique revision id."""
        self.content_hash = self.compute_content_hash()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        self.revision_id = f"{stamp}-{self.content_hash[:8]}-{uuid.uuid4().hex[:4]}"
        self.created_at = utc_now()
        return self

    @property
    def modelable_count(self) -> int:
        return len(self.instances)


@dataclass
class ModelBinding:
    instance_id: str
    refdes: str
    status: Status
    model_key: str = ""
    model_version: str = ""
    family: str = ""
    label: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    source_kind: str = ""
    source: str = ""
    reason: str = ""
    cache_hit: bool = False
    part_step: str = ""
    part_sc: str = ""
    local_bbox_min: list[float] = field(default_factory=list)
    local_bbox_max: list[float] = field(default_factory=list)
    body_count: int = 0
    port_direction: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Coverage:
    generated_at: str
    denominator: int
    counts: dict[str, int]
    total_covered: int
    total_coverage_pct: float
    verified_coverage_pct: float
    total_target_pct: float = 95.0
    total_target_met: bool = False
    verified_note: str = ""
    excluded_from_denominator: list[dict[str, str]] = field(default_factory=list)
    bom_without_placement: list[str] = field(default_factory=list)
    placement_without_bom: list[str] = field(default_factory=list)
    instances: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ValidationCheck:
    id: str
    category: str
    name: str
    status: Literal["pass", "fail", "warn", "not_evaluated"]
    expected: Any = None
    actual: Any = None
    error: float | int | None = None
    tolerance: float | int | None = None
    unit: str = ""
    measured_from: str = ""
    note: str = ""
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ValidationReport:
    schema_version: str
    generated_at: str
    project_id: str
    revision_id: str
    overall: Literal["passed", "passed_with_warnings", "failed"]
    checks: list[ValidationCheck] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)
    tool_versions: dict[str, str] = field(default_factory=dict)
    layer_selection: dict[str, bool] = field(default_factory=dict)
    has_board: bool = True
    feature_tree_mode: str = "closed_solid"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
