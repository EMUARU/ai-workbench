import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_workbench.doctor.system import CmdResult
from ai_workbench.router import usage
from ai_workbench.router.policy import can_auto_dispatch
from ai_workbench.secretary.cli import refresh_usage, run
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.sources import budget_notice


class Fake:
    def now(self):
        return datetime(2027, 1, 2, 12, tzinfo=UTC)

    def run(self, cmd, timeout):
        if "status" in cmd:
            return CmdResult(
                0,
                json.dumps(
                    {
                        "usage": {
                            "providers": [
                                {
                                    "provider": "openai",
                                    "windows": [
                                        {"label": "5h", "usedPercent": 10},
                                        {"label": "Week", "usedPercent": 20},
                                    ],
                                }
                            ]
                        }
                    }
                ),
            )
        return CmdResult(1, err="credential_rejected")


class Rules(unittest.TestCase):
    def test_controlled_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            q = root / "quota.csv"
            spend = root / "spend.csv"
            fixed = {"ChatGPT Plus": 20, "Claude Pro": 20}
            cfg = SecretaryConfig(
                quota_ledger=str(q),
                state_dir=str(root),
                github_enabled=False,
                budget_notice_usd=48,
                monthly_fixed=fixed,
            )
            for _ in range(2):
                usage.ensure_monthly_fixed(spend, "2027-01", fixed)
            self.assertEqual(len(usage._rows(spend)), 2)
            self.assertEqual(usage.spend_summary(usage._rows(spend), "2027-01")[0], 40)
            usage.record_spend(spend, "2027-01", "test variable", "other", 9)
            alerts = budget_notice(Fake(), cfg, Fake().now())
            self.assertEqual(len(alerts), 1)
            self.assertEqual(
                alerts[0].fingerprint, budget_notice(Fake(), cfg, Fake().now())[0].fingerprint
            )
            now = Fake().now()
            self.assertFalse(can_auto_dispatch(1))
            self.assertFalse(
                can_auto_dispatch(
                    1, read_at=now - timedelta(hours=2), now=now, refreshed_for_dispatch=True
                )
            )
            self.assertTrue(can_auto_dispatch(1, read_at=now, now=now, refreshed_for_dispatch=True))
            refresh_usage(Fake(), cfg)
            failures = [x for x in usage._rows(q) if x["used_pct"] == "unverified"]
            self.assertEqual({x["provider"] for x in failures}, {"claude", "muse"})
            rc, out = run(["usage"], Fake(), cfg)
            self.assertEqual(rc, 0)
            events = [
                json.loads(x)
                for x in q.with_name("task-events.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual([x["phase"] for x in events], ["start", "end"])
            self.assertEqual(events[0]["task_id"], events[1]["task_id"])


if __name__ == "__main__":
    unittest.main()
