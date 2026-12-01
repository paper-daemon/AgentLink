from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from demo import (
    ActionAttempt,
    ActionReceipt,
    AttemptBoundary,
    AttemptDecision,
    ReceiptState,
    RecoveryDecision,
    decide_attempt,
    decide_recovery,
    simulate_interrupted_effect,
)


class RecoveryDecisionTests(unittest.TestCase):
    def test_completed_is_not_replayed(self):
        receipt = ActionReceipt("send-summary", ReceiptState.COMPLETED)
        self.assertEqual(
            decide_recovery(receipt),
            RecoveryDecision.SKIP_ALREADY_COMPLETED,
        )

    def test_not_started_can_retry(self):
        receipt = ActionReceipt("write-report", ReceiptState.NOT_STARTED)
        self.assertEqual(decide_recovery(receipt), RecoveryDecision.RETRY)

    def test_uncertain_requires_reconciliation(self):
        receipt = ActionReceipt("external-update", ReceiptState.UNCERTAIN)
        self.assertEqual(
            decide_recovery(receipt),
            RecoveryDecision.RECONCILE_MANUALLY,
        )

    def test_every_receipt_state_maps_to_expected_recovery_decision(self):
        cases = {
            ReceiptState.COMPLETED: RecoveryDecision.SKIP_ALREADY_COMPLETED,
            ReceiptState.NOT_STARTED: RecoveryDecision.RETRY,
            ReceiptState.UNCERTAIN: RecoveryDecision.RECONCILE_MANUALLY,
        }
        self.assertEqual(set(cases), set(ReceiptState))

        for state, expected in cases.items():
            with self.subTest(state=state):
                receipt = ActionReceipt(f"action-{state.value}", state)
                self.assertEqual(decide_recovery(receipt), expected)


class AttemptDecisionTests(unittest.TestCase):
    def test_clear_boundary_can_execute(self):
        attempt = ActionAttempt("publish-note")
        self.assertEqual(decide_attempt(attempt), AttemptDecision.EXECUTE)

    def test_positive_auth_gate_stops_without_guessing_credentials(self):
        attempt = ActionAttempt(
            "publish-social",
            boundary=AttemptBoundary.POSITIVE_AUTH_GATE,
        )
        self.assertEqual(decide_attempt(attempt), AttemptDecision.STOP_FOR_AUTH)

    def test_cooldown_defers_external_side_effect(self):
        attempt = ActionAttempt(
            "publish-again",
            boundary=AttemptBoundary.COOLDOWN,
        )
        self.assertEqual(decide_attempt(attempt), AttemptDecision.DEFER_COOLDOWN)

    def test_completed_effect_wins_over_every_boundary(self):
        for boundary in AttemptBoundary:
            with self.subTest(boundary=boundary):
                attempt = ActionAttempt(
                    "send-summary",
                    boundary=boundary,
                    effect_already_recorded=True,
                )
                self.assertEqual(
                    decide_attempt(attempt),
                    AttemptDecision.SKIP_ALREADY_COMPLETED,
                )


class InterruptedEffectRecoveryTests(unittest.TestCase):
    def test_interrupted_at_ambiguous_boundary_requires_reconciliation(self):
        receipt, decision = simulate_interrupted_effect("payment-webhook", interrupted_at_boundary=True)
        self.assertEqual(receipt.state, ReceiptState.UNCERTAIN)
        self.assertEqual(decision, RecoveryDecision.RECONCILE_MANUALLY)

    def test_interrupted_before_dispatch_permits_retry(self):
        receipt, decision = simulate_interrupted_effect("payment-webhook", interrupted_at_boundary=False)
        self.assertEqual(receipt.state, ReceiptState.NOT_STARTED)
        self.assertEqual(decision, RecoveryDecision.RETRY)


class CliSmokeTests(unittest.TestCase):
    """Subprocess smoke tests for the standalone receipt-replay-simulator CLI.

    Note: This local simulation verifies the demo's state-to-decision output
    only; it does not prove actual external API delivery, network idempotency,
    or downstream side-effect state in production.
    """

    def test_demo_entrypoint_prints_expected_recovery_outcomes(self):
        demo_path = Path(__file__).resolve().parent / "demo.py"
        result = subprocess.run(
            [sys.executable, str(demo_path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        out = result.stdout
        self.assertIn("receipt=completed", out)
        self.assertIn("decision=skip_already_completed", out)
        self.assertIn("receipt=not_started", out)
        self.assertIn("decision=retry", out)
        self.assertIn("receipt=uncertain", out)
        self.assertIn("decision=reconcile_manually", out)
        self.assertIn("context=interrupted_after_boundary", out)


if __name__ == "__main__":
    unittest.main()
