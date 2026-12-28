"""Check all claims of a report, correct the failed ones once, and remove the rest.

1. Code checks that each quote is in the stored page text.
2. An independent model judges each claim against its quotes.
3. Failed claims are rewritten once and judged again.
4. A claim that still fails is marked as removed. It leaves the report but is kept for metrics.
"""

import asyncio
import logging
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.agent.prompts import DATA_RULE, as_data
from app.agent.schemas import Claim
from app.config import Settings
from app.database.models import ClaimStatus
from app.database.runs import RunRepository
from app.llm.runner import LlmError, LlmRunner
from app.verification.judge import Judge, batches_needed
from app.verification.quote import find_quote

logger = logging.getLogger(__name__)

FAILED = {ClaimStatus.PARTIAL, ClaimStatus.NOT_SUPPORTED}
NOT_CHECKED = "some claims were not checked"

REWRITE = f"""A fact checker rejected some claims in a report. Rewrite each claim so that its quotes
fully support it. Say less, keep the conditions of the quotes, and add nothing new.
If the quotes support no useful statement, return an empty text for that claim.
{DATA_RULE}"""


class Rewrite(BaseModel):
    claim: int = Field(description="Number of the claim")
    text: str = Field(description="The corrected claim, or empty")


class Rewrites(BaseModel):
    rewrites: list[Rewrite]


@dataclass
class Verification:
    claims: list[Claim]
    # How many claims had each status before any correction. Shows what the verifier changes.
    first_check: dict[str, int] = field(default_factory=dict)
    limits_hit: list[str] = field(default_factory=list)


class Verifier:
    def __init__(self, settings: Settings, llm: LlmRunner, runs: RunRepository) -> None:
        self._settings = settings
        self._llm = llm
        self._runs = runs
        self._judge = Judge(settings, llm)

    async def verify(
        self,
        run_id: uuid.UUID,
        claims: list[Claim],
        seconds: float,
        say: Callable[[str], None] = lambda message: None,
    ) -> Verification:
        claims = await self._check_quotes(claims)
        with_quotes = [claim for claim in claims if claim.evidence]
        without = [claim for claim in claims if not claim.evidence]
        limits = []
        try:
            async with asyncio.timeout(max(seconds, 0)):
                if await self._calls_left(run_id) < batches_needed(len(with_quotes)):
                    raise TimeoutError
                checked = await self._judge.check(with_quotes, run_id)
        except TimeoutError:
            # Never let an unchecked claim look checked.
            checked = with_quotes
        if any(claim.status == ClaimStatus.UNVERIFIED for claim in checked):
            limits.append(NOT_CHECKED)
        first_check = dict(Counter(claim.status.value for claim in [*checked, *without]))

        failed = [claim for claim in checked if claim.status in FAILED]
        corrected = await self._correct(run_id, failed, seconds, say) if failed else {}
        result = []
        for claim in checked:
            if claim.status not in FAILED:
                result.append(claim)
                continue
            # The first version is kept as a removed claim, next to its corrected version.
            result.append(claim.model_copy(update={"removed": True}))
            if id(claim) in corrected:
                result.append(corrected[id(claim)])
        result += [claim.model_copy(update={"removed": True}) for claim in without]
        return Verification(result, first_check, limits)

    async def _check_quotes(self, claims: list[Claim]) -> list[Claim]:
        """Drop evidence whose quote is not in the stored page text. Needs no LLM."""
        source_ids = {item.source_id for claim in claims for item in claim.evidence}
        texts = await self._runs.source_texts(source_ids)
        checked = []
        for claim in claims:
            real = [
                item
                for item in claim.evidence
                if find_quote(texts.get(item.source_id, ""), item.quote)
            ]
            update = {"evidence": real}
            if not real:
                update |= {
                    "status": ClaimStatus.NOT_SUPPORTED,
                    "reason": "The quote is not in the source.",
                }
            checked.append(claim.model_copy(update=update))
        return checked

    async def _correct(
        self, run_id: uuid.UUID, failed: list[Claim], seconds: float, say: Callable[[str], None]
    ) -> dict[int, Claim]:
        """Corrected versions that passed the second check, by id() of the failed claim."""
        if await self._calls_left(run_id) < 1 + batches_needed(len(failed)):
            return {}
        one = len(failed) == 1
        say(
            "1 claim says more than its source, rewriting it"
            if one
            else f"{len(failed)} claims say more than their sources, rewriting them"
        )
        listed = "\n\n".join(
            f"Claim {number}: {claim.text}\nProblem: {claim.reason}\n"
            + as_data("\n".join(f'"{item.quote}"' for item in claim.evidence))
            for number, claim in enumerate(failed, start=1)
        )
        try:
            async with asyncio.timeout(max(seconds, 0)):
                answer = await self._llm.run(
                    step="rewrite",
                    models=[self._settings.writer_model, self._settings.fallback_model],
                    system=REWRITE,
                    user=listed,
                    schema=Rewrites,
                    run_id=run_id,
                )
                texts = {item.claim: item.text.strip() for item in answer.output.rewrites}
                pairs = [
                    (claim, claim.model_copy(update={"text": texts[number]}))
                    for number, claim in enumerate(failed, start=1)
                    if texts.get(number)
                ]
                say("Checking the new version" if one else "Checking the new versions")
                second = await self._judge.check([new for _, new in pairs], run_id)
        except (LlmError, TimeoutError) as error:
            logger.warning("claims were not corrected: %s", type(error).__name__)
            return {}
        return {
            id(old): new
            for (old, _), new in zip(pairs, second, strict=True)
            if new.status == ClaimStatus.SUPPORTED
        }

    async def _calls_left(self, run_id: uuid.UUID) -> int:
        return self._settings.max_llm_calls - await self._runs.llm_calls_used(run_id)
