"""Authenticated Trade-X registry adapter; deliberately not an HTTP route.

Use require_principal / require_strategy_write at the eventual route boundary.
No caller-supplied owner or receipt time (neither in a body nor in query).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, field_validator, model_validator

from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreUnavailable, _run_one
from app.strategy_lab.timestamp_input import parse_timestamp

REGISTRY_SOURCE = "manual"
REGISTRY_FIELD_SCHEMA = "manual-fields-v1"
Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$", max_length=32)]
Quality = Literal["accepted", "unverified", "rejected"]
Cadence = Literal["day", "week", "month", "year"]
DECIMAL = re.compile(r"-?(0|[1-9][0-9]{0,18})(\.[0-9]{1,12})?", re.ASCII)
def _text(value: str) -> str:
    if value != value.strip() or not value or any(not c.isprintable() for c in value):
        raise ValueError("printable trimmed text required")
    return value

def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

class RegistryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

class ManualFieldDefinition(RegistryInput):
    key: Key
    label: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    unit: Annotated[str, StringConstraints(min_length=1, max_length=24)]

    _validated_text = field_validator("label", "unit")(_text)

class ManualInstrumentInput(RegistryInput):
    id: UUID
    label: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    group_label: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    cadence_unit: Cadence
    cadence_every: Annotated[StrictInt, Field(ge=1, le=366)]
    fields: Annotated[tuple[ManualFieldDefinition, ...], Field(min_length=1, max_length=12)]

    _validated_text = field_validator("label", "group_label")(_text)

    @model_validator(mode="after")
    def check_fields(self) -> ManualInstrumentInput:
        if len({f.key for f in self.fields}) != len(self.fields):
            raise ValueError("duplicate field key")
        # Conservatively bound text bytes before PostgreSQL also bounds JSONB text.
        if len(json.dumps([f.model_dump() for f in self.fields], ensure_ascii=False).encode()) > 4096:
            raise ValueError("field definitions exceed storage bound")
        return self

class ManualObservationInput(RegistryInput):
    id: UUID
    reference_at: datetime
    external_available_at: datetime
    expected_revision: Annotated[StrictInt, Field(ge=0, le=999999999)]
    quality: Quality
    provenance: Annotated[str, StringConstraints(min_length=1, max_length=240)]
    values: Annotated[dict[Key, str | None], Field(min_length=1, max_length=12)]
    _validated_text = field_validator("provenance")(_text)
    _validated_instant = field_validator("reference_at", "external_available_at", mode="before")(parse_timestamp)

    @model_validator(mode="after")
    def check_observation(self) -> ManualObservationInput:
        if self.reference_at > self.external_available_at:
            raise ValueError("external availability must not precede reference")
        if any((v is None and self.quality == "accepted") or (v is not None and not DECIMAL.fullmatch(v)) for v in self.values.values()):
            raise ValueError("bounded exact decimal string required for accepted value")
        return self

class ManualInstrumentAlertDraft(RegistryInput):
    """Typed draft only. Persist/resolve against authenticated registry in later gate."""
    target_kind: Literal["manual_instrument"]
    target_id: UUID
    cadence_unit: Cadence
    cadence_every: Annotated[StrictInt, Field(ge=1, le=366)]
    timezone: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    wall_time: Annotated[str, StringConstraints(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", max_length=5)]
    # Weekly schedules use weekday (ISO 1–7); calendar schedules use day 1–28.
    local_weekday: Annotated[StrictInt, Field(ge=1, le=7)] | None = None
    local_day: Annotated[StrictInt, Field(ge=1, le=28)] | None = None
    local_month: Annotated[StrictInt, Field(ge=1, le=12)] | None = None

    @model_validator(mode="after")
    def recurrence_shape(self) -> ManualInstrumentAlertDraft:
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("IANA timezone required") from None
        actual = (self.local_weekday is not None, self.local_day is not None, self.local_month is not None)
        expected = {"day": (False,False,False), "week":(True,False,False), "month":(False,True,False), "year":(False,True,True)}
        if actual != expected[self.cadence_unit]:
            raise ValueError("recurrence anchor does not match cadence")
        return self

def _call(principal: AuthenticatedPrincipal, sql: str, *args: object) -> Any:
    if type(principal) is not AuthenticatedPrincipal:
        raise TypeError("authenticated principal required")
    row = _run_one(sql, (principal.session_hash, principal.owner_id, *args))
    if row is None or row.get("doc") is None:
        raise StoreUnavailable
    return row["doc"]

def create_instrument(principal: AuthenticatedPrincipal, payload: dict[str, Any]) -> dict[str, Any]:
    x = ManualInstrumentInput.model_validate(payload)
    return _call(principal, "SELECT trade_x.create_my_manual_instrument(%s,%s,%s,%s,%s,%s,%s,%s::jsonb) AS doc", x.id, x.label, x.group_label, x.cadence_unit, x.cadence_every, _json([f.model_dump() for f in x.fields]))

def append_observation(principal: AuthenticatedPrincipal, instrument_id: UUID, payload: dict[str, Any]) -> dict[str, Any]:
    if type(instrument_id) is not UUID:
        raise TypeError("instrument UUID required")
    x = ManualObservationInput.model_validate(payload)
    return _call(principal, "SELECT trade_x.append_my_manual_observation(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb) AS doc", x.id, instrument_id, x.reference_at, x.external_available_at, x.expected_revision, x.quality, x.provenance, _json(x.values))

def list_instruments(principal: AuthenticatedPrincipal) -> list[dict[str, Any]]:
    return _call(principal, "SELECT trade_x.list_my_manual_instruments(%s,%s) AS doc")

def get_snapshot(principal: AuthenticatedPrincipal, instrument_id: UUID, cutoff: str | None = None) -> dict[str, Any]:
    if type(instrument_id) is not UUID:
        raise TypeError("instrument UUID required")
    return _call(principal, "SELECT trade_x.get_my_manual_snapshot(%s,%s,%s,%s) AS doc", instrument_id, None if cutoff is None else parse_timestamp(cutoff))
