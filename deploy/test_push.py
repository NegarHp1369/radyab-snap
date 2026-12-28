import io
import subprocess
import unittest
from unittest.mock import patch

import dispatch
import verify

SHA = "a" * 40


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.claims = {
            "repository": "NegarHp1369/radyab-snap",
            "repository_id": "1512361674",
            "repository_owner_id": "67575780",
            "event_name": "workflow_run",
            "ref": "refs/heads/main",
            "workflow_ref": "NegarHp1369/radyab-snap/.github/workflows/cd.yml@refs/heads/main",
            "sha": SHA,
            "workflow_sha": SHA,
        }

    def test_exact_workflow_can_request_only_its_own_sha(self):
        self.assertEqual(verify.authorize(self.claims), SHA)

    def test_each_identity_constraint_is_required(self):
        for key in self.claims:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    verify.authorize({**self.claims, key: "b" * 40})
                with self.assertRaises(ValueError):
                    verify.authorize({k: v for k, v in self.claims.items() if k != key})

    def test_no_token_or_wrong_method_fails_closed(self):
        for request in [
            b"GET /deploy HTTP/1.1\r\nAuthorization: Bearer abc\r\n\r\n",
            b"POST /deploy HTTP/1.1\r\n\r\n",
            b"POST /deploy HTTP/1.1\r\nAuthorization: Basic abc\r\n\r\n",
        ]:
            with self.assertRaises(ValueError):
                verify.read_token(io.BytesIO(request))


class DispatchTests(unittest.TestCase):
    @patch("dispatch.respond")
    @patch("dispatch.subprocess.run")
    def test_only_verified_sha_reaches_systemd(self, run, respond):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, (SHA + "\n").encode()),
            subprocess.CompletedProcess([], 0),
        ]
        dispatch.main()
        self.assertEqual(run.call_args_list[0].kwargs["user"], "nobody")
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["/usr/bin/systemctl", "start", f"radyab-release@{SHA}.service"],
        )
        respond.assert_called_once_with("200 OK", SHA.encode())

    @patch("dispatch.respond")
    @patch("dispatch.subprocess.run")
    def test_untrusted_or_invalid_input_never_starts_a_unit(self, run, respond):
        for code, output in [(1, (SHA + "\n").encode()), (0, b"other.service\n")]:
            run.reset_mock()
            run.return_value = subprocess.CompletedProcess([], code, output)
            dispatch.main()
            self.assertEqual(run.call_count, 1)
            self.assertEqual(respond.call_args.args[0], "403 Forbidden")

    @patch("dispatch.respond")
    @patch("dispatch.subprocess.run")
    def test_failed_release_fails_the_request(self, run, respond):
        run.side_effect = [
            subprocess.CompletedProcess([], 0, (SHA + "\n").encode()),
            subprocess.CompletedProcess([], 1),
        ]
        dispatch.main()
        self.assertEqual(respond.call_args.args[0], "502 Bad Gateway")
