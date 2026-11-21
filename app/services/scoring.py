# PLACEHOLDER HEURISTIC. These numbers are hand-picked, not learned from data.
# Replace with something validated against real outcomes before claiming anything.
BASE_SCORE_BY_REASON = {
    "TEMPORARY_FAILURE": 95,
    "INSUFFICIENT_FUNDS": 90,
    "CARD_EXPIRED": 60,
}
DEFAULT_BASE_SCORE = 50
PENALTY_PER_PRIOR_FAILURE = 5


def compute_recovery_score(failure_reason: str, prior_failures: int) -> float:
    base = BASE_SCORE_BY_REASON.get(failure_reason, DEFAULT_BASE_SCORE)
    score = base - PENALTY_PER_PRIOR_FAILURE * prior_failures
    return max(0, min(100, score))
