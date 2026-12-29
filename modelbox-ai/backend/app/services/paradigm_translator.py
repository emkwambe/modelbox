"""Paradigm translator — transforms a model between architectural paradigms.

Implements FR-3: one-click transformation between 3NF, Kimball Dimensional,
Data Vault 2.0, and OBT. The current model graph is read from the metadata
store, handed to the routed LLM with paradigm-specific synthesis strategy, and
the resulting graph is persisted as a new version of the model (FR-3.2 —
descriptions/semantics preserved across the switch).
"""

from __future__ import annotations

import logging
import time
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.metadata_store import DataModel
from app.schemas.data_model import (
    Paradigm,
    SynthesizedModel,
    TransformParadigmRequest,
    TransformParadigmResponse,
    ValidationIssue,
)
from app.services import row_guard
from app.services.approval import is_current_version_approved
from app.services.graph_engine import GraphEngine
from app.services.graph_repository import GraphRepository
from app.services.llm_gateway import LLMGateway
from app.services.sql_fragments import model_dialect
from app.services.synthesis_engine import SynthesisEngine

logger = logging.getLogger(__name__)


class TransformRefused(Exception):
    """Base for a transform the translator declined before overwriting anything."""


class ModelApprovedError(TransformRefused):
    """The model's current version carries a recorded sign-off."""


class TransformLintError(TransformRefused):
    """The transformed graph has linter errors, so it did not replace the model's."""

    def __init__(self, errors: list[ValidationIssue]) -> None:
        self.errors = errors
        codes = ", ".join(sorted({issue.code for issue in errors}))
        super().__init__(f"The transformed graph has linter errors ({codes}); nothing was saved.")

# Per-paradigm synthesis strategy injected into the transform prompt (Blueprint §4.1).
_PARADIGM_STRATEGY: dict[str, str] = {
    "3NF": (
        "Normalize entities up to 3NF/BCNF. Eliminate redundancy and derive "
        "explicit foreign-key relationships."
    ),
    "KIMBALL": (
        "Identify business processes, declare grain, then separate additive "
        "FACT tables from DIMENSION tables (model SCD Type 2 where relevant)."
    ),
    "DATA_VAULT": (
        "Decompose into HUBs (business keys), LINKs (relationships), and "
        "SATELLITEs (descriptive context). Add hash keys, load_datetime, and "
        "record_source columns to every entity."
    ),
    "OBT": (
        "Denormalize dimensions and facts into flattened, columnar-optimized "
        "One Big Table structures with nested JSON where appropriate."
    ),
}


class ParadigmTranslator:
    """Transforms a persisted model into a different modeling paradigm."""

    def __init__(self, session: AsyncSession, gateway: LLMGateway) -> None:
        self._session = session
        self._gateway = gateway
        self._synthesis = SynthesisEngine(session, gateway)

    async def transform(
        self,
        model_id: uuid.UUID,
        request: TransformParadigmRequest,
        *,
        user_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
    ) -> TransformParadigmResponse | None:
        """Transform ``model_id`` into ``request.target_paradigm``.

        The actor is threaded to the egress ledger (D4). Unlike synthesis this
        call has a model to name, and naming it is the difference between an
        operator seeing that a prompt went to a provider and seeing which of
        their models it described.

        Three refusals, all before the graph is touched. Options that hold rows
        of data are refused first (``row_guard``). An approved version is
        refused before the provider is called, since nothing could be saved
        and the prompt would leave for no purpose. A result with linter errors
        is refused after the call and before the overwrite, so the model keeps
        the graph it had.
        """
        started = time.perf_counter()
        await row_guard.refuse_rows(
            self._session, row_guard.strings(request.options.model_dump()), feature="transform",
            where="an option of the transform", user_id=user_id, workspace_id=workspace_id)

        model = await self._session.get(DataModel, model_id)
        if model is None:
            return None
        if await is_current_version_approved(self._session, model):
            raise ModelApprovedError(
                f"Model {model_id} version {model.version_number} is approved; "
                "transforming it would replace the graph that was signed off."
            )
        previous_paradigm = model.current_paradigm

        current = await self._synthesis.get_model(model_id)
        if current is None:
            return None

        prompt = self._build_prompt(current, request)
        transformed = await self._gateway.structured_completion(
            task="schema_reasoning_and_erd",
            prompt=prompt,
            response_model=SynthesizedModel,
            system_prompt=(
                "You are an expert data modeler performing a paradigm "
                "transformation. Preserve all column descriptions and semantic "
                "tags across the switch."
            ),
            model_id=model_id,
            user_id=user_id,
            workspace_id=workspace_id,
        )

        report = GraphEngine().validate(
            transformed.entities, transformed.relationships, dialect=model_dialect(model)
        )
        errors = [issue for issue in report.issues if issue.severity == "error"]
        if errors:
            raise TransformLintError(errors)

        # Replace the model's graph with the transformed one and bump version.
        await GraphRepository(self._session).replace_graph(
            model_id, transformed.entities, transformed.relationships
        )
        model.current_paradigm = str(request.target_paradigm)
        model.version_number += 1
        await self._session.flush()

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return TransformParadigmResponse(
            model_id=model_id,
            previous_paradigm=Paradigm(previous_paradigm)
            if previous_paradigm
            else None,
            new_paradigm=request.target_paradigm,
            generated_entities_count=len(transformed.entities),
            entities=transformed.entities,
            transformation_execution_time_ms=elapsed_ms,
        )

    # -- internals ----------------------------------------------------------
    @staticmethod
    def _build_prompt(current, request: TransformParadigmRequest) -> str:
        strategy = _PARADIGM_STRATEGY.get(str(request.target_paradigm), "")
        entity_summaries = "\n".join(
            f"- {e.entity_name} ({e.entity_type}): "
            f"{', '.join(c.name for c in e.columns)}"
            for e in current.entities
        )
        return (
            f"Transform the following model into {request.target_paradigm}.\n"
            f"Strategy: {strategy}\n"
            f"Preserve descriptions: {request.preserve_descriptions}\n"
            f"Options: {request.options.model_dump()}\n\n"
            f"Current entities:\n{entity_summaries}"
        )
