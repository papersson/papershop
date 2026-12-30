"""Verify the hidden Share exercise observes attempts independently of visible rows."""
import sys
import unittest
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI / "skills/ui/scripts"))
import check_ui


class InviteProbeTests(unittest.TestCase):
    def test_rejection_retry_and_hidden_duplicate(self):
        chrome = check_ui.find_chrome()
        if not chrome:
            self.skipTest(check_ui.NO_BROWSER)
        with check_ui.browser_session(chrome) as cdp:
            cdp.call("Page.enable")
            cdp.call("Page.addScriptToEvaluateOnNewDocument", {
                "source": (UI / "evals/invites.js").read_text(encoding="utf-8"),
            })
            check_ui.navigate(cdp, "data:text/html,<title>Test</title>")
            result = cdp.call("Runtime.evaluate", {
                "expression": """
                  (async () => {
                    const email = 'alex@example.net', role = 'editor'
                    const members = new Set()
                    const send = () => sendInvite({email, role}).then(() => members.add(email))
                    const probe = window.inviteProbe
                    const first = send()
                    probe.expect(email, role, 'pending')
                    probe.reject(0)
                    await first.catch(() => {})
                    if (members.size) throw Error('Granted on failure')
                    probe.expect(email, role, 'rejected')
                    const retry = send()
                    probe.expect(email, role, 'rejected', 'pending')
                    probe.resolve(1)
                    await retry
                    probe.expect(email, role, 'rejected', 'granted')
                    const duplicate = send()
                    probe.resolve(2)
                    await duplicate
                    const fails = fn => { try { fn(); return false } catch { return true } }
                    return {
                      members: members.size, attempts: probe.calls.length,
                      duplicate: fails(() => probe.expect(email, role, 'rejected', 'granted')),
                      wrongRole: fails(() => probe.expect(email, 'viewer', 'rejected', 'granted', 'granted')),
                      doubleSettlement: fails(() => probe.reject(1))
                    }
                  })()
                """,
                "awaitPromise": True, "returnByValue": True,
            })
            self.assertNotIn("exceptionDetails", result)
            self.assertEqual(result["result"]["value"], {
                "members": 1, "attempts": 3, "duplicate": True, "wrongRole": True, "doubleSettlement": True,
            })


if __name__ == "__main__":
    unittest.main()
