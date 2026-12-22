"""
Tests for progress reporting.
"""

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from hpde_analytics_cli.auth.oauth import MSROAuth
from hpde_analytics_cli.main import show_authorization_url
from hpde_analytics_cli.progress import Progress, emit


class TestEmit:
    def test_no_callback_is_a_no_op(self):
        emit(None, "export", "nothing listens")

    def test_builds_progress(self):
        events = []

        emit(events.append, "authorize", "Approve access", 0.4, url="https://example.test")

        assert events == [
            Progress("authorize", "Approve access", 0.4, {"url": "https://example.test"})
        ]


class TestAuthFlowProgress:
    def _oauth(self, tmp_path):
        return MSROAuth("key", "secret", token_file=str(tmp_path / "token.json"))

    def test_saved_tokens_validated(self, tmp_path):
        oauth = self._oauth(tmp_path)
        oauth.access_token, oauth.access_token_secret = "t", "s"
        events = []

        with patch.object(MSROAuth, "validate_connection", return_value={"id": "p1"}):
            profile = oauth.run_auth_flow(auto_open_browser=False, progress=events.append)

        assert profile == {"id": "p1"}
        assert [e.stage for e in events] == ["validate", "signed_in"]

    def test_fresh_sign_in_reports_each_step(self, tmp_path):
        oauth = self._oauth(tmp_path)
        events = []

        patches = [
            patch.object(MSROAuth, "_start_callback_server", return_value=MagicMock()),
            patch.object(MSROAuth, "get_request_token"),
            patch.object(
                MSROAuth, "get_authorization_url", return_value="https://msr.test/authorize"
            ),
            patch.object(MSROAuth, "_wait_for_callback", return_value="verifier"),
            patch.object(MSROAuth, "get_access_token"),
            patch.object(MSROAuth, "validate_connection", return_value={"id": "p1"}),
        ]
        # ExitStack rather than a parenthesized with-statement: CI still runs Python 3.9.
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            oauth.run_auth_flow(auto_open_browser=False, progress=events.append)

        assert [e.stage for e in events] == [
            "request_token",
            "authorize",
            "access_token",
            "validate",
            "signed_in",
        ]
        authorize = events[1]
        assert authorize.data["url"] == "https://msr.test/authorize"
        assert events[-1].fraction == 1.0

    def test_authorization_url_is_never_logged(self, tmp_path, caplog):
        """The URL carries the request token; it may only travel in the progress event."""
        import logging

        caplog.set_level(logging.DEBUG, logger="hpde_analytics_cli")
        oauth = self._oauth(tmp_path)
        url = "https://msr.test/authorize?oauth_token=REQTOKEN"
        patches = [
            patch.object(MSROAuth, "_start_callback_server", return_value=MagicMock()),
            patch.object(MSROAuth, "get_request_token"),
            patch.object(MSROAuth, "get_authorization_url", return_value=url),
            patch.object(MSROAuth, "_wait_for_callback", return_value="verifier"),
            patch.object(MSROAuth, "get_access_token"),
            patch.object(MSROAuth, "validate_connection", return_value={"id": "p1"}),
        ]
        with ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            oauth.run_auth_flow(auto_open_browser=False)

        assert "REQTOKEN" not in caplog.text


class TestCliShowsAuthorizationUrl:
    def test_prints_url_for_authorize_step(self, capsys):
        show_authorization_url(Progress("authorize", "Approve", 0.4, {"url": "https://x.test"}))

        assert capsys.readouterr().out == "\nAuthorization URL:\n\n  https://x.test\n\n"

    def test_ignores_other_steps(self, capsys):
        show_authorization_url(Progress("validate", "Checking", 0.9))

        assert capsys.readouterr().out == ""
