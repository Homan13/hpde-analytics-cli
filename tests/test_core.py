"""
Tests for the public library API in hpde_analytics_cli.core.
"""

import csv
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from hpde_analytics_cli import core
from hpde_analytics_cli.auth.oauth import AuthenticationError, MSROAuth


def _client():
    client = MagicMock()
    client.organization_id = "org-1"
    client.get_me.return_value = {"firstName": "Test"}
    client.get_organization_calendar.return_value = {
        "events": [{"id": "ev-1", "name": "TT 1"}, {"id": "ev-2", "name": "TT 2"}]
    }
    client.get_event_entrylist.return_value = {
        "assignments": [
            {
                "firstName": "Ann",
                "lastName": "Lee",
                "group": "Time Trials",
                "segment": "Saturday TT",
                "class": "Max 1",
            }
        ]
    }
    client.get_event_attendees.return_value = {
        "attendees": [{"firstName": "Ann", "lastName": "Lee", "email": "ann@example.test"}]
    }
    client.get_event_assignments.return_value = {"assignments": []}
    return client


class TestPublicSurface:
    def test_all_names_exist(self):
        for name in core.__all__:
            assert hasattr(core, name), name

    def test_core_never_prints(self, tmp_path, capsys):
        """Library calls are silent on stdout; the CLI is what prints."""
        oauth = MagicMock()
        with patch.object(core, "create_client_from_oauth", return_value=_client()):
            export = core.export_event(oauth, "ev-1", tmp_path)
        core.create_tt_report(export.export_dir)

        assert capsys.readouterr().out == ""


class TestCredentials:
    @patch.object(core.CredentialManager, "store_credentials", return_value=True)
    def test_save_credentials_strips(self, mock_store):
        assert core.save_credentials(" key ", " secret\n") is True
        mock_store.assert_called_once_with("key", "secret")

    def test_connect_passes_callback_port(self):
        os.environ["MSR_CONSUMER_KEY"] = "k"
        os.environ["MSR_CONSUMER_SECRET"] = "s"
        with patch.object(core.CredentialManager, "keyring_available", return_value=False):
            oauth = core.connect(callback_port=9123)

        assert oauth.callback_port == 9123
        assert oauth.callback_url == "http://localhost:9123/callback"


class TestListEvents:
    def test_returns_calendar_events(self):
        with patch.object(core, "create_client_from_oauth", return_value=_client()) as factory:
            events = core.list_events(MagicMock(), "org-1")

        assert [e["id"] for e in events] == ["ev-1", "ev-2"]
        assert factory.call_args.kwargs["organization_id"] == "org-1"


class TestExportAndReport:
    def test_export_then_report(self, tmp_path):
        oauth = MagicMock()
        export_events, report_events = [], []

        with patch.object(core, "create_client_from_oauth", return_value=_client()):
            export = core.export_event(
                oauth, "ev-1", tmp_path, "org-1", name="TT1", progress=export_events.append
            )

        oauth.validate_connection.assert_called_once()
        assert export.export_dir.parent == tmp_path
        assert export.export_dir.name.startswith("TT1_")
        assert (export.export_dir / "entrylist.csv").exists()
        assert export_events[-1].fraction == 1.0

        table = core.build_tt_report(export.export_dir)
        assert [row[:2] for row in table.rows] == [("Ann", "Lee")]

        report_path = core.create_tt_report(
            export.export_dir, tmp_path / "report.xlsx", progress=report_events.append
        )
        assert report_path == tmp_path / "report.xlsx"
        assert report_path.exists()
        assert [e.fraction for e in report_events] == [0.0, 0.5, 1.0]

    def test_export_requires_sign_in(self, tmp_path):
        oauth = MSROAuth("k", "s", token_file=str(tmp_path / "token.json"))

        with pytest.raises(AuthenticationError):
            core.export_event(oauth, "ev-1", tmp_path)

    def test_rejected_sign_in_raises_authentication_error(self, tmp_path):
        """A 401 from MSR clears the saved token and asks for a new sign-in."""
        token_file = tmp_path / "token.json"
        token_file.write_text('{"access_token": "t", "access_token_secret": "s"}')
        oauth = MSROAuth("k", "s", token_file=str(token_file))
        session = MagicMock()
        session.get.return_value.status_code = 401

        with patch.object(MSROAuth, "get_oauth_session", return_value=session):
            with pytest.raises(AuthenticationError):
                core.export_event(oauth, "ev-1", tmp_path)

        assert not token_file.exists()
        assert not oauth.has_valid_tokens()

    def test_default_report_path_is_in_export_dir(self, tmp_path):
        export_dir = tmp_path / "export"
        export_dir.mkdir()
        for name, header in (("entrylist.csv", ["firstName"]), ("attendees.csv", ["email"])):
            with open(export_dir / name, "w", newline="") as f:
                csv.writer(f).writerow(header)

        report_path = core.create_tt_report(export_dir)

        assert report_path.parent == Path(export_dir)
        assert report_path.name.startswith("tt_report_")
