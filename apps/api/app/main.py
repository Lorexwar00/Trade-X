from datetime import datetime, timezone, timedelta
import os
import json
import re
from threading import BoundedSemaphore
from typing import Any, Literal, Optional
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth_boundary import (
    AuthenticatedPrincipal,
    FailClosedMeMiddleware,
    get_authenticated_principal,
    sanitized_validation_errors,
)
from app.google_auth import GOOGLE_ISSUER, router as google_auth_router
from app.strategy_lab import manual_registry, manual_alert_policy
from app.strategy_lab.manual_alert_preview import ManualAlertPreviewInput, preview_manual_alert
from app.session_adapter import TrustedSessionMiddleware
from app.request_limits import StrategyLabBodyLimitMiddleware
from app.database import (
    StoreInvalidInput,
    StoreArchived,
    set_strategy_archive as save_strategy_archive,
    rename_strategy as save_strategy_name,
    StoreNotFound,
    StorePayloadTooLarge,
    StoreRevisionConflict,
    StoreResearchRegistrationConflict,
    StoreUnauthenticated,
    StoreUnavailable,
    get_profile as load_profile,
    get_strategy as load_strategy,
    list_accounts as load_accounts,
    append_strategy_version as save_strategy_version,
    create_strategy as save_strategy,
    list_strategy_summaries as load_strategy_summaries,
    list_strategy_runs as load_strategy_runs, list_visible_strategy_runs as load_visible_strategy_runs,
    get_strategy_detail as load_strategy_detail,
    list_strategy_versions as load_strategy_versions,
    get_strategy_version_detail as load_strategy_version_detail,
    get_strategy_run_detail as load_strategy_run_detail, get_strategy_run_retention, dispose_strategy_run,
    list_watchlist_revisions as load_watchlist_revisions,
    set_watchlist_member as save_watchlist_member,
    get_forward_dashboard as load_forward_dashboard,
    set_forward_alert_policy as save_forward_alert_policy,
    acknowledge_forward_alert as ack_forward_alert,
    promote_strategy_version as promote_saved_version,
    record_strategy_run as save_strategy_run,
    runtime_database_ready as probe_runtime_database_ready,
    resolve_session_owner,
    get_derived_research_record, reserve_research_holdout, record_derived_research, list_derived_research, dispose_derived_research, load_context_records, get_portfolio_research, record_portfolio_research, list_portfolio_research, dispose_portfolio_research,
)
from app.cursor import MAX_CURSOR_LENGTH, CursorKeyUnavailable, InvalidCursor, decode_account_cursor, decode_strategy_cursor, decode_strategy_run_cursor, encode_account_cursor, encode_strategy_cursor, encode_strategy_run_cursor


class ErrorField(BaseModel):
    path: str
    code: str
    message: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str
    field_errors: list[ErrorField] = Field(default_factory=list)


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


class ResourceMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    created_at: datetime
    revision: Optional[int] = None
    updated_at: Optional[datetime] = None


class Profile(ResourceMeta):
    ui_language: Literal["it-IT"]
    format_locale: Optional[str] = None
    timezone_iana: Optional[str] = None
    profile_display_currency: Optional[str] = None

    @field_validator("profile_display_currency")
    @classmethod
    def validate_display_currency(cls, value: Optional[str]) -> Optional[str]:
        return _currency_code(value)


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ui_language: Optional[Literal["it-IT"]] = None
    format_locale: Optional[str] = None
    timezone_iana: Optional[str] = None
    profile_display_currency: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def require_nonempty_changes(cls, values: object) -> object:
        if not isinstance(values, dict) or not values:
            raise ValueError("Almeno una preferenza deve essere specificata.")
        if "ui_language" in values and values["ui_language"] is None:
            raise ValueError("La lingua dell’interfaccia non può essere vuota.")
        return values

    @field_validator("format_locale")
    @classmethod
    def validate_format_locale(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 32:
            raise ValueError("La lingua di formattazione supera la lunghezza consentita.")
        return value

    @field_validator("timezone_iana")
    @classmethod
    def validate_timezone(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and len(value) > 80:
            raise ValueError("Il fuso orario supera la lunghezza consentita.")
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("Usare un fuso orario IANA valido.") from None
        return value

    @field_validator("profile_display_currency")
    @classmethod
    def validate_currency(cls, value: Optional[str]) -> Optional[str]:
        return _currency_code(value)

class AccountCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: str
    capability: str
    status: Literal["verified", "user_declared_unverified", "unknown", "expired"]
    evidence_ref: Optional[str] = None
    verified_at: Optional[datetime] = None

class Account(ResourceMeta):
    model_config = ConfigDict(extra="forbid")

    label: str
    account_type_declared: Literal["cash", "margin", "derivatives", "unknown"]
    institution_kind_declared: Optional[Literal["brokerage", "exchange", "wallet", "other", "unknown"]] = None
    base_currency: Optional[str] = None
    source_kind: Literal["manual", "csv", "api_read"]
    source_label: Optional[str] = None
    status: Literal["active", "archived", "revoked", "error"]
    capabilities: list[AccountCapability] = Field(default_factory=list)

    @field_validator("base_currency")
    @classmethod
    def validate_base_currency(cls, value: Optional[str]) -> Optional[str]:
        return _currency_code(value)

class AccountPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Account]
    next_cursor: Optional[str] = Field(...)
    has_more: bool

def _currency_code(value: Optional[str]) -> Optional[str]:
    if value is not None and (len(value) != 3 or not value.isascii() or not value.isalpha() or value.upper() != value):
        raise ValueError("Usare un codice valuta ISO di tre lettere maiuscole.")
    return value


def _error(
    status: int,
    code: str,
    message: str,
    request_id: str,
    field_errors: Optional[list[dict[str, str]]] = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={
            "error": {
                "code": code,
                "message": message,
                "field_errors": field_errors or [],
                "request_id": request_id,
            }
        },
        headers={"Cache-Control": "no-store"},
    )


api = FastAPI(
    title="Trade-X API",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

api.include_router(google_auth_router)


def require_principal(request: Request) -> AuthenticatedPrincipal:
    principal = get_authenticated_principal(request.scope)
    if principal is None:
        raise HTTPException(status_code=401, detail="unauthenticated")
    return principal


@api.get("/health", tags=["foundation"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@api.get("/health/ready", tags=["foundation"], include_in_schema=False)
def readiness() -> JSONResponse:
    try:
        ready = probe_runtime_database_ready()
    except Exception:
        ready = False
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "not_ready"},
        headers={"Cache-Control": "no-store"},
    )


def _store_error(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "unavailable")
    if isinstance(exc, StoreUnauthenticated):
        return _error(401, "unauthenticated", "È richiesta una sessione valida.", request_id)
    if isinstance(exc, StoreNotFound):
        return _error(404, "not_found", "Risorsa non disponibile.", request_id)
    if isinstance(exc, StoreResearchRegistrationConflict):
        return _error(409, "research_attempt_registered", "OOS già registrato senza report: controlla lo storico e avvia un nuovo tentativo esplicito, non un reinvio. Il riuso registrato sarà conteggiato.",request_id)
    if isinstance(exc, StoreRevisionConflict):
        return _error(412, "revision_conflict", "La risorsa è stata aggiornata.", request_id)
    if isinstance(exc, StorePayloadTooLarge):
        return _error(413, "response_too_large", "Il dettaglio supera il limite di lettura.", request_id)
    if isinstance(exc, StoreArchived):
        return _error(409, "strategy_archived", "Strategia archiviata: ripristinala prima di nuove attività.", request_id)
    if isinstance(exc, StoreInvalidInput):
        return _error(400, "validation_error", "Richiesta non valida.", request_id)
    return _error(503, "dependency_unavailable", "Il servizio non è configurato.", request_id)


@api.get(
    "/api/v1/me/profile",
    response_model=Profile,
    responses={400: {"model": ErrorEnvelope}, 401: {"model": ErrorEnvelope}, 500: {"model": ErrorEnvelope}, 503: {"model": ErrorEnvelope}},
    tags=["foundation"],
)
def get_profile(request: Request, principal: AuthenticatedPrincipal = Depends(require_principal)) -> JSONResponse:
    try:
        row = load_profile(principal)
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    if row is None:
        return _error(404, "not_found", "Risorsa non disponibile.", getattr(request.state, "request_id", "unavailable"))
    profile = Profile.model_validate(row)
    return JSONResponse(
        status_code=200,
        content=profile.model_dump(mode="json"),
        headers={"Cache-Control": "no-store", "ETag": f'"{profile.revision}"'},
    )


@api.patch(
    "/api/v1/me/profile",
    response_model=Profile,
    responses={400: {"model": ErrorEnvelope}, 401: {"model": ErrorEnvelope}, 428: {"model": ErrorEnvelope}, 500: {"model": ErrorEnvelope}, 503: {"model": ErrorEnvelope}},
    tags=["foundation"],
)
def update_profile(
    patch: ProfilePatch,
    request: Request,
    if_match: str = Header(..., alias="If-Match"),
    csrf_token: str = Header(..., alias="X-CSRF-Token"),
    _principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    del patch
    del if_match
    del csrf_token
    # Session/CSRF adapter has not been selected or implemented. Keep all
    # profile mutations disabled until same-origin and session-bound CSRF
    # verification are part of the trusted request context.
    return _error(503, "dependency_unavailable", "Il servizio profilo non è configurato.", getattr(request.state, "request_id", "unavailable"))


@api.get(
    "/api/v1/me/accounts",
    response_model=AccountPage,
    responses={400: {"model": ErrorEnvelope}, 401: {"model": ErrorEnvelope}, 500: {"model": ErrorEnvelope}, 503: {"model": ErrorEnvelope}},
    tags=["foundation"],
)
def list_accounts(
    request: Request,
    cursor_token: Optional[str] = Query(default=None, alias="cursor", max_length=MAX_CURSOR_LENGTH),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        position = decode_account_cursor(cursor_token, principal.owner_id, limit) if cursor_token else None
        rows, has_more = load_accounts(principal, limit, position)
        next_cursor = (
            encode_account_cursor(principal.owner_id, rows[-1]["created_at"], rows[-1]["id"], limit)
            if has_more and rows
            else None
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except InvalidCursor:
        return _error(400, "invalid_cursor", "Il cursore non è valido.", getattr(request.state, "request_id", "unavailable"))
    except CursorKeyUnavailable:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    items = [
        Account.model_validate({**{key: value for key, value in row.items() if key != "has_more"}, "capabilities": []})
        for row in rows
    ]
    page = AccountPage(
        items=items,
        next_cursor=next_cursor,
        has_more=has_more,
    )
    return JSONResponse(
        status_code=200,
        content=page.model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


@api.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    missing_if_match = any(
        tuple(error.get("loc", ())) == ("header", "If-Match")
        and error.get("type") in {"missing", "value_error.missing"}
        for error in errors
    )
    if missing_if_match:
        return _error(
            428,
            "precondition_required",
            "È richiesta la versione corrente della risorsa.",
            getattr(request.state, "request_id", "unavailable"),
        )
    return _error(
        400,
        "validation_error",
        "Richiesta non valida.",
        getattr(request.state, "request_id", "unavailable"),
        sanitized_validation_errors(exc.errors()),
    )


@api.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    codes = {
        400: ("validation_error", "Richiesta non valida."),
        401: ("unauthenticated", "È richiesta una sessione valida."),
        404: ("not_found", "Risorsa non disponibile."),
        409: ("invalid_state", "Operazione non disponibile nello stato corrente."),
        412: ("revision_conflict", "La risorsa è stata aggiornata."),
        422: ("unmet_precondition", "Prerequisiti non soddisfatti."),
        428: ("precondition_required", "È richiesta una precondizione."),
        429: ("rate_limited", "Troppe richieste."),
        405: ("method_not_allowed", "Metodo non disponibile."),
        503: ("dependency_unavailable", "Servizio temporaneamente non disponibile."),
    }
    code, message = codes.get(exc.status_code, ("http_error", "Richiesta non completata."))
    return _error(exc.status_code, code, message, getattr(request.state, "request_id", "unavailable"))


@api.exception_handler(Exception)
async def unexpected_error(request: Request, _exc: Exception) -> JSONResponse:
    return _error(500, "internal_error", "Si è verificato un errore interno.", getattr(request.state, "request_id", "unavailable"))


class StrategyVersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: str = Field(min_length=1, max_length=64)
    parameters: dict[str, str] = Field(default_factory=dict, max_length=64)
    engine_version: str = Field(min_length=1, max_length=80)
    dataset_hash: Optional[str] = Field(default=None, max_length=128)
    test_reference: Optional[str] = Field(default=None, max_length=256)
    decision: str = Field(default="experimental", min_length=1, max_length=64)
    reason: str = Field(default="", max_length=1000)
    model_metadata: dict[str, str] = Field(default_factory=dict, max_length=64)


class StrategyCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    version: StrategyVersionInput
    response_mode: Optional[Literal["summary"]] = None

    @field_validator("name")
    @classmethod
    def trim_strategy_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("strategy name is required")
        return normalized


class StrategyEditInput(StrategyCreateInput):
    expected_revision: int = Field(ge=1)


class StrategyPromotionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=1)
    version_id: UUID
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("reason")
    @classmethod
    def trim_promotion_reason(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("promotion reason is required")
        return normalized


_QUANT_FIXTURE_GATE=BoundedSemaphore(1)

class QuantFixtureInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version_id: UUID


class MarketPreviewInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version_id: UUID
    kind: Literal['stock_bars','crypto_quotes','crypto_trades']
    scope: Literal['asset','asset_and_benchmark']='asset'
    start: str=Field(min_length=10,max_length=64)
    end: str=Field(min_length=10,max_length=64)


class QuantImportInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version_id: UUID
    dataset: dict[str,Any]


class QuantImportValidationInput(QuantImportInput):
    # This guided preflight declaration is outside the historical dataset.
    # No change to legacy import shape, immutable source hashes or run replay.
    quantity_units_asserted: bool=Field(strict=True)
    bar_volume_unit: Literal['quantity','unknown_or_ticks']


class ProviderCryptoImportInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version_id: UUID
    start: str=Field(min_length=10,max_length=64)
    end: str=Field(min_length=10,max_length=64)
    availability_delay_ms: int=Field(ge=0,le=3_600_000,strict=True)
    calendar_source: str=Field(min_length=1,max_length=160)
    sessions: list[dict[str,Any]]=Field(min_length=1,max_length=128)
    evaluation_start: str=Field(min_length=10,max_length=64)
    evaluation_end: str=Field(min_length=10,max_length=64)


class BacktestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: UUID
    manifest: dict[str, Any]
    bars: list[dict[str, Any]] = Field(max_length=10000)
    cost_model: dict[str, Any]


def require_strategy_write(request: Request, principal: AuthenticatedPrincipal = Depends(require_principal)) -> AuthenticatedPrincipal:
    # Only the future trusted session/CSRF adapter may set this scope marker.
    # The local test harness can inject it; request headers cannot.
    if request.scope.get("state", {}).get("tx_csrf_verified") is not True:
        raise HTTPException(status_code=503, detail="strategy_write_boundary_unavailable")
    return principal


def _load_strategy(principal: AuthenticatedPrincipal, strategy_id: UUID) -> dict[str, Any] | None:
    return load_strategy(principal, strategy_id)


def _stored_version(strategy: dict[str, Any], version_entry: dict[str, Any]):
    from app.strategy_lab.persistence import version_from_record

    record = {
        "version_id": version_entry.get("id"),
        "strategy_id": strategy.get("id"),
        "version_number": version_entry.get("version_number"),
        "version_spec": version_entry.get("spec"),
        "created_at": version_entry.get("created_at"),
    }
    version = version_from_record(record)
    if version.content_hash != version_entry.get("content_hash"):
        raise StoreUnavailable
    return version


def _strategy_not_found(request: Request) -> JSONResponse:
    return _error(404, "not_found", "Risorsa non disponibile.", getattr(request.state, "request_id", "unavailable"))


@api.get("/api/v1/me/strategies", include_in_schema=False)
def list_strategies_route(
    request: Request,
    cursor_token: Optional[str] = Query(default=None, alias="cursor", max_length=MAX_CURSOR_LENGTH),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        position = decode_strategy_cursor(cursor_token, principal.owner_id, limit) if cursor_token else None
        items, has_more = load_strategy_summaries(principal, limit, position)
        next_cursor = (
            encode_strategy_cursor(principal.owner_id, items[-1]["created_at"], items[-1]["id"], limit)
            if has_more and items
            else None
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except InvalidCursor:
        return _error(400, "invalid_cursor", "Il cursore non è valido.", getattr(request.state, "request_id", "unavailable"))
    except CursorKeyUnavailable:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({"items": items, "next_cursor": next_cursor, "has_more": has_more}),
        headers={"Cache-Control": "no-store"},
    )


@api.get("/api/v1/me/strategies/{strategy_id}/runs", include_in_schema=False)
def list_strategy_runs_route(
    strategy_id: UUID,
    request: Request,
    cursor_token: Optional[str] = Query(default=None, alias="cursor", max_length=MAX_CURSOR_LENGTH),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        position = (
            decode_strategy_run_cursor(cursor_token, principal.owner_id, strategy_id, limit)
            if cursor_token else None
        )
        items, has_more = load_strategy_runs(principal, strategy_id, limit, position)
        next_cursor = (
            encode_strategy_run_cursor(
                principal.owner_id, strategy_id, items[-1]["created_at"], items[-1]["run_id"], limit
            )
            if has_more and items
            else None
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except InvalidCursor:
        return _error(400, "invalid_cursor", "Il cursore non è valido.", getattr(request.state, "request_id", "unavailable"))
    except CursorKeyUnavailable:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({"items": items, "next_cursor": next_cursor, "has_more": has_more}),
        headers={"Cache-Control": "no-store"},
    )


@api.get("/api/v1/me/strategies/{strategy_id}/runs-visible", include_in_schema=False)
def list_visible_strategy_runs_route(
    strategy_id: UUID,
    request: Request,
    cursor_token: Optional[str] = Query(default=None, alias="cursor", max_length=MAX_CURSOR_LENGTH),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        position = (
            decode_strategy_run_cursor(cursor_token, principal.owner_id, strategy_id, limit)
            if cursor_token else None
        )
        items, has_more = load_visible_strategy_runs(principal, strategy_id, limit, position)
        next_cursor = (
            encode_strategy_run_cursor(
                principal.owner_id, strategy_id, items[-1]["created_at"], items[-1]["run_id"], limit
            )
            if has_more and items
            else None
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except InvalidCursor:
        return _error(400, "invalid_cursor", "Il cursore non è valido.", getattr(request.state, "request_id", "unavailable"))
    except CursorKeyUnavailable:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({"items": items, "next_cursor": next_cursor, "has_more": has_more}),
        headers={"Cache-Control": "no-store"},
    )


@api.get("/api/v1/me/strategies/catalog", include_in_schema=False)
def strategy_catalog_route(principal: AuthenticatedPrincipal = Depends(require_principal)) -> JSONResponse:
    from app.strategy_lab.strategy_catalog import catalog_document
    return JSONResponse(content=catalog_document(), headers={"Cache-Control":"no-store"})


@api.post("/api/v1/me/strategies/validate", include_in_schema=False)
def strategy_validate_route(body: StrategyVersionInput,
    principal: AuthenticatedPrincipal = Depends(require_strategy_write)) -> JSONResponse:
    from app.strategy_lab.strategy_catalog import lint_version_document
    return JSONResponse(content=lint_version_document(body.model_dump()),headers={"Cache-Control":"no-store"})


@api.post("/api/v1/me/strategies/builder-preview",include_in_schema=False)
def strategy_builder_preview_route(body:StrategyVersionInput,request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.builder_preview import preview_document
    try:result=preview_document(body.model_dump())
    except (ValueError,TypeError,KeyError,OverflowError):return _error(400,'validation_error','Configurazione della prova non valida.',getattr(request.state,'request_id','unavailable'))
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})


@api.post("/api/v1/me/strategies/advanced-preview",include_in_schema=False)
def strategy_advanced_preview_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.advanced_contract import preview_manual
    from app.strategy_lab.strategy_catalog import lint_version_document
    from app.strategy_lab.persistence import _check_json_input_size
    from app.strategy_lab.advanced_pipeline import RULE
    try:
        _check_json_input_size(body)
        if set(body)!={'version','dataset'}:raise ValueError('exact preview envelope required')
        version=StrategyVersionInput.model_validate(body['version']);lint=lint_version_document(version.model_dump())
        if lint.get('valid') is not True or lint.get('rule')!=RULE:raise ValueError('advanced immutable spec required')
        result=preview_manual(lint['normalized_parameters'],body['dataset'])
    except (ValueError,TypeError,KeyError,OverflowError):return _error(400,'validation_error','Dati o configurazione avanzata non validi, incompleti oppure oltre i limiti.',getattr(request.state,'request_id','unavailable'))
    return JSONResponse(content={**result,'semantic_hash':lint['semantic_hash']},headers={'Cache-Control':'no-store'})


@api.get("/api/v1/me/strategies/data-sources",include_in_schema=False)
def source_registry_route(principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    from app.strategy_lab.markets import MARKETS,INSTRUMENTS
    from app.strategy_lab.source_rights import source_policy_status
    from app.strategy_lab.provider_preview import provider_status
    data={'run_disposition':{'available':True,'backtest_only':True,'physical_erasure_verified':False},'research_preview':{'screening':True,'news_context':True,'chronological_study':True,'watchlist_manager':True,'monitoring_dashboard':True,'adaptive_model':True,'adjustment_preview':True,'source_modes':['synthetic','caller_declared'],'scanner_max_versions':8,'scanner_max_members':32,'scanner_max_datasets':64,'news_max_items':200,'persisted':False,'provider_verified':False},'portfolio_research_history':{'available':True,'explicit_retention_required':True,'max_owner_records':64,'raw_retained':False,'provider_verified':False},'derived_research_history':{'available':True,'explicit_retention_required':True,'max_owner_records':64,'max_owner_registrations':128,'raw_retained':False,'provider_verified':False,'real_inference_enabled':False},'sources':source_policy_status(provider_status()),'markets':[{'mic':x.mic,'timezone':x.timezone,'currency':x.currency,'synthetic':True,'calendar_verified':False} for x in MARKETS.values()],
          'instruments':[{'instrument_id':x.instrument_id,'mic':x.mic,'symbol':x.symbol,'currency':x.currency,'tick_size':str(x.tick_size),'lot_size':str(x.lot_size),'synthetic':True} for x in INSTRUMENTS.values()]}
    return JSONResponse(content=data,headers={'Cache-Control':'no-store'})


_MANUAL_ROOT='/api/v1/me/strategies/manual-instruments'
_MANUAL_KEYS={
    'instrument':{'id','label','group_label','cadence_unit','cadence_every','fields','created_at'},
    'observation':{'id','instrument_id','reference_at','external_available_at','recorded_at','revision','quality','provenance','field_values'},
}

def _manual_checked(row,kind,*,expected=None,instrument_id=None):
    """Validate the entire JSONB result before it crosses the owner boundary."""
    try:
        if type(row) is not dict or set(row)!=_MANUAL_KEYS[kind] or type(row['id']) is not str:
            raise ValueError()
        rid=UUID(row['id'])
        if expected is not None and rid!=expected:
            raise ValueError()
        if kind=='instrument':
            if type(row['fields']) is not list:
                raise ValueError()
            manual_registry.ManualInstrumentInput.model_validate({k:v for k,v in row.items() if k!='created_at'})
            manual_registry.parse_timestamp(row['created_at'])
        else:
            if type(row['instrument_id']) is not str or UUID(row['instrument_id'])!=instrument_id or type(row['revision']) is not int or not 1<=row['revision']<=1000000000 or type(row['field_values']) is not dict:
                raise ValueError()
            manual_registry.ManualObservationInput.model_validate({
                'id':row['id'],'reference_at':row['reference_at'],'external_available_at':row['external_available_at'],
                'expected_revision':row['revision']-1,'quality':row['quality'],'provenance':row['provenance'],'values':row['field_values'],
            })
            times=[manual_registry.parse_timestamp(row[k]) for k in ('reference_at','external_available_at','recorded_at')]
            if not times[0]<=times[1]<=times[2]:
                raise ValueError()
        return row
    except (ValueError,TypeError,KeyError,AttributeError):
        raise StoreUnavailable from None

def _manual_call(request,run):
    if request.query_params:
        return _store_error(request,StoreInvalidInput())
    try:
        return JSONResponse(content=jsonable_encoder(run()),headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:
        return _store_error(request,exc)
    except (ValueError,TypeError,KeyError):
        return _store_error(request,StoreInvalidInput())

@api.get(_MANUAL_ROOT,include_in_schema=False)
def manual_instruments_route(request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    def run():
        rows=manual_registry.list_instruments(principal)
        if type(rows) is not list or len(rows)>32:
            raise StoreUnavailable()
        rows=[_manual_checked(r,'instrument') for r in rows]
        if len({r['id'] for r in rows})!=len(rows):
            raise StoreUnavailable()
        return {'instruments':rows,'groups':sorted({r['group_label'] for r in rows}),'manual_execution_enabled':False}
    return _manual_call(request,run)

@api.post(_MANUAL_ROOT,include_in_schema=False)
def manual_create_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    def run():
        expected=manual_registry.ManualInstrumentInput.model_validate(body).id
        doc=manual_registry.create_instrument(principal,body)
        return {'instrument':_manual_checked(doc,'instrument',expected=expected)}
    return _manual_call(request,run)

@api.post(_MANUAL_ROOT+'/{instrument_id}/observations',include_in_schema=False)
def manual_append_route(instrument_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    def run():
        expected=manual_registry.ManualObservationInput.model_validate(body).id
        doc=manual_registry.append_observation(principal,instrument_id,body)
        return {'observation':_manual_checked(doc,'observation',expected=expected,instrument_id=instrument_id)}
    return _manual_call(request,run)

def _manual_snapshot_document(principal:AuthenticatedPrincipal,instrument_id:UUID)->dict:
    doc=manual_registry.get_snapshot(principal,instrument_id,None)
    if type(doc) is not dict or set(doc)!={'instrument','cutoff','current','previous','provenance_kind','history_is_verified_feed'} or doc['provenance_kind']!='owner_declared' or doc['history_is_verified_feed'] is not False:
        raise StoreUnavailable()
    _manual_checked(doc['instrument'],'instrument',expected=instrument_id)
    try:
        cutoff=manual_registry.parse_timestamp(doc['cutoff'])
        if manual_registry.parse_timestamp(doc['instrument']['created_at'])>cutoff:
            raise ValueError()
    except (ValueError,TypeError):
        raise StoreUnavailable from None
    for k in ('current','previous'):
        row=doc[k]
        if row is not None:
            _manual_checked(row,'observation',instrument_id=instrument_id)
            if manual_registry.parse_timestamp(row['recorded_at'])>cutoff:
                raise StoreUnavailable()
            if set(row['field_values']) != {f['key'] for f in doc['instrument']['fields']}:
                raise StoreUnavailable()
    if doc['previous'] is not None and (doc['current'] is None or manual_registry.parse_timestamp(doc['previous']['reference_at'])>=manual_registry.parse_timestamp(doc['current']['reference_at'])):
        raise StoreUnavailable()
    return doc

@api.get(_MANUAL_ROOT+'/{instrument_id}/snapshot',include_in_schema=False)
def manual_snapshot_route(instrument_id:UUID,request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    return _manual_call(request,lambda:{'snapshot':_manual_snapshot_document(principal,instrument_id),'historical_replay_verified':False,'manual_execution_enabled':False})

@api.post(_MANUAL_ROOT+'/{instrument_id}/alert-preview',include_in_schema=False)
def manual_alert_preview_route(instrument_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    def run():
        model=ManualAlertPreviewInput.model_validate(body)
        if model.draft.target_id!=instrument_id:raise ValueError('target mismatch')
        doc=_manual_snapshot_document(principal,instrument_id)
        return {'alert_preview':preview_manual_alert(model,doc),'snapshot':doc,'historical_replay_verified':False,'manual_execution_enabled':False}
    return _manual_call(request,run)


_MANUAL_ALERT_POLICY_ROOT='/api/v1/me/strategies/manual-alert-policies'
@api.get(_MANUAL_ALERT_POLICY_ROOT,include_in_schema=False)
def manual_alert_policy_list_route(request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    return _manual_call(request,lambda:{'policies':manual_alert_policy.list_policies(principal),**manual_alert_policy.policy_flags()})

@api.post(_MANUAL_ALERT_POLICY_ROOT,include_in_schema=False)
def manual_alert_policy_save_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    return _manual_call(request,lambda:{'policy':manual_alert_policy.save_policy(principal,body),**manual_alert_policy.policy_flags()})


@api.get('/api/v1/me/strategies/watchlist',include_in_schema=False)
def watchlist_route(request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    from app.strategy_lab.watchlist_manager import watchlist_document
    try:out=watchlist_document(load_watchlist_revisions(principal),datetime.now(timezone.utc))
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError):return _store_error(request,StoreUnavailable())
    return JSONResponse(content=out,headers={'Cache-Control':'no-store'})

@api.post('/api/v1/me/strategies/watchlist',include_in_schema=False)
def watchlist_member_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.watchlist_manager import parse_member_input,watchlist_document
    rid=getattr(request.state,'request_id','unavailable')
    try:
        data=parse_member_input(body,datetime.now(timezone.utc));rows=save_watchlist_member(principal,data);out=watchlist_document(rows,datetime.now(timezone.utc))
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,OverflowError):return _error(400,'validation_error','Metadati watchlist non validi: controlla identità, data dichiarata, fuso e revisione.',rid)
    return JSONResponse(content=out,headers={'Cache-Control':'no-store'})

@api.get('/api/v1/me/strategies/monitoring-status',include_in_schema=False)
def monitoring_status_route(request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    from app.strategy_lab.monitoring_status import status_document
    try:out=status_document(load_forward_dashboard(principal))
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    return JSONResponse(content=jsonable_encoder(out),headers={'Cache-Control':'no-store'})

@api.post('/api/v1/me/strategies/monitoring-fixture',include_in_schema=False)
def monitoring_fixture_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.monitoring_status import monitoring_fixture
    if body!={}:return _error(400,'validation_error','La fixture non accetta dati o credenziali.',getattr(request.state,'request_id','unavailable'))
    return JSONResponse(content=monitoring_fixture(),headers={'Cache-Control':'no-store'})

@api.post('/api/v1/me/strategies/alert-policy',include_in_schema=False)
def forward_alert_policy_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.advanced_contract import _timestamp
    from app.strategy_lab.screening import integer
    rid=getattr(request.state,'request_id','unavailable')
    try:
        if set(body)!={'strategy_id','version_id','expected_revision','enabled','candidate_min','cooldown_seconds','muted_until'} or type(body['enabled']) is not bool or any(type(body[k]) is not str for k in ('strategy_id','version_id')):raise ValueError('explicit scoped alert policy required')
        data=(UUID(body['strategy_id']),UUID(body['version_id']),integer(body['expected_revision'],0,2**31-1),body['enabled'],integer(body['candidate_min'],1,10000),integer(body['cooldown_seconds'],60,86400),None if body['muted_until'] is None else _timestamp(body['muted_until']))
        if load_forward_dashboard(principal) is None:return _error(503,'forward_draft_unavailable','Registro alert dormiente non installato. Nessun alert reale attivato.',rid)
        policy=save_forward_alert_policy(principal,data)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,OverflowError):return _error(400,'validation_error','Policy alert interna non valida.',rid)
    return JSONResponse(content=jsonable_encoder({'policy':policy,'external_delivery_enabled':False,'worker_activated':False}),headers={'Cache-Control':'no-store'})

@api.post('/api/v1/me/strategies/ack-alert',include_in_schema=False)
def forward_ack_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    rid=getattr(request.state,'request_id','unavailable')
    try:
        if set(body)!={'alert_id'} or type(body['alert_id']) is not str:raise ValueError('exact alert id required')
        if load_forward_dashboard(principal) is None:return _error(503,'forward_draft_unavailable','Registro alert dormiente non installato.',rid)
        if not ack_forward_alert(principal,UUID(body['alert_id'])):raise StoreNotFound
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError):return _error(400,'validation_error','Alert non valido.',rid)
    return JSONResponse(content={'acknowledged':True},headers={'Cache-Control':'no-store'})


@api.post("/api/v1/me/strategies/adjustment-preview",include_in_schema=False)
def adjustment_preview_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.adjustment_preview import preview
    from app.strategy_lab.persistence import _check_json_input_size
    from decimal import DecimalException
    try:
        _check_json_input_size(body);result=preview(body)
    except (ValueError,TypeError,KeyError,OverflowError,DecimalException):return _error(400,'validation_error','Dati corporate action, mapping o FX non validi oppure oltre i limiti.',getattr(request.state,'request_id','unavailable'))
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})


@api.post("/api/v1/me/strategies/calendar-preview",include_in_schema=False)
def calendar_preview_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from datetime import date
    from app.strategy_lab.data_contracts import fixture_calendar
    try:
        if set(body)!={'mic','first','last'} or any(type(body[k]) is not str for k in body):raise ValueError()
        result=fixture_calendar(body['mic'],date.fromisoformat(body['first']),date.fromisoformat(body['last']))
    except (ValueError,TypeError,OverflowError):return _error(400,'validation_error','Mercato fixture o intervallo non valido.',getattr(request.state,'request_id','unavailable'))
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})



def _verified_portfolio_record(record,record_id,request_hash=None):
    from app.strategy_lab.portfolio_history import verify_summary
    from app.strategy_lab.persistence import content_digest
    try:
        doc=verify_summary(record['summary'])
        if record['id']!=str(record_id) or record['request_hash']!=doc['request_hash'] or request_hash is not None and record['request_hash']!=request_hash or record['retention_assertion'] is not True or record['retention']['state']!='visible' or record['summary_digest']!=content_digest(doc):raise ValueError('portfolio record integrity')
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):raise StoreUnavailable from None
    return record

@api.get('/api/v1/me/strategies/portfolio-history',include_in_schema=False)
def portfolio_history_route(request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    try:result=list_portfolio_research(principal)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})

@api.get('/api/v1/me/strategies/portfolio-history/{record_id}',include_in_schema=False)
def portfolio_history_detail_route(record_id:UUID,request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    try:
        result=get_portfolio_research(principal,record_id)
        if result is None:raise StoreNotFound
        result=_verified_portfolio_record(result,record_id)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    return JSONResponse(content={'record':result},headers={'Cache-Control':'no-store'})

@api.post('/api/v1/me/strategies/portfolio-history/{record_id}/disposition',include_in_schema=False)
def portfolio_history_disposition_route(record_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.advanced_contract import _timestamp
    try:
        if set(body)!={'expected_revision','action','expires_at','confirmed'} or type(body['expected_revision']) is not int or not 0<=body['expected_revision']<=33 or body['confirmed'] is not True or body['action'] not in ('hide','expire_at') or (body['action']=='hide')!=(body['expires_at'] is None):raise ValueError('disposition')
        expires=None if body['expires_at'] is None else _timestamp(body['expires_at'])
        result=dispose_portfolio_research(principal,record_id,body['expected_revision'],body['action'],expires)
        return JSONResponse(content={'retention':result},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,OverflowError):return _store_error(request,StoreInvalidInput())

@api.post('/api/v1/me/strategies/portfolio-history',include_in_schema=False)
def record_portfolio_history_route(body:dict[str,Any],request:Request,idempotency_key:str=Header(...,alias='Idempotency-Key',min_length=16,max_length=128),principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.portfolio_history import selectors,summarize_portfolio
    from app.strategy_lab.portfolio_contract import capital_documents
    from app.strategy_lab.persistence import _check_json_input_size,content_digest
    rid=getattr(request.state,'request_id','unavailable')
    try:
        _check_json_input_size(body)
        if body.get('rights_to_store_derived') is not True:raise ValueError('explicit compact derived retention authority required')
        request_hash=content_digest(body);record_id=uuid5(principal.owner_id,'portfolio-derived:'+idempotency_key);key_digest=content_digest({'purpose':'portfolio-derived-history-v1','key':idempotency_key})
        existing=get_portfolio_research(principal,record_id,request_hash)
        if existing is not None:return JSONResponse(content={'record':_verified_portfolio_record(existing,record_id,request_hash),'replayed':True},headers={'Cache-Control':'no-store'})
        chosen=selectors(body,datetime.now(timezone.utc))
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una simulazione è già in corso.',rid)
        try:
            items=[];revisions={}
            for sid,vid,item in chosen:
                current=load_strategy_detail(principal,sid)
                if current is None:raise StoreNotFound
                if str(current.get('id'))!=str(sid) or 'archived_at' not in current or type(current.get('revision')) is not int:raise StoreUnavailable
                if current['archived_at'] is not None:raise StoreArchived
                if current['revision']!=item['expected_revision'] or str(current.get('active_version_id'))!=str(vid):raise StoreRevisionConflict
                version=_capital_version(principal,sid,vid);items.append((version,item['dataset'],item['leg_policy']));revisions[str(sid)]=item['expected_revision']
            manifest,result,provenance,_=capital_documents(items,body['portfolio_policy'],retain=False,rights_asserted=False)
            summary=summarize_portfolio([v for v,_,_ in items],revisions,request_hash,manifest,result,provenance)
            response=record_portfolio_research(principal,record_id,key_digest,request_hash,content_digest(summary),summary)
        finally:_QUANT_FIXTURE_GATE.release()
        stored=_verified_portfolio_record(response['record'],record_id,request_hash)
        if stored['summary_digest']!=content_digest(summary):raise StoreRevisionConflict
        return JSONResponse(status_code=200 if response['replayed'] else 201,content={'record':stored,'replayed':response['replayed']},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Portfolio compatto, diritti o fonti non validi; nessun dato raw salvato.',rid)


@api.get("/api/v1/me/strategies/{strategy_id}", include_in_schema=False)
def get_strategy_detail_route(
    strategy_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        strategy = load_strategy_detail(principal, strategy_id)
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    if strategy is None:
        return _strategy_not_found(request)
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({"strategy": strategy}),
        headers={"Cache-Control": "no-store"},
    )


@api.get("/api/v1/me/strategies/{strategy_id}/versions", include_in_schema=False)
def list_strategy_versions_route(
    strategy_id: UUID,
    request: Request,
    before_version_number: Optional[int] = Query(default=None, ge=1, le=2147483647),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        items, has_more = load_strategy_versions(
            principal, strategy_id, limit, before_version_number,
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    next_before_version_number = (
        items[-1]["version_number"] if has_more and items else None
    )
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({
            "items": items,
            "next_before_version_number": next_before_version_number,
            "has_more": has_more,
        }),
        headers={"Cache-Control": "no-store"},
    )


@api.get("/api/v1/me/strategies/{strategy_id}/versions/{version_id}", include_in_schema=False)
def get_strategy_version_detail_route(
    strategy_id: UUID,
    version_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        version = load_strategy_version_detail(principal, strategy_id, version_id)
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    if version is None:
        return _strategy_not_found(request)
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({"version": version}),
        headers={"Cache-Control": "no-store"},
    )


@api.get("/api/v1/me/strategies/{strategy_id}/runs/{run_id}", include_in_schema=False)
def get_strategy_run_detail_route(
    strategy_id: UUID,
    run_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_principal),
) -> JSONResponse:
    try:
        run = load_strategy_run_detail(principal, strategy_id, run_id)
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    if run is None:
        return _strategy_not_found(request)
    # Old provider raw snapshots cannot be disclosed merely because they
    # survived a prior release. Owner-requested caller imports stay compatible.
    provenance=run.get("provenance")
    manifest=run.get("manifest")
    result=run.get("result")
    if any(isinstance(x,dict) and x.get("source_kind")=="provider_download_retrospective" for x in (provenance,manifest,result)) or (isinstance(result,dict) and isinstance(result.get("source_snapshot"),dict) and "provider_bundle" in result["source_snapshot"]):
        return _error(403,"provider_retention_not_enforced","Risultato provider non disponibile: mancano diritti e conservazione verificati per la fonte.",getattr(request.state,"request_id","unavailable"))
    return JSONResponse(
        status_code=200,
        content=jsonable_encoder({"run": run}),
        headers={"Cache-Control": "no-store"},
    )


@api.get('/api/v1/me/strategies/{strategy_id}/runs/{run_id}/retention',include_in_schema=False)
def strategy_run_retention_route(strategy_id:UUID,run_id:UUID,request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    try:
        doc=get_strategy_run_retention(principal,strategy_id,run_id)
        return JSONResponse(content=jsonable_encoder({'strategy_id':strategy_id,'run_id':run_id,'retention':doc}),headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)


@api.post('/api/v1/me/strategies/{strategy_id}/runs/{run_id}/disposition',include_in_schema=False)
def strategy_run_disposition_route(strategy_id:UUID,run_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.advanced_contract import _timestamp
    try:
        if set(body)!={'expected_revision','action','expires_at','confirmed'} or type(body['expected_revision']) is not int or not 0<=body['expected_revision']<=32 or body['confirmed'] is not True or body['action'] not in ('hide','expire_at') or (body['action']=='hide')!=(body['expires_at'] is None):raise ValueError('disposition')
        expiry=None if body['expires_at'] is None else _timestamp(body['expires_at'])
        doc=dispose_strategy_run(principal,strategy_id,run_id,body['expected_revision'],body['action'],expiry)
        return JSONResponse(content=jsonable_encoder({'strategy_id':strategy_id,'run_id':run_id,'retention':doc}),headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,OverflowError):return _store_error(request,StoreInvalidInput())


@api.post("/api/v1/me/strategies", include_in_schema=False)
def create_strategy_route(
    body: StrategyCreateInput,
    request: Request,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128),
    principal: AuthenticatedPrincipal = Depends(require_strategy_write),
) -> JSONResponse:
    from app.strategy_lab.persistence import build_version, version_spec, require_new_version_engine

    strategy_id = uuid5(principal.owner_id, f"strategy:{idempotency_key}")
    version_id = uuid5(strategy_id, "version:1")
    try:
        version = build_version(
            str(strategy_id), 1, body.version.model_dump(), version_id=str(version_id)
        )
        spec = version_spec(version)
        if body.response_mode=='summary':
            try:existing=load_strategy_detail(principal,strategy_id)
            except StoreNotFound:existing=None
            if existing is not None:
                try:prior=load_strategy_version_detail(principal,strategy_id,version_id)
                except StoreNotFound:prior=None
                if prior is None or prior.get('strategy_name')!=body.name or prior.get('content_hash')!=version.content_hash or prior.get('spec')!=spec:
                    return _error(412,'idempotency_conflict','La chiave è già associata a una richiesta diversa.',getattr(request.state,'request_id','unavailable'))
                return JSONResponse(status_code=200,content=jsonable_encoder({'strategy':existing}),headers={'Cache-Control':'no-store'})
            require_new_version_engine(version)
            saved=save_strategy(principal,strategy_id,version_id,body.name,1,spec,version.content_hash)
            if saved is None:raise StoreUnavailable
            summary=load_strategy_detail(principal,strategy_id)
            if summary is None:raise StoreUnavailable
            return JSONResponse(status_code=200 if saved.get('replayed') else 201,content=jsonable_encoder({'strategy':summary}),headers={'Cache-Control':'no-store'})
        existing = _load_strategy(principal, strategy_id)
        if existing is not None:
            stored = next(
                (item for item in existing.get("versions", []) if str(item.get("id")) == str(version_id)),
                None,
            )
            if (
                stored is None
                or stored.get("strategy_name") != body.name
                or stored.get("content_hash") != version.content_hash
                or stored.get("spec") != spec
            ):
                return _error(412, "idempotency_conflict", "La chiave è già associata a una richiesta diversa.", getattr(request.state, "request_id", "unavailable"))
            return JSONResponse(status_code=200, content=jsonable_encoder({"strategy": existing}), headers={"Cache-Control": "no-store"})
        # Exact pre-existing idempotent replays were resolved above.
        require_new_version_engine(version)
        saved = save_strategy(
            principal, strategy_id, UUID(version.version_id), body.name, 1,
            spec, version.content_hash,
        )
        if saved is None:
            return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
        strategy = _load_strategy(principal, strategy_id)
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except (KeyError, TypeError, ValueError):
        return _error(400, "validation_error", "La versione strategia non è valida.", getattr(request.state, "request_id", "unavailable"))
    if strategy is None:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    return JSONResponse(status_code=200 if saved.get("replayed") else 201, content=jsonable_encoder({"strategy": strategy}), headers={"Cache-Control": "no-store"})


@api.post("/api/v1/me/strategies/{strategy_id}/versions", include_in_schema=False)
def add_strategy_version_route(
    strategy_id: UUID,
    body: StrategyEditInput,
    request: Request,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128),
    principal: AuthenticatedPrincipal = Depends(require_strategy_write),
) -> JSONResponse:
    from app.strategy_lab.persistence import build_version, version_spec, require_new_version_engine

    try:
        if body.response_mode=='summary':
            summary=load_strategy_detail(principal,strategy_id)
            if summary is None:return _strategy_not_found(request)
            version_id=uuid5(strategy_id,f'version:{idempotency_key}')
            try:prior=load_strategy_version_detail(principal,strategy_id,version_id)
            except StoreNotFound:prior=None
            if prior is not None:
                number=int(prior['version_number']);version=build_version(str(strategy_id),number,body.version.model_dump(),version_id=str(version_id));spec=version_spec(version)
                if prior.get('strategy_name')!=body.name or prior.get('content_hash')!=version.content_hash or prior.get('spec')!=spec:
                    return _error(412,'idempotency_conflict','La chiave è già associata a una richiesta diversa.',getattr(request.state,'request_id','unavailable'))
            else:
                if int(summary.get('revision',0))!=body.expected_revision:raise StoreRevisionConflict
                latest,_=load_strategy_versions(principal,strategy_id,1,None);number=int(latest[0]['version_number'])+1 if latest else 1
                version=build_version(str(strategy_id),number,body.version.model_dump(),version_id=str(version_id));require_new_version_engine(version);spec=version_spec(version)
            # Existing DB atomic CAS/replay compares exact idempotency key and
            # original expected revision, including archived historical replay.
            saved=save_strategy_version(principal,strategy_id,body.expected_revision,idempotency_key,version_id,number,body.name,spec,version.content_hash)
            if saved is None:raise StoreUnavailable
            updated=load_strategy_detail(principal,strategy_id)
            if updated is None:raise StoreUnavailable
            return JSONResponse(status_code=200 if saved.get('replayed') else 201,content=jsonable_encoder({'strategy':updated}),headers={'Cache-Control':'no-store'})
        strategy = _load_strategy(principal, strategy_id)
        if strategy is None:
            return _strategy_not_found(request)
        versions = strategy.get("versions", [])
        version_id = uuid5(strategy_id, f"version:{idempotency_key}")
        existing = next(
            (item for item in versions if str(item.get("id")) == str(version_id)),
            None,
        )
        if existing is not None:
            existing_number = int(existing["version_number"])
            replay = build_version(
                str(strategy_id), existing_number, body.version.model_dump(),
                version_id=str(version_id),
            )
            replay_spec = version_spec(replay)
            if (
                existing.get("content_hash") != replay.content_hash
                or existing.get("spec") != replay_spec
                or existing.get("strategy_name") != body.name
                or existing.get("request_idempotency_key") != idempotency_key
                or existing.get("request_expected_revision") != body.expected_revision
            ):
                return _error(412, "idempotency_conflict", "La chiave è già associata a una richiesta diversa.", getattr(request.state, "request_id", "unavailable"))
            return JSONResponse(status_code=200, content=jsonable_encoder({"strategy": strategy}), headers={"Cache-Control": "no-store"})
        if int(strategy.get("revision", 0)) != body.expected_revision:
            return _error(412, "revision_conflict", "La strategia è stata aggiornata.", getattr(request.state, "request_id", "unavailable"))
        next_number = max((int(item["version_number"]) for item in versions), default=0) + 1
        version = build_version(
            str(strategy_id), next_number, body.version.model_dump(), version_id=str(version_id)
        )
        # Never change historical spec/hash; canonical engine is enforced on new writes.
        require_new_version_engine(version)
        saved = save_strategy_version(
            principal, strategy_id, body.expected_revision, idempotency_key,
            UUID(version.version_id),
            next_number, body.name, version_spec(version), version.content_hash,
        )
        if saved is None:
            return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
        updated = _load_strategy(principal, strategy_id)
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except (KeyError, TypeError, ValueError):
        return _error(400, "validation_error", "La versione strategia non è valida.", getattr(request.state, "request_id", "unavailable"))
    if updated is None:
        return _strategy_not_found(request)
    return JSONResponse(status_code=200 if saved.get("replayed") else 201, content=jsonable_encoder({"strategy": updated}), headers={"Cache-Control": "no-store"})


class StrategyArchiveInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    expected_revision:int=Field(ge=1,strict=True)
    archived:bool=Field(strict=True)


@api.post("/api/v1/me/strategies/{strategy_id}/archive",include_in_schema=False)
def strategy_archive_route(strategy_id:UUID,body:StrategyArchiveInput,request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    try:row=save_strategy_archive(principal,strategy_id,body.expected_revision,body.archived)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    if row is None:return _strategy_not_found(request)
    return JSONResponse(content=jsonable_encoder({'strategy':row}),headers={'Cache-Control':'no-store'})


class StrategyRenameInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:int=Field(ge=1,strict=True)
    name:str=Field(min_length=1,max_length=160,strict=True)
    @field_validator('name')
    @classmethod
    def clean_name(cls,value:str)->str:
        v=value.strip()
        if not v or any(ord(x)<32 or ord(x)==127 for x in v):raise ValueError('invalid name')
        return v


@api.post('/api/v1/me/strategies/{strategy_id}/rename',include_in_schema=False)
def strategy_rename_route(strategy_id:UUID,body:StrategyRenameInput,request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    try:row=save_strategy_name(principal,strategy_id,body.expected_revision,body.name)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    if row is None:return _strategy_not_found(request)
    return JSONResponse(content=jsonable_encoder({'strategy':row}),headers={'Cache-Control':'no-store'})


@api.post("/api/v1/me/strategies/{strategy_id}/promotions", include_in_schema=False)
def promote_strategy_route(
    strategy_id: UUID,
    body: StrategyPromotionInput,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_strategy_write),
) -> JSONResponse:
    try:
        # Exact owner-scoped transactional CAS handles existence/version/role;
        # avoid loading the complete historical strategy only to promote one ID.
        event = promote_saved_version(
            principal, strategy_id, body.version_id, body.expected_revision, body.reason,
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    if event is None:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    return JSONResponse(status_code=200, content=jsonable_encoder(event), headers={"Cache-Control": "no-store"})


@api.post("/api/v1/me/strategies/{strategy_id}/import-validate",include_in_schema=False)
def validate_manual_import_route(strategy_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.manual_import import dry_run,DryRunError
    rid=getattr(request.state,'request_id','unavailable')
    if set(body)!={'version_id','dataset'}:return _error(400,'validation_error','Richiesta di importazione non valida.',rid)
    try:
        if type(body['version_id']) is not str:raise ValueError()
        version_id=UUID(body['version_id'])
        row=load_strategy_version_detail(principal,strategy_id,version_id)
        if row is None:return _strategy_not_found(request)
        if str(row.get('strategy_id'))!=str(strategy_id) or str(row.get('version_id'))!=str(version_id):raise StoreUnavailable
        version=_stored_version({'id':strategy_id},{**row,'id':version_id})
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una validazione o simulazione è già in corso.',rid)
        try:result=dry_run(principal.owner_id,version,body['dataset'])
        finally:_QUANT_FIXTURE_GATE.release()
        from app.strategy_lab.persistence import canonical_json
        if len(canonical_json(result).encode('utf-8'))>1_500_000:return _error(413,'response_too_large','Riduci il numero di righe.',rid)
    except DryRunError as exc:
        return JSONResponse(content={'valid':False,'error':exc.document(),'persisted':False},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (KeyError,ValueError,TypeError,OverflowError):return _error(400,'validation_error','Dati o strategia non validi o oltre i limiti.',rid)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})


@api.post("/api/v1/me/strategies/{strategy_id}/backtests", include_in_schema=False)
def run_strategy_backtest_route(
    strategy_id: UUID,
    body: BacktestInput,
    request: Request,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=16, max_length=128),
    principal: AuthenticatedPrincipal = Depends(require_strategy_write),
) -> JSONResponse:
    from app.strategy_lab.persistence import (
        backtest_request_hash,
        evaluate_backtest_with_source,
        manifest_payload,
        result_payload,
    )

    try:
        # One owner-scoped immutable version lookup, not a load of every
        # historical version of the strategy. Active-at-commit is deliberately
        # NOT required for a historical, explicitly selected backtest.
        version_entry = load_strategy_version_detail(principal, strategy_id, body.version_id)
        if version_entry is None:
            return _strategy_not_found(request)
        if (str(version_entry.get("strategy_id")) != str(strategy_id)
                or str(version_entry.get("version_id")) != str(body.version_id)):
            raise StoreUnavailable
        version = _stored_version({"id":strategy_id}, {**version_entry,"id":body.version_id})
        manifest, _cost, result, source = evaluate_backtest_with_source(version, body.manifest, body.bars, body.cost_model,owner_id=principal.owner_id)
        result_doc = result_payload(result)
        manifest_doc = manifest_payload(manifest)
        request_hash = backtest_request_hash(version, body.manifest, body.bars, body.cost_model)
        provenance = {
            "engine_version": version.engine_version,
            "version_hash": version.content_hash,
            "dataset_snapshot_hash": manifest.dataset_snapshot_hash,
            "calendar_version": manifest.calendar_version,
            "cost_model_hash": manifest.cost_model_hash,
            "input_kind": "caller_supplied_normalized_bars",
            "simulation_only": True,
        }
        from app.strategy_lab.core import Rule
        if version.rule is Rule.FILTER_PIPELINE_V1 or source is not None:
            from app.strategy_lab.persistence import canonical_json,pipeline_manifest_binding
            if source is None:raise ValueError("missing validated pipeline source")
            binding=pipeline_manifest_binding(manifest,source,schema="filter-pipeline-manifest-v1" if version.rule is Rule.FILTER_PIPELINE_V1 else "legacy-guided-manifest-v1")
            provenance.update(source)
            provenance.update(binding)
            manifest_doc.update(source)
            manifest_doc.update(binding)
            result_doc.update(binding)
            if "dataset_coverage" in source:
                result_doc["dataset_coverage"]=source["dataset_coverage"]
            if len(canonical_json(result_doc).encode("utf-8"))>1_500_000:
                return _error(413,"response_too_large","Risultato oltre il limite disponibile.",getattr(request.state,"request_id","unavailable"))
        row = save_strategy_run(
            principal, UUID(manifest.run_id), strategy_id, body.version_id, "backtest",
            idempotency_key, request_hash, manifest_doc, result_doc, provenance,
        )
    except (StoreUnavailable, StoreUnauthenticated, StoreNotFound, StoreRevisionConflict, StoreInvalidInput, StoreArchived) as exc:
        return _store_error(request, exc)
    except (KeyError, IndexError, TypeError, ValueError, OverflowError):
        return _error(400, "validation_error", "I dati del backtest non sono validi.", getattr(request.state, "request_id", "unavailable"))
    if row is None:
        return _error(503, "dependency_unavailable", "Il servizio non è configurato.", getattr(request.state, "request_id", "unavailable"))
    replayed = bool(row.get("replayed"))
    run = {
        "run_id": str(row["run_id"]),
        "created_at": row.get("created_at"),
        "manifest": row.get("manifest", manifest_doc),
        "result": row.get("result", result_doc),
        "provenance": row.get("provenance", provenance),
    }
    return JSONResponse(
        status_code=200 if replayed else 201,
        content=jsonable_encoder({"run": run, "replayed": replayed}),
        headers={"Cache-Control": "no-store"},
    )

def _capital_version(principal,strategy_id,version_id):
    row=load_strategy_version_detail(principal,strategy_id,version_id)
    if row is None:raise StoreNotFound
    if str(row.get('strategy_id'))!=str(strategy_id) or str(row.get('version_id'))!=str(version_id):raise StoreUnavailable
    return _stored_version({'id':strategy_id},{**row,'id':version_id})


def _capital_preview_strategy(principal,strategy_id):
    # Snapshot archive status through the existing bounded owner-scoped
    # summary, not the full version history. Retained replays intentionally
    # leave the archive decision to the append-only DB recorder.
    row=load_strategy_detail(principal,strategy_id)
    if row is None:raise StoreNotFound
    if str(row.get('id'))!=str(strategy_id) or 'archived_at' not in row:raise StoreUnavailable
    if row['archived_at'] is not None:raise StoreArchived


@api.post('/api/v1/me/strategies/{strategy_id}/session-orb-preview',include_in_schema=False)
def session_orb_preview_route(strategy_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.session_orb import preview_manual
    from app.strategy_lab.persistence import _check_json_input_size
    from app.strategy_lab.core import Rule
    rid=getattr(request.state,'request_id','unavailable')
    try:
        _check_json_input_size(body)
        if set(body)!={'version_id','dataset'} or type(body['version_id']) is not str:raise ValueError('exact recurring ORB request required')
        v_id=UUID(body['version_id'])
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una simulazione è già in corso.',rid)
        try:
            _capital_preview_strategy(principal,strategy_id)
            version=_capital_version(principal,strategy_id,v_id)
            if version.rule is not Rule.SESSION_ORB:raise ValueError('dedicated recurring ORB version required')
            result=preview_manual(dict(version.parameters),body['dataset'])
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Simulazione ORB non valida: controlla contratto, fonte, diritti, sessioni e barre.',rid)
    return JSONResponse(content={**result,'version_id':str(v_id),'version_hash':version.content_hash},headers={'Cache-Control':'no-store'})


def _capital_request(principal,strategy_id,body,*,retain):
    from app.strategy_lab.portfolio_contract import capital_documents
    from app.strategy_lab.persistence import _check_json_input_size
    _check_json_input_size(body)
    expected={'version_id','dataset','leg_policy','portfolio_policy'}|({'rights_to_store_results'} if retain else set())
    if set(body)!=expected or type(body['version_id']) is not str:raise ValueError('exact capital request required')
    v_id=UUID(body['version_id'])
    if not retain:_capital_preview_strategy(principal,strategy_id)
    version=_capital_version(principal,strategy_id,v_id)
    return v_id,capital_documents([(version,body['dataset'],body['leg_policy'])],body['portfolio_policy'],retain=retain,rights_asserted=body.get('rights_to_store_results',False))


@api.post('/api/v1/me/strategies/{strategy_id}/capital-preview',include_in_schema=False)
def capital_preview_route(strategy_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    rid=getattr(request.state,'request_id','unavailable')
    try:
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una simulazione è già in corso.',rid)
        try:
            v_id,(manifest,result,provenance,_)=_capital_request(principal,strategy_id,body,retain=False)
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Simulazione non valida: controlla dati, valuta, unità, rischio, calendario e limiti.',rid)
    return JSONResponse(content={'manifest':manifest,'result':result,'provenance':provenance,'version_id':str(v_id),'persisted':False},headers={'Cache-Control':'no-store'})


@api.post('/api/v1/me/strategies/{strategy_id}/capital-backtest',include_in_schema=False)
def capital_backtest_route(strategy_id:UUID,body:dict[str,Any],request:Request,idempotency_key:str=Header(...,alias='Idempotency-Key',min_length=16,max_length=128),principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    rid=getattr(request.state,'request_id','unavailable')
    try:
        if body.get('rights_to_store_results') is not True:raise ValueError('explicit derived result retention consent required')
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una simulazione è già in corso.',rid)
        try:
            v_id,(manifest,result,provenance,request_hash)=_capital_request(principal,strategy_id,body,retain=True)
            run_id=uuid5(strategy_id,'capital-backtest:'+idempotency_key)
            row=save_strategy_run(principal,run_id,strategy_id,v_id,'backtest',idempotency_key,request_hash,manifest,result,provenance)
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Simulazione non valida: controlla fonte, diritti, valuta, unità, rischio e limiti.',rid)
    if row is None:return _error(503,'dependency_unavailable','Il servizio non è configurato.',rid)
    replayed=bool(row.get('replayed'));run={'run_id':str(row['run_id']),'created_at':row.get('created_at'),'version_id':str(v_id),'manifest':row.get('manifest',manifest),'result':row.get('result',result),'provenance':row.get('provenance',provenance)}
    return JSONResponse(status_code=200 if replayed else 201,content=jsonable_encoder({'run':run,'replayed':replayed}),headers={'Cache-Control':'no-store'})


@api.post('/api/v1/me/strategies/portfolio-preview',include_in_schema=False)
def portfolio_preview_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.portfolio_contract import capital_documents
    from app.strategy_lab.persistence import _check_json_input_size
    rid=getattr(request.state,'request_id','unavailable')
    try:
        _check_json_input_size(body)
        if set(body)!={'legs','portfolio_policy'} or type(body['legs']) is not list or not 1<=len(body['legs'])<=8:raise ValueError('bounded portfolio request required')
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una simulazione è già in corso.',rid)
        try:
            selectors=[];seen=set()
            for item in body['legs']:
                if type(item) is not dict or set(item)!={'strategy_id','version_id','dataset','leg_policy'} or any(type(item[k]) is not str for k in ('strategy_id','version_id')):raise ValueError('exact owner version selectors required')
                strategy_id=UUID(item['strategy_id']);version_id=UUID(item['version_id'])
                if strategy_id in seen:raise ValueError('one selected immutable version per strategy')
                seen.add(strategy_id);selectors.append((strategy_id,version_id,item))
            # Validate every strategy scope/archive snapshot before any expensive
            # evidence or indicator work. No active-at-commit promise.
            for strategy_id,_,_ in selectors:_capital_preview_strategy(principal,strategy_id)
            items=[(_capital_version(principal,sid,vid),item['dataset'],item['leg_policy']) for sid,vid,item in selectors]
            manifest,result,provenance,_=capital_documents(items,body['portfolio_policy'],retain=False,rights_asserted=False)
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Portfolio non valido: controlla versioni, calendari, dati e valuta comune.',rid)
    return JSONResponse(content={'manifest':manifest,'result':result,'provenance':provenance,'persisted':False},headers={'Cache-Control':'no-store'})



class ResearchBusy(Exception):pass
class ResearchInactive(Exception):pass
class ResearchReplay(Exception):
    def __init__(self,record):self.record=record

def _chronological_research(principal,strategy_id,body,register=None):
    from time import monotonic
    from app.strategy_lab.research_study import research_study
    from app.strategy_lab.advanced_contract import _timestamp
    from app.strategy_lab.persistence import _check_json_input_size
    _check_json_input_size(body)
    if set(body)!={'version_ids','dataset','leg_policy','portfolio_policy','config'} or type(body['version_ids']) is not list or not 1<=len(body['version_ids'])<=8 or any(type(x) is not str for x in body['version_ids']):raise ValueError('explicit bounded immutable version list required')
    ids=[UUID(x) for x in body['version_ids']]
    if len(set(ids))!=len(ids):raise ValueError('duplicate immutable version')
    if body['dataset'] is not None and (type(body['dataset']) is not dict or _timestamp(body['dataset']['requested_end'])>datetime.now(timezone.utc)):raise ValueError('historical caller window required')
    if not _QUANT_FIXTURE_GATE.acquire(blocking=False):raise ResearchBusy
    try:
        _capital_preview_strategy(principal,strategy_id)
        versions=[_capital_version(principal,strategy_id,vid) for vid in ids]
        deadline=monotonic()+20;source='synthetic' if body['dataset'] is None else 'caller_declared_retrospective'
        kwargs={} if register is None else {'register_holdout':register(versions[0],source)}
        result=research_study(versions,body['dataset'],body['leg_policy'],body['portfolio_policy'],body['config'],cancelled=lambda:monotonic()>=deadline,**kwargs)
        return versions[0],source,result
    finally:_QUANT_FIXTURE_GATE.release()

@api.post('/api/v1/me/strategies/{strategy_id}/research-preview',include_in_schema=False)
def research_preview_route(strategy_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.research_study import StudyCancelled
    rid=getattr(request.state,'request_id','unavailable')
    try:_,_,result=_chronological_research(principal,strategy_id,body)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except ResearchBusy:return _error(429,'research_busy','Una ricerca è già in corso.',rid)
    except StudyCancelled:return _error(408,'research_cancelled','Limite temporale della ricerca raggiunto; riduci finestre o candidati. Nessun risultato salvato.',rid)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Studio non valido: controlla versioni comparabili, fonte/diritti, calendario, finestre, costi e limiti.',rid)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})


@api.post('/api/v1/me/strategies/screen-preview',include_in_schema=False)
def screen_preview_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.screening import parse_universe,resolve_universe,parse_filters,parse_screen_data,screen,synthetic_screen
    from app.strategy_lab.advanced_contract import _timestamp
    from app.strategy_lab.persistence import _check_json_input_size
    rid=getattr(request.state,'request_id','unavailable')
    try:
        _check_json_input_size(body)
        if set(body) not in ({'mode','as_of','versions','filters','universe','datasets'},{'mode','as_of','versions','filters','universe','datasets','use_saved_watchlist'}) or ('use_saved_watchlist' in body and (body['use_saved_watchlist'] is not True or body['mode']!='caller_declared' or body['universe'] is not None)) or body['mode'] not in ('synthetic','caller_declared') or type(body['versions']) is not list or not 1<=len(body['versions'])<=8 or type(body['datasets']) is not list or len(body['datasets'])>64:raise ValueError('bounded exact screening request')
        cut=_timestamp(body['as_of']);filters=parse_filters(body['filters']);selectors=[];seen=set()
        if body['mode']=='caller_declared' and cut>datetime.now(timezone.utc):raise ValueError('caller historical cutoff cannot be future')
        for item in body['versions']:
            if type(item) is not dict or set(item)!={'strategy_id','version_id'} or any(type(item[k]) is not str for k in item):raise ValueError('explicit owner version selectors required')
            sid,vid=UUID(item['strategy_id']),UUID(item['version_id'])
            if sid in seen:raise ValueError('one version per strategy')
            seen.add(sid);selectors.append((sid,vid))
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una ricerca è già in corso.',rid)
        try:
            for sid,_ in selectors:_capital_preview_strategy(principal,sid)
            versions=[_capital_version(principal,sid,vid) for sid,vid in selectors]
            if body['mode']=='synthetic':
                if body['universe'] is not None or body['datasets']:raise ValueError('server fixture accepts no caller evidence')
                result=synthetic_screen(versions,filters,as_of=cut)
            else:
                if body.get('use_saved_watchlist') is True:
                    from app.strategy_lab.watchlist_manager import saved_universe
                    universe=saved_universe(load_watchlist_revisions(principal))
                else:universe=parse_universe(body['universe'])
                members,_,_=resolve_universe(universe,cut);known={v.version_id:v for v in versions};datasets=[];keys=set();row_count=0
                for item in body['datasets']:
                    if type(item) is not dict or type(item.get('instrument_id')) is not str or type(item.get('version_id')) is not str:raise ValueError('explicit dataset scope')
                    key=(item['instrument_id'],item['version_id'])
                    if key in keys or key[0] not in members or key[1] not in known:raise ValueError('duplicate or unavailable dataset scope')
                    keys.add(key);d=parse_screen_data(item,known[key[1]],members[key[0]]);row_count+=sum(len(s.bars)+len(s.quotes) for s in d.evidence.streams)
                    if row_count>5000:raise ValueError('aggregate row cap')
                    datasets.append(d)
                result=screen(universe,versions,datasets,filters,as_of=cut)
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Scanner non valido: controlla versioni, universo, fonte, diritti, calendario e limiti.',rid)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})


@api.post('/api/v1/me/strategies/news-preview',include_in_schema=False)
def news_preview_route(body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.news_context import parse_news_filters,caller_news,synthetic_news
    from app.strategy_lab.advanced_contract import _timestamp
    from app.strategy_lab.persistence import _check_json_input_size
    rid=getattr(request.state,'request_id','unavailable')
    try:
        _check_json_input_size(body)
        if set(body)!={'mode','as_of','filters','package'} or body['mode'] not in ('synthetic','caller_declared'):raise ValueError('exact news metadata request')
        cut=_timestamp(body['as_of']);filters=parse_news_filters(body['filters'])
        if body['mode']=='caller_declared' and cut>datetime.now(timezone.utc):raise ValueError('caller historical cutoff cannot be future')
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una ricerca è già in corso.',rid)
        try:
            if body['mode']=='synthetic':
                if body['package'] is not None:raise ValueError('server fixture accepts no caller metadata')
                result=synthetic_news(filters,cut)
            else:result=caller_news(body['package'],filters,cut)
        finally:_QUANT_FIXTURE_GATE.release()
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','News o calendario macro non validi: verifica fonti, metadati, scope e limiti.',rid)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})


def _quant_provider_status(config=None) -> dict[str,object]:
    from app.strategy_lab.provider_preview import provider_status,compatible_preview_kinds
    from app.strategy_lab.source_rights import source_policy_status
    state=provider_status()
    state["compatible_entitlement_kinds"]=[] if config is None else compatible_preview_kinds(config,state)
    state["source_policy"]=source_policy_status(state)
    return state


def _load_strategy_active_only(principal:AuthenticatedPrincipal,strategy_id:UUID)->dict|None:
    """Bounded hot-path read using existing owner-scoped summary and detail."""
    row=load_strategy_detail(principal,strategy_id)
    if row is None:return None
    if str(row.get("id"))!=str(strategy_id):raise StoreUnavailable
    active=row.get("active_version_id")
    if row.get("archived_at") is not None:return {**row,"versions":[]}
    if active is None:return {**row,"versions":[]}
    entry=load_strategy_version_detail(principal,strategy_id,UUID(str(active)))
    if entry is None or str(entry.get("version_id"))!=str(active) or str(entry.get("strategy_id"))!=str(strategy_id):
        raise StoreUnavailable
    if entry.get("is_active") is not True:
        # Promotion between the two reads. No stale active evidence used.
        raise StoreRevisionConflict
    return {**row,"versions":[{**entry,"id":active}]}


def _quant_json_document(value: object) -> dict:
    from app.strategy_lab.persistence import canonical_json
    raw=json.loads(canonical_json(value))
    # JS numbers cannot represent epoch nanoseconds exactly; serialize ns fields as decimal strings.
    def safe(item):
        if type(item) is dict:
            return {k:str(v) if k.endswith("_ns") and type(v) is int else safe(v) for k,v in item.items()}
        if type(item) is list:return [safe(x) for x in item]
        return item
    result=safe(raw)
    if type(result) is not dict:raise ValueError("quant result must be an object")
    return result


def _active_quant_version(strategy: dict[str,Any],version_id: UUID|None=None):
    from app.strategy_lab.core import Rule
    active=strategy.get("active_version_id")
    if strategy.get("archived_at") is not None:return None
    if active is None or (version_id is not None and str(active)!=str(version_id)):return None
    entry=next((x for x in strategy.get("versions",[]) if str(x.get("id"))==str(active)),None)
    if entry is None:raise StoreUnavailable
    version=_stored_version(strategy,entry)
    return version if version.rule is Rule.QUANT_L1_RESIDUAL else None


@api.get("/api/v1/me/strategies/{strategy_id}/quant-status",include_in_schema=False)
def quant_strategy_status_route(strategy_id: UUID,request:Request,
    principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    from app.strategy_lab.quant_spec import parse_quant_spec
    from app.strategy_lab.quant_walkforward import research_spec_hash
    try:
        strategy=_load_strategy_active_only(principal,strategy_id)
        if strategy is None:return _strategy_not_found(request)
        version=_active_quant_version(strategy)
        pinned=None;config=None
        if version is not None:
            config,policy=parse_quant_spec(version.version_id,dict(version.parameters))
            pinned={"version_id":version.version_id,"content_hash":version.content_hash,
                    "parameters":dict(version.parameters),"engine_version":version.engine_version,
                    "research_spec_hash":research_spec_hash(config,policy)}
        return JSONResponse(content={"active_quant_version":pinned,"provider":_quant_provider_status(config),"fixture_available":pinned is not None},headers={"Cache-Control":"no-store"})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (KeyError,TypeError,ValueError):return _store_error(request,StoreUnavailable())


def _adaptive_research(principal,strategy_id,body,register=None):
    from app.strategy_lab.adaptive_model import offline_study,parse_settings
    from app.strategy_lab.quant_spec import parse_quant_spec
    from app.strategy_lab.quant_fixture import make_server_fixture
    from app.strategy_lab.quant_import import parse_retrospective_import,_ns
    from app.strategy_lab.persistence import _check_json_input_size
    _check_json_input_size(body,maximum_bytes=1_000_000)
    if set(body)!={'version_id','dataset','settings'} or type(body['version_id']) is not str or (body['dataset'] is not None and type(body['dataset']) is not dict):raise ValueError('exact offline model request required')
    selected=UUID(body['version_id']);parse_settings(body['settings'])
    strategy=_load_strategy_active_only(principal,strategy_id)
    if strategy is None:raise StoreNotFound
    if strategy.get('archived_at') is not None:raise StoreArchived
    version=_active_quant_version(strategy,selected)
    if version is None:raise ResearchInactive
    config,policy=parse_quant_spec(version.version_id,dict(version.parameters))
    if not _QUANT_FIXTURE_GATE.acquire(blocking=False):raise ResearchBusy
    try:
        if body['dataset'] is None:fixture,cutoff=make_server_fixture(config,policy)
        else:
            fixture=parse_retrospective_import(body['dataset'],config,policy)
            cutoff=min(fixture.retrieved_ns,_ns(body['dataset']['evaluation_end'],'evaluation_end')-1)
        source='synthetic' if body['dataset'] is None else 'caller_declared_retrospective'
        kwargs={} if register is None else {'register_holdout':register(version,source)}
        result=offline_study(version,fixture,cutoff,body['settings'],**kwargs)
        return version,source,result
    finally:_QUANT_FIXTURE_GATE.release()

@api.post('/api/v1/me/strategies/{strategy_id}/adaptive-preview',include_in_schema=False)
def adaptive_model_preview_route(strategy_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    rid=getattr(request.state,'request_id','unavailable')
    try:_,_,result=_adaptive_research(principal,strategy_id,body)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except ResearchInactive:return _error(409,'inactive_quant_version','Seleziona la versione quantitativa attiva per lo studio offline.',rid)
    except ResearchBusy:return _error(429,'research_busy','Una simulazione è già in corso.',rid)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Studio modello non valido: controlla versione, diritti dati, cronologia, finestre e limiti.',rid)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})

@api.get('/api/v1/me/strategies/{strategy_id}/research-history',include_in_schema=False)
def research_history_route(strategy_id:UUID,request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    try:result=list_derived_research(principal,strategy_id)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    return JSONResponse(content=result,headers={'Cache-Control':'no-store'})

@api.get('/api/v1/me/strategies/{strategy_id}/research-history/{record_id}',include_in_schema=False)
def research_history_detail_route(strategy_id:UUID,record_id:UUID,request:Request,principal:AuthenticatedPrincipal=Depends(require_principal))->JSONResponse:
    try:
        result=get_derived_research_record(principal,strategy_id,record_id)
        if result is not None:_verified_research_record(result,strategy_id,record_id)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    if result is None:return _strategy_not_found(request)
    return JSONResponse(content={'record':result},headers={'Cache-Control':'no-store'})

def _verified_research_record(record,strategy_id,record_id):
    from app.strategy_lab.persistence import content_digest
    from app.strategy_lab.research_history import SHAPES,validate_shape
    try:
        summary=record['summary'];kind=record['kind']
        if record['id']!=str(record_id) or record['strategy_id']!=str(strategy_id) or summary['strategy_id']!=str(strategy_id) or record['version_id']!=summary['version_id'] or record['version_hash']!=summary['version_hash'] or record['source_kind']!=summary['source_kind'] or not validate_shape(summary,SHAPES[kind]) or content_digest(summary)!=record['summary_digest'] or content_digest(summary['scope'])!=summary['scope_digest'] or (kind=='offline_model' and content_digest(summary['selection_settings'])!=summary['scope']['settings_digest']):raise ValueError('record integrity')
    except (ValueError,TypeError,KeyError,AttributeError):raise StoreUnavailable from None
    return record

@api.post('/api/v1/me/strategies/{strategy_id}/research-history/{record_id}/disposition',include_in_schema=False)
def research_disposition_route(strategy_id:UUID,record_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.advanced_contract import _timestamp
    try:
        if set(body)!={'expected_revision','action','expires_at','confirmed'} or type(body['expected_revision']) is not int or not 0<=body['expected_revision']<=33 or body['confirmed'] is not True or body['action'] not in ('hide','expire_at') or (body['action']=='hide')!=(body['expires_at'] is None):raise ValueError('disposition')
        expiry=None if body['expires_at'] is None else _timestamp(body['expires_at'])
        result=dispose_derived_research(principal,strategy_id,record_id,body['expected_revision'],body['action'],expiry)
        return JSONResponse(content={'retention':result},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,OverflowError):return _store_error(request,StoreInvalidInput())

@api.post('/api/v1/me/strategies/{strategy_id}/context-ranking',include_in_schema=False)
def context_history_rank_route(strategy_id:UUID,body:dict[str,Any],request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from datetime import datetime,timezone
    from app.strategy_lab.context_history_rank import rank_request,rank_history
    from app.strategy_lab.persistence import _check_json_input_size
    from app.strategy_lab.core import Rule
    try:
        _check_json_input_size(body)
        ids,scope,source,ctx,cut,minimum,windows=rank_request(body,datetime.now(timezone.utc))
        versions={}
        for vid in ids:
            v=_capital_version(principal,strategy_id,UUID(vid))
            if v.rule is not Rule.FILTER_PIPELINE_V2:raise ValueError('advanced versions required')
            versions[vid]=v.content_hash
        records=load_context_records(principal,strategy_id,scope,source,cut)
        for r in records:_verified_research_record(r,strategy_id,UUID(r['id']))
        result=rank_history(records,versions,scope,source,ctx,cut,minimum,windows)
        return JSONResponse(content=result,headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (ValueError,TypeError,KeyError,OverflowError,ArithmeticError):return _store_error(request,StoreInvalidInput())

@api.post('/api/v1/me/strategies/{strategy_id}/research-history',include_in_schema=False)
def record_research_history_route(strategy_id:UUID,body:dict[str,Any],request:Request,idempotency_key:str=Header(...,alias='Idempotency-Key',min_length=16,max_length=128),principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.research_history import KINDS,ns,symbols_for,summarize
    from app.strategy_lab.research_study import StudyCancelled
    from app.strategy_lab.persistence import _check_json_input_size,content_digest
    rid=getattr(request.state,'request_id','unavailable')
    try:
        _check_json_input_size(body)
        if set(body)!={'kind','expected_revision','rights_to_store_derived','input'} or body['kind'] not in KINDS or type(body['expected_revision']) is not int or body['expected_revision']<1 or body['rights_to_store_derived'] is not True or type(body['input']) is not dict:raise ValueError('explicit derived retention authority required')
        kind=body['kind'];revision=body['expected_revision'];record_id=uuid5(strategy_id,'derived-research:'+idempotency_key);request_hash=content_digest({'strategy_id':str(strategy_id),'body':body})
        prior=get_derived_research_record(principal,strategy_id,record_id,request_hash)
        if prior is not None:return JSONResponse(content={'record':_verified_research_record(prior,strategy_id,record_id),'replayed':True},headers={'Cache-Control':'no-store'})
        current=load_strategy_detail(principal,strategy_id)
        if current is None:raise StoreNotFound
        if current.get('archived_at') is not None:raise StoreArchived
        if type(current.get('revision')) is not int:raise StoreUnavailable
        if current['revision']!=revision:raise StoreRevisionConflict
        def register(version,source):
            def holdout(digest,start,end):
                registration=reserve_research_holdout(principal,strategy_id,version,revision,record_id,request_hash,digest,kind,source,symbols_for(version,kind),ns(start),ns(end))
                if registration.get('finalized') is True:
                    existing=get_derived_research_record(principal,strategy_id,record_id,request_hash)
                    if existing is None:raise StoreUnavailable
                    raise ResearchReplay(_verified_research_record(existing,strategy_id,record_id))
            return holdout
        compute=_chronological_research if kind=='chronological_study' else _adaptive_research
        version,source,result=compute(principal,strategy_id,body['input'],register=register)
        summary=summarize(version,kind,source,result)
        stored=record_derived_research(principal,strategy_id,version,revision,record_id,request_hash,kind,source,content_digest(summary),summary)
        _verified_research_record(stored,strategy_id,record_id)
        if stored.get('summary_digest')!=content_digest(summary):raise StoreRevisionConflict
        return JSONResponse(status_code=201,content={'record':stored,'replayed':False},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except ResearchReplay as exc:return JSONResponse(content={'record':exc.record,'replayed':True},headers={'Cache-Control':'no-store'})
    except ResearchInactive:return _error(409,'inactive_quant_version','Seleziona la versione quantitativa attiva per lo studio offline.',rid)
    except ResearchBusy:return _error(429,'research_busy','Una ricerca è già in corso.',rid)
    except StudyCancelled:return _error(408,'research_cancelled','Limite ricerca raggiunto. Controlla lo storico: una registrazione OOS precedente potrebbe essere presente senza report.',rid)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,ArithmeticError):return _error(400,'validation_error','Studio o diritti di conservazione non validi; nessun dato raw salvato. Verifica eventuale registrazione OOS.',rid)


@api.post("/api/v1/me/strategies/{strategy_id}/quant-fixture",include_in_schema=False)
def run_quant_fixture_route(strategy_id:UUID,body:QuantFixtureInput,request:Request,
    idempotency_key:str=Header(...,alias="Idempotency-Key",min_length=16,max_length=128),
    principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.quant_spec import parse_quant_spec,QUANT_RULE
    from app.strategy_lab.quant_fixture import make_server_fixture
    from app.strategy_lab.quant_walkforward import run_quant_walk_forward,research_spec_hash
    from app.strategy_lab.persistence import content_digest,canonical_json
    rid=getattr(request.state,"request_id","unavailable")
    try:
        strategy=_load_strategy_active_only(principal,strategy_id)
        if strategy is None:return _strategy_not_found(request)
        version=_active_quant_version(strategy,body.version_id)
        if version is None:return _error(409,"inactive_quant_version","Seleziona e attiva una versione quantitativa.",rid)
        config,policy=parse_quant_spec(version.version_id,dict(version.parameters))
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,"research_busy","Una simulazione è già in corso; verifica lo storico prima di riprovare.",rid)
        try:
            fixture,as_of_ns=make_server_fixture(config,policy)
            result=run_quant_walk_forward(fixture,as_of_ns=as_of_ns)
            result_doc=_quant_json_document({"family":QUANT_RULE,"evaluation":result})
            if len(canonical_json(result_doc).encode("utf-8"))>1_500_000:
                return _error(413,"response_too_large","Risultato oltre il limite disponibile.",rid)
            pin=research_spec_hash(config,policy)
            manifest_doc={"run_kind":"backtest","family":QUANT_RULE,"version_id":version.version_id,
                          "version_hash":version.content_hash,"research_spec_hash":pin,"fixture_id":fixture.fixture_id,
                          "snapshot_hash":result.snapshot_hash,"as_of_ns":str(as_of_ns),
                          "source_kind":"server_generated_synthetic_fixture","simulation_only":True,"synthetic":True,
                          "version_selection_policy":"active_at_request_start; immutable historical backtest, not atomic active-at-commit guarantee",
                          "forward_checkpoint":False,"fixture_pair_evaluation_budget":500000}
            provenance={"simulation_only":True,"synthetic":True,"provider_verified":False,
                        "rights_scope":"local_fixture_only","source_kind":"server_generated_synthetic_fixture",
                        "availability_basis":"explicit hypothetical fixture availability; not as-observed provider data",
                        "engine_version":version.engine_version,"version_hash":version.content_hash}
            request_hash=content_digest({"version_hash":version.content_hash,"manifest":manifest_doc,"result":result_doc,"provenance":provenance})
            current=_load_strategy_active_only(principal,strategy_id)
            current_version=None if current is None else _active_quant_version(current,body.version_id)
            if current_version is None or current_version.content_hash!=version.content_hash:
                return _error(412,"revision_conflict","La versione attiva è cambiata durante la simulazione.",rid)
            run_id=uuid5(strategy_id,"quant-fixture:"+idempotency_key)
            row=save_strategy_run(principal,run_id,strategy_id,body.version_id,"backtest",idempotency_key,
                                  request_hash,manifest_doc,result_doc,provenance)
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):return _error(400,"validation_error","Configurazione o scenario sintetico non supportati dai limiti del motore.",rid)
    if row is None:return _error(503,"dependency_unavailable","Il servizio non è configurato.",rid)
    replayed=bool(row.get("replayed"))
    run={"run_id":str(row["run_id"]),"created_at":row.get("created_at"),"manifest":row.get("manifest",manifest_doc),
         "result":row.get("result",result_doc),"provenance":row.get("provenance",provenance)}
    return JSONResponse(status_code=200 if replayed else 201,content=jsonable_encoder({"run":run,"replayed":replayed}),headers={"Cache-Control":"no-store"})


@api.post('/api/v1/me/strategies/{strategy_id}/market-preview',include_in_schema=False)
def market_preview_route(strategy_id:UUID,body:MarketPreviewInput,request:Request,
    principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.quant_spec import parse_quant_spec
    from app.strategy_lab.provider_preview import pinned_query,bounded_provider_preview,ProviderPreviewError
    rid=getattr(request.state,'request_id','unavailable')
    try:
        strategy=_load_strategy_active_only(principal,strategy_id)
        if strategy is None:return _strategy_not_found(request)
        version=_active_quant_version(strategy,body.version_id)
        if version is None:return _error(409,'inactive_quant_version','Seleziona e attiva una versione quantitativa.',rid)
        config,_=parse_quant_spec(version.version_id,dict(version.parameters))
        if any(not re.fullmatch(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$',bound) for bound in (body.start,body.end)):raise ValueError('invalid preview bounds')
        start=datetime.fromisoformat(body.start.replace('Z','+00:00'));end=datetime.fromisoformat(body.end.replace('Z','+00:00'))
        query=pinned_query(config,body.kind,body.scope,start,end)
        result=bounded_provider_preview(query)
        current=_load_strategy_active_only(principal,strategy_id)
        active=None if current is None else _active_quant_version(current,body.version_id)
        if active is None or active.content_hash!=version.content_hash:return _error(412,'revision_conflict','La versione attiva è cambiata durante la richiesta.',rid)
        return JSONResponse(content={'preview':result,'version_id':version.version_id,'version_hash':version.content_hash},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except ProviderPreviewError as exc:
        if exc.code=='provider_not_approved':return _error(503,'provider_not_approved','Anteprima provider non abilitata: mancano approvazioni o credenziali verificate.',rid)
        if exc.code in ('provider_busy','provider_rate_limited'):return _error(429,exc.code,'Provider temporaneamente occupato o limite raggiunto.',rid)
        if exc.code=='future_requested_window':return _error(400,exc.code,'La finestra deve essere storica.',rid)
        if exc.code in ('provider_auth_rejected','provider_access_or_entitlement_denied','credentials_missing'):return _error(503,'provider_access_unavailable','Credenziali o diritto di accesso non confermati dal provider.',rid)
        return _error(502,'provider_preview_failed','Il provider non ha restituito una risposta utilizzabile.',rid)
    except (KeyError,TypeError,ValueError,OverflowError):return _error(400,'validation_error','Finestra o simboli non supportati dal provider selezionato.',rid)


@api.post('/api/v1/me/strategies/{strategy_id}/quant-import-validate',include_in_schema=False)
def validate_quant_import_route(strategy_id:UUID,body:QuantImportValidationInput,request:Request,principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.quant_spec import parse_quant_spec
    from app.strategy_lab.quant_import import parse_retrospective_import,import_quality
    from app.strategy_lab.persistence import content_digest
    rid=getattr(request.state,'request_id','unavailable')
    try:
        strategy=_load_strategy_active_only(principal,strategy_id)
        if strategy is None:return _strategy_not_found(request)
        version=_active_quant_version(strategy,body.version_id)
        if version is None:return _error(409,'inactive_quant_version','Seleziona e attiva una versione quantitativa.',rid)
        config,policy=parse_quant_spec(version.version_id,dict(version.parameters))
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una validazione o simulazione è già in corso.',rid)
        try:
            if body.quantity_units_asserted is not True:raise ValueError('explicit compatible trade and quote quantity units required')
            dataset=parse_retrospective_import(body.dataset,config,policy)
            if body.bar_volume_unit=='unknown_or_ticks' and any(r['volume'] is not None for r in body.dataset['bars']):raise ValueError('unknown or tick bar volume must be null')
            quality=import_quality(dataset)
        finally:_QUANT_FIXTURE_GATE.release()
        return JSONResponse(content={'valid':True,'persisted':False,'simulation_only':True,'version_id':version.version_id,'version_hash':version.content_hash,'source_snapshot_sha256':content_digest(body.dataset),'quality':quality,'quantity_units_asserted':True,'bar_volume_unit':body.bar_volume_unit,'quantity_units_verified':False,'retention_on_save':'normalized_caller_snapshot_and_simulated_result'},headers={'Cache-Control':'no-store'})
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):return _error(400,'validation_error','Dati quantitativi non validi: controlla formato, coppia, tempi, diritti e limiti.',rid)

@api.post('/api/v1/me/strategies/{strategy_id}/quant-import',include_in_schema=False)
def run_quant_import_route(strategy_id:UUID,body:QuantImportInput,request:Request,
    idempotency_key:str=Header(...,alias='Idempotency-Key',min_length=16,max_length=128),
    principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    from app.strategy_lab.quant_spec import parse_quant_spec,QUANT_RULE
    from app.strategy_lab.quant_import import parse_retrospective_import
    from app.strategy_lab.quant_walkforward import run_quant_walk_forward,research_spec_hash
    from app.strategy_lab.persistence import content_digest,canonical_json
    rid=getattr(request.state,'request_id','unavailable')
    try:
        strategy=_load_strategy_active_only(principal,strategy_id)
        if strategy is None:return _strategy_not_found(request)
        version=_active_quant_version(strategy,body.version_id)
        if version is None:return _error(409,'inactive_quant_version','Seleziona e attiva una versione quantitativa.',rid)
        config,policy=parse_quant_spec(version.version_id,dict(version.parameters))
        if not _QUANT_FIXTURE_GATE.acquire(blocking=False):return _error(429,'research_busy','Una simulazione è già in corso.',rid)
        try:
            dataset=parse_retrospective_import(body.dataset,config,policy)
            result=run_quant_walk_forward(dataset,as_of_ns=dataset.retrieved_ns)
            raw_hash=content_digest(body.dataset)
            result_doc=_quant_json_document({'family':QUANT_RULE,'evaluation':result,'source_snapshot':body.dataset,'source_snapshot_sha256':raw_hash})
            if len(canonical_json(result_doc).encode('utf-8'))>1_500_000:return _error(413,'response_too_large','Dati e risultato superano il limite di conservazione: suddividi il periodo.',rid)
            pin=research_spec_hash(config,policy)
            manifest_doc={'run_kind':'backtest','family':QUANT_RULE,'version_id':version.version_id,'version_hash':version.content_hash,
                'research_spec_hash':pin,'snapshot_hash':result.snapshot_hash,'source_snapshot_sha256':raw_hash,'as_of_ns':str(dataset.retrieved_ns),
                'source_kind':'caller_supplied_retrospective','simulation_only':True,'synthetic':False,
                'version_selection_policy':'active_at_request_start; immutable historical backtest, not atomic active-at-commit guarantee','forward_checkpoint':False}
            provenance={'simulation_only':True,'synthetic':False,'provider_verified':False,'rights_scope':'caller_asserted_right_to_store_unverified',
                'source_kind':'caller_supplied_retrospective','source_description':dataset.source_description,
                'calendar_source_id':dataset.calendar_source_id,'calendar_verified':False,'availability_basis':'explicit hypothetical delay; not as-observed',
                'availability_delay_ns':str(dataset.availability_delay_ns),'source_snapshot_sha256':raw_hash,'engine_version':version.engine_version,'version_hash':version.content_hash}
            request_hash=content_digest({'version_hash':version.content_hash,'manifest':manifest_doc,'result':result_doc,'provenance':provenance})
            current=_load_strategy_active_only(principal,strategy_id);active=None if current is None else _active_quant_version(current,body.version_id)
            if active is None or active.content_hash!=version.content_hash:return _error(412,'revision_conflict','La versione attiva è cambiata durante l’analisi.',rid)
            run_id=uuid5(strategy_id,'quant-import:'+idempotency_key)
            row=save_strategy_run(principal,run_id,strategy_id,body.version_id,'backtest',idempotency_key,request_hash,manifest_doc,result_doc,provenance)
        finally:_QUANT_FIXTURE_GATE.release()
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    except (KeyError,IndexError,TypeError,ValueError,OverflowError):return _error(400,'validation_error','Importazione retrospettiva non valida. Verifica fonte, diritti, calendario, formato e limiti del periodo.',rid)
    if row is None:return _error(503,'dependency_unavailable','Il servizio non è configurato.',rid)
    replayed=bool(row.get('replayed'));run={'run_id':str(row['run_id']),'created_at':row.get('created_at'),
        'manifest':row.get('manifest',manifest_doc),'result':row.get('result',result_doc),'provenance':row.get('provenance',provenance)}
    return JSONResponse(status_code=200 if replayed else 201,content=jsonable_encoder({'run':run,'replayed':replayed}),headers={'Cache-Control':'no-store'})


@api.post('/api/v1/me/strategies/{strategy_id}/quant-provider-import',include_in_schema=False)
def run_quant_provider_import_route(strategy_id:UUID,body:ProviderCryptoImportInput,request:Request,
    idempotency_key:str=Header(...,alias='Idempotency-Key',min_length=16,max_length=128),
    principal:AuthenticatedPrincipal=Depends(require_strategy_write))->JSONResponse:
    # Retain the declared API surface, but never start a provider bundle or
    # disclose historical raw replay without a verified owner/feed right and
    # actual expiry/purge/replay enforcement. Global flags are insufficient.
    rid=getattr(request.state,'request_id','unavailable')
    try:
        strategy=_load_strategy_active_only(principal,strategy_id)
        if strategy is None:return _strategy_not_found(request)
        if _active_quant_version(strategy,body.version_id) is None:
            return _error(409,'inactive_quant_version','Seleziona e attiva una versione quantitativa.',rid)
    except (StoreUnavailable,StoreUnauthenticated,StoreNotFound,StoreRevisionConflict,StoreInvalidInput,StoreArchived) as exc:return _store_error(request,exc)
    return _error(503,'provider_retention_not_enforced','Ricerca da provider non abilitata: mancano diritti specifici e conservazione verificabile. È disponibile soltanto l’anteprima autorizzata.',rid)


def foundation_openapi() -> dict:
    if api.openapi_schema:
        return api.openapi_schema
    schema = get_openapi(title=api.title, version=api.version, routes=api.routes)
    components = schema.setdefault("components", {})
    components.setdefault("securitySchemes", {})["appSession"] = {
        "type": "apiKey",
        "in": "cookie",
        "name": "tx_session",
    }
    for path, path_item in schema.get("paths", {}).items():
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            operation["responses"].pop("422", None)
            if path.startswith("/api/v1/me/"):
                operation["security"] = [{"appSession": []}]
    profile_patch_schema = components.get("schemas", {}).get("ProfilePatch")
    if isinstance(profile_patch_schema, dict):
        profile_patch_schema["minProperties"] = 1
        for field_name, property_schema in profile_patch_schema.get("properties", {}).items():
            property_schema.pop("nullable", None)
            property_schema.pop("default", None)
            if field_name == "ui_language":
                for union_key in ("anyOf", "oneOf"):
                    if union_key in property_schema:
                        property_schema[union_key] = [
                            option for option in property_schema[union_key]
                            if option.get("type") != "null"
                        ]
    components.get("schemas", {}).pop("HTTPValidationError", None)
    components.get("schemas", {}).pop("ValidationError", None)
    api.openapi_schema = schema
    return schema


api.openapi = foundation_openapi


# Documentation and OpenAPI are available only to in-process tooling via `api.openapi()`.
# They are not exposed as HTTP routes until the foundation spec and CI gate are active.
def _build_http_app():
    inner = FailClosedMeMiddleware(StrategyLabBodyLimitMiddleware(api))
    public_origin = os.environ.get("TX_PUBLIC_ORIGIN")
    csrf_key_hex = os.environ.get("TX_CSRF_HMAC_KEY_HEX")
    if not public_origin and not csrf_key_hex:
        # With no selected issuer configuration, protected API routes remain
        # fail-closed. Do not invent a local identity or development session.
        return inner
    if not public_origin or not csrf_key_hex:
        raise RuntimeError("TX_PUBLIC_ORIGIN and TX_CSRF_HMAC_KEY_HEX must be configured together")
    if len(csrf_key_hex) != 64:
        raise RuntimeError("TX_CSRF_HMAC_KEY_HEX must contain exactly 32 bytes as hex")
    try:
        csrf_key = bytes.fromhex(csrf_key_hex)
    except ValueError:
        raise RuntimeError("TX_CSRF_HMAC_KEY_HEX must contain hexadecimal bytes") from None
    if len(csrf_key) != 32:
        raise RuntimeError("TX_CSRF_HMAC_KEY_HEX must contain exactly 32 bytes as hex")
    return TrustedSessionMiddleware(
        inner,
        lambda session_hash: resolve_session_owner(session_hash, GOOGLE_ISSUER),
        csrf_hmac_key=csrf_key,
        public_origin=public_origin,
        trusted_origins={public_origin},
    )


app = _build_http_app()
