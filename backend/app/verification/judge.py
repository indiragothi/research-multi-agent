"""Ask an independent model whether each claim is supported by its quotes."""

import asyncio
import logging
import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.agent.prompts import DATA_RULE, as_data
from app.agent.schemas import Claim
from app.config import Settings
from app.database.models import ClaimStatus
from app.llm.runner import LlmError, LlmRunner

logger = logging.getLogger(__name__)

BATCH_SIZE = 6

SYSTEM = f"""You are a strict fact checker. For each numbered claim, decide whether its quotes
support it. Use only the quotes and the text around them, never your own knowledge.

- supported: the quotes state everything in the claim.
- partial: the quotes support a part of the claim, but the claim adds something, is more certain,
  or is more general than the quotes. A result from one study, product or dataset does not support
  a claim about all cases. "Can" or "may" in a quote does not support "does" or "always".
- not_supported: the quotes do not state the claim, or they contradict it.

Different wording with the same meaning is fine. Check every number, name and condition.
Give a verdict for every claim. Write the reason first, in one short sentence, then the status.
{DATA_RULE}"""


COMPARE = f"""You check whether sources really disagree. For each numbered topic you get statements
from different sources. Decide how they relate.

- opposite: they answer the same question in opposite directions, such as faster and slower or
  another winner, or they give clearly different values for the same measurement. Different people,
  tasks or settings in the studies do not change this.
- compatible: they reach the same conclusion, or a reader can believe all of them. For example
  "reduces errors" and "does not prevent errors", a strength and a limit, or facts about
  different things.

Judge the statements, not the topic. Give an answer for every topic. Write the reason first, in one
short sentence, then the relation.
{DATA_RULE}"""


class Verdict(BaseModel):
    claim: int = Field(description="Number of the claim")
    reason: str = Field(description="One short sentence")
    status: Literal["supported", "partial", "not_supported"]


class Verdicts(BaseModel):
    verdicts: list[Verdict]


class Comparison(BaseModel):
    topic: int = Field(description="Number of the topic")
    reason: str = Field(description="One short sentence")
    relation: Literal["opposite", "compatible"]


class Comparisons(BaseModel):
    comparisons: list[Comparison]


class Judge:
    def __init__(
        self,
        settings: Settings,
        llm: LlmRunner,
        models: list[str] | None = None,
        batch_size: int = BATCH_SIZE,
        parallel: int = 4,
    ) -> None:
        self._models = models or [settings.verifier_model, settings.verifier_fallback_model]
        self._batch_size = batch_size
        self._parallel = asyncio.Semaphore(parallel)
        self._llm = llm

    async def check(self, claims: list[Claim], run_id: uuid.UUID | None) -> list[Claim]:
        """The same claims with status and reason. Unchecked claims stay `unverified`."""
        size = self._batch_size
        batches = [claims[i : i + size] for i in range(0, len(claims), size)]
        checked = await asyncio.gather(*(self._check_batch(batch, run_id) for batch in batches))
        return [claim for batch in checked for claim in batch]

    async def disagree(
        self, found: list[tuple[str, list[Claim]]], run_id: uuid.UUID | None
    ) -> set[int] | None:
        """Numbers of the topics whose views are opposite, or None if this was not checked."""
        if not found:
            return set()
        topics = "\n\n".join(
            "\n".join([f"Topic {number}: {topic}", *(f"- {view.text}" for view in views)])
            for number, (topic, views) in enumerate(found, start=1)
        )
        try:
            result = await self._llm.run(
                step="compare",
                models=self._models,
                system=COMPARE,
                user=as_data(topics),
                schema=Comparisons,
                run_id=run_id,
            )
        except LlmError as error:
            logger.warning("disagreements could not be compared: %s", error)
            return None
        return {item.topic for item in result.output.comparisons if item.relation == "opposite"}

    async def _check_batch(self, claims: list[Claim], run_id: uuid.UUID | None) -> list[Claim]:
        try:
            async with self._parallel:
                result = await self._llm.run(
                    step="verify",
                    models=self._models,
                    system=SYSTEM,
                    user="\n\n".join(describe(n, claim) for n, claim in enumerate(claims, start=1)),
                    schema=Verdicts,
                    run_id=run_id,
                )
        except LlmError as error:
            logger.warning("verifier not available: %s", error)
            verdicts = {}
        else:
            verdicts = {verdict.claim: verdict for verdict in result.output.verdicts}
        return [with_verdict(claim, verdicts.get(n)) for n, claim in enumerate(claims, start=1)]


def batches_needed(count: int) -> int:
    return -(-count // BATCH_SIZE)


def with_verdict(claim: Claim, verdict: Verdict | None) -> Claim:
    if verdict is None:
        update = {"status": ClaimStatus.UNVERIFIED, "reason": "The checker gave no answer."}
    else:
        update = {"status": ClaimStatus(verdict.status), "reason": verdict.reason}
    return claim.model_copy(update=update)


def describe(number: int, claim: Claim) -> str:
    evidence = "\n".join(
        f'Quote: "{item.quote}"\nText around it: {item.context}' for item in claim.evidence
    )
    return f"Claim {number}: {claim.text}\n{as_data(evidence)}"
