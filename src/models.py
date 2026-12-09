"""Pydantic v2 models for the Mexico SAT 69-B checker."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Status(StrEnum):
    PRESUNTO = "Presunto"
    DESVIRTUADO = "Desvirtuado"
    DEFINITIVO = "Definitivo"
    SENTENCIA_FAVORABLE = "Sentencia Favorable"
    NOT_LISTED = "NOT_LISTED"


class MatchType(StrEnum):
    EXACT_RFC = "EXACT_RFC"
    PARTIAL_NAME = "PARTIAL_NAME"
    FUZZY_NAME = "FUZZY_NAME"
    NO_MATCH = "NO_MATCH"
    INVALID_RFC = "INVALID_RFC"


class ActorInput(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    rfcs: list[str] = Field(default_factory=list)
    company_names: list[str] = Field(default_factory=list, alias="companyNames")
    include_not_found: bool = Field(default=True, alias="includeNotFound")
    max_matches_per_name: int = Field(default=5, ge=1, le=50, alias="maxMatchesPerName")
    fuzzy_threshold: int = Field(default=88, ge=50, le=100, alias="fuzzyThreshold")
    force_refresh: bool = Field(default=False, alias="forceRefresh")


class Record69B(BaseModel):
    """One row of the SAT Listado_completo_69-B.csv, reduced to the fields we expose."""

    model_config = ConfigDict(frozen=True)

    rfc: str
    taxpayer_name: str
    status: Status
    sat_office_number: str | None = None
    sat_publication_date: str | None = None
    dof_publication_date: str | None = None


class CheckResult(BaseModel):
    """Flat output item pushed to the dataset (one PPE `rfc-check` event each)."""

    query: str
    match_type: MatchType
    rfc: str | None = None
    taxpayer_name: str | None = None
    status: Status
    sat_office_number: str | None = None
    sat_publication_date: str | None = None
    dof_publication_date: str | None = None
    checked_at: str
    source_url: str
