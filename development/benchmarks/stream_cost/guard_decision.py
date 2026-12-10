from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from enum import StrEnum

from client_query_cache._types import NonNegativeFloat, PositiveFloat

MATERIAL_SLOWDOWN = 1.10
BLOCK_PAIRS = 15
MINIMUM_BLOCK_SECONDS = 0.005


class Decision(StrEnum):
    WITHIN_BOUNDARY = "within_boundary"
    REGRESSION = "regression"
    INCONCLUSIVE = "inconclusive"
    MEASUREMENT_ERROR = "measurement_error"


@dataclass(frozen=True, slots=True)
class CaseDecision:
    decision: Decision
    base_median_seconds: NonNegativeFloat
    head_median_seconds: NonNegativeFloat
    median_ratio: PositiveFloat
    lower_ratio: NonNegativeFloat
    upper_ratio: PositiveFloat
    reason: str


def evaluate_case(base: tuple[float, ...], head: tuple[float, ...]) -> CaseDecision:
    if len(base) != BLOCK_PAIRS or len(head) != BLOCK_PAIRS:
        message = f"expected {BLOCK_PAIRS} paired blocks"
        raise ValueError(message)
    for side, blocks in (("base", base), ("head", head)):
        for index, value in enumerate(blocks, start=1):
            if not math.isfinite(value) or value < MINIMUM_BLOCK_SECONDS:
                message = (
                    f"invalid or too-short {side} block {index}: {value!r} seconds; "
                    f"minimum {MINIMUM_BLOCK_SECONDS} seconds"
                )
                raise ValueError(message)
    ratios = tuple(
        proposed / baseline for baseline, proposed in zip(base, head, strict=True)
    )
    median_ratio = statistics.median(ratios)
    deviation = statistics.median(abs(value - median_ratio) for value in ratios)
    standard_error = 1.4826 * deviation / math.sqrt(len(ratios))
    allowance = 3 * standard_error
    lower = max(0.0, median_ratio - allowance)
    upper = median_ratio + allowance
    boundary = f"{MATERIAL_SLOWDOWN - 1:.0%}"
    if lower > MATERIAL_SLOWDOWN:
        decision = Decision.REGRESSION
        reason = f"stable slowdown exceeds the {boundary} boundary"
    elif upper <= MATERIAL_SLOWDOWN:
        decision = Decision.WITHIN_BOUNDARY
        reason = f"upper stability bound stays within the {boundary} boundary"
    else:
        decision = Decision.INCONCLUSIVE
        reason = f"variation overlaps the {boundary} boundary"
    return CaseDecision(
        decision=decision,
        base_median_seconds=statistics.median(base),
        head_median_seconds=statistics.median(head),
        median_ratio=median_ratio,
        lower_ratio=lower,
        upper_ratio=upper,
        reason=reason,
    )
