"""Execute a policy decision through an action adapter.

Non-contact actions (NO_ACTION / REVIEW / PAUSE_AND_ESCALATE) need no
adapter. Contact actions go through the configured adapter, which by
default only logs — the returned outcome states honestly whether anything
was actually sent.
"""
from app.schemas.action import Action
from app.schemas.policyresult import PolicyResult
from app.services.action_adapters import ActionContext, ActionOutcome, get_adapter

_ADAPTER_METHODS = {
    Action.SEND_PAYMENT_LINK: "create_payment_link",
    Action.SEND_PAYMENT_REMINDER: "send_payment_reminder",
    Action.SCHEDULE_PAYMENT_REMINDER: "schedule_payment_reminder",
    Action.UPDATE_PAYMENT_METHOD: "request_payment_method_update",
    Action.SEND_FAILURE_EXPLANATION: "send_failure_explanation",
    Action.RETRY_PAYMENT: "retry_payment",
}

_NO_ADAPTER_OUTCOMES = {
    Action.NO_ACTION: "No action required.",
    Action.REVIEW: "Payment requires review.",
    Action.PAUSE_AND_ESCALATE: "Payment recovery paused and escalated.",
}


def execute_action_outcome(
    policy_result: PolicyResult,
    context: ActionContext | None = None,
    adapter=None,
) -> ActionOutcome:
    action = policy_result.action
    if action in _NO_ADAPTER_OUTCOMES:
        return ActionOutcome(
            status="no_op",
            detail=_NO_ADAPTER_OUTCOMES[action],
            provider="none",
        )
    method_name = _ADAPTER_METHODS[action]
    chosen_adapter = adapter if adapter is not None else get_adapter()
    return getattr(chosen_adapter, method_name)(context or ActionContext())


def execute_action(
    policy_result: PolicyResult,
    context: ActionContext | None = None,
    adapter=None,
) -> str:
    """Backward-compatible string result (the outcome detail)."""
    return execute_action_outcome(policy_result, context=context, adapter=adapter).detail
