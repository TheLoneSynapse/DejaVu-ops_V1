"""Example 5: Credential-free durable feedback persistence across client restarts."""

import tempfile

from dejavu_ops import DejaVuClient

with tempfile.TemporaryDirectory() as state_dir:
    c1 = DejaVuClient(state_dir=state_dir)
    c1.register_incident({
        "incident_id": "inc-fb-1",
        "title": "Pool timeout during rollout",
        "service": "checkout-api",
        "environment": "prod",
        "symptoms": ["pool timeout"],
        "error_signatures": ["pool_timeout"],
        "provenance": {"source_system": "example", "is_synthetic": True},
    })
    entry, _ = c1.submit_feedback(
        incident_id="inc-fb-1",
        actor_id="alice",
        service="checkout-api",
        environment="prod",
        vote="useful",
        action_outcome="succeeded",
    )

    # New client instance simulating process restart
    c2 = DejaVuClient(state_dir=state_dir)
    delta, count = c2.feedback.adjustment_for("inc-fb-1", "checkout-api", "prod")
    print(f"After restart: votes={count}, net_adjustment={delta:+.2f}")

    # Reversal requires explicit admin authorization
    c2.revert_feedback(entry.feedback_id, admin_authorized=True)
    c3 = DejaVuClient(state_dir=state_dir)
    print("After revert + restart:", c3.feedback.adjustment_for("inc-fb-1", "checkout-api", "prod"))
