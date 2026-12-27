import subprocess
import unittest
from unittest.mock import call, patch

import release

SHA = "a" * 40


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.run = {
            "event": "push",
            "head_branch": "main",
            "head_sha": SHA,
            "status": "completed",
            "conclusion": "success",
        }

    def test_only_successful_main_push_can_deploy(self):
        self.assertTrue(release.eligible(self.run, SHA))
        for key, value in {
            "event": "pull_request",
            "head_branch": "feat/unreviewed",
            "head_sha": "b" * 40,
            "status": "in_progress",
            "conclusion": "failure",
        }.items():
            with self.subTest(key=key):
                self.assertFalse(release.eligible({**self.run, key: value}, SHA))

    @patch("release.api")
    def test_an_older_success_cannot_override_a_newer_failure(self, api):
        api.return_value = {"workflow_runs": [{**self.run, "conclusion": "failure"}, self.run]}
        self.assertFalse(release.passed(SHA))

    @patch("release.api", return_value={"workflow_runs": []})
    def test_no_run_cannot_deploy(self, api):
        self.assertFalse(release.passed(SHA))

    def test_malformed_sha_is_refused(self):
        with self.assertRaises(ValueError):
            release.validate("main:latest")

    @patch("release.activate")
    @patch("release.build")
    @patch("release.passed", return_value=True)
    @patch("release.main_head", side_effect=[SHA, "b" * 40])
    @patch("release.CURRENT")
    def test_change_during_build_does_not_activate(self, current, head, passed, build, activate):
        current.exists.return_value = False
        release.main()
        build.assert_called_once_with(SHA)
        activate.assert_not_called()

    @patch("release.activate")
    @patch("release.build")
    @patch("release.passed", return_value=True)
    @patch("release.main_head", return_value=SHA)
    @patch("release.CURRENT")
    def test_failed_health_reactivates_previous_image(self, current, head, passed, build, activate):
        previous = "c" * 40
        current.read_text.return_value = previous
        activate.side_effect = [subprocess.CalledProcessError(1, "docker"), None]
        with self.assertRaises(subprocess.CalledProcessError):
            release.main()
        self.assertEqual(activate.call_args_list, [call(SHA), call(previous)])
        current.write_text.assert_not_called()
