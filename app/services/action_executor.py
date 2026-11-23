from app.schemas.action import Action
from app.schemas.policyresult import PolicyResult

# Still stubs: nothing is actually sent yet.
RESULTS = {
    Action.SEND_PAYMENT_LINK: "https://payment.example.com/pay/123",
    Action.SEND_PAYMENT_REMINDER: "Payment reminder sent.",
    Action.SCHEDULE_PAYMENT_REMINDER: "Payment reminder scheduled.",
    Action.UPDATE_PAYMENT_METHOD: "Payment method update requested.",
    Action.SEND_FAILURE_EXPLANATION: "Payment failure explanation sent.",
    Action.NO_ACTION: "No action required.",
    Action.REVIEW: "Payment requires review.",
    Action.PAUSE_AND_ESCALATE: "Payment recovery paused and escalated.",
    Action.RETRY_PAYMENT: "Payment retry scheduled (stub).",
}


def execute_action(policy_result: PolicyResult) -> str:
    return RESULTS[policy_result.action]
