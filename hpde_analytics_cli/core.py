"""
Public library API for HPDE Analytics.

This is the supported way for an application (such as the HPDE Analytics desktop GUI) to
use the package without the command line. Everything else in the package is an
implementation detail that may change between releases; the names in ``__all__`` here
are what we keep stable.

Typical use::

    from hpde_analytics_cli import core

    if core.credential_status().active_source is None:
        core.save_credentials(key, secret)

    oauth = core.connect()
    if not oauth.has_valid_tokens():
        core.sign_in(oauth, progress=on_progress)

    events = core.list_events(oauth, organization_id)
    export = core.export_event(oauth, event_id, output_dir, organization_id, name="TT1")
    report_path = core.create_tt_report(export.export_dir)

Nothing here prints, exits, or prompts. Human-readable detail is logged under the
``hpde_analytics_cli`` logger (silent unless you attach a handler); long operations also
report structured :class:`Progress` events to an optional callback.

Errors to expect:

- :class:`AuthenticationError`: no saved sign-in, or MSR rejected it. Run :func:`sign_in`.
- :class:`ExportError`: the export finished without data the report needs. The export
  folder and its ``export_summary.json`` still exist and say why.
- :class:`APIError`: MSR returned an error for a single request.
- ``ValueError`` from :func:`connect`: no consumer credentials are configured.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from hpde_analytics_cli.api.client import APIError, create_client_from_oauth
from hpde_analytics_cli.auth.credentials import CredentialManager, CredentialStatus
from hpde_analytics_cli.auth.oauth import (
    DEFAULT_CALLBACK_PORT,
    AuthenticationError,
    MSROAuth,
    create_oauth_from_env,
)
from hpde_analytics_cli.progress import Progress, ProgressCallback, emit
from hpde_analytics_cli.utils.data_export import DataExporter, ExportError
from hpde_analytics_cli.utils.excel_writer import write_excel
from hpde_analytics_cli.utils.report_generator import ReportGenerator
from hpde_analytics_cli.utils.report_table import ReportTable

__all__ = [
    "DEFAULT_CALLBACK_PORT",
    "APIError",
    "AuthenticationError",
    "CredentialStatus",
    "ExportError",
    "ExportResult",
    "MSROAuth",
    "Progress",
    "ProgressCallback",
    "ReportTable",
    "build_tt_report",
    "connect",
    "create_tt_report",
    "credential_status",
    "export_event",
    "list_events",
    "save_credentials",
    "sign_in",
    "write_excel",
]

PathLike = Union[str, Path]


@dataclass(frozen=True)
class ExportResult:
    """Where an export was written."""

    #: The timestamped export folder; pass it to :func:`build_tt_report`.
    export_dir: Path
    #: File key (e.g. ``"entrylist_csv"``, ``"summary"``) to path, for every file written.
    files: Dict[str, str]


# --- Credentials and sign-in ---------------------------------------------------------


def credential_status() -> CredentialStatus:
    """Which consumer-credential sources are available and configured."""
    return CredentialManager().status()


def save_credentials(consumer_key: str, consumer_secret: str) -> bool:
    """
    Store MSR consumer credentials in the system keyring.

    Shared with the CLI: credentials saved here are the ones ``--configure`` writes.

    Returns:
        False if the keyring is unavailable or refused the write (the reason is logged).
    """
    return CredentialManager().store_credentials(consumer_key.strip(), consumer_secret.strip())


def connect(callback_port: Optional[int] = None) -> MSROAuth:
    """
    Create the MSR OAuth handler from stored credentials, loading any saved sign-in.

    Args:
        callback_port: Local port for the sign-in callback; defaults to
            ``MSR_CALLBACK_PORT`` or :data:`DEFAULT_CALLBACK_PORT`.

    Raises:
        ValueError: if no consumer credentials are configured.
    """
    return create_oauth_from_env(callback_port=callback_port)


def sign_in(
    oauth: MSROAuth,
    progress: Optional[ProgressCallback] = None,
    open_browser: bool = True,
) -> Dict[str, Any]:
    """
    Sign in to MSR in the browser, or confirm a saved sign-in still works.

    Blocks until the user approves access in the browser. The ``"authorize"`` progress
    event carries the authorization URL in ``data["url"]``, so it can be shown as a link
    if the browser does not open.

    Returns:
        The user's MSR profile.

    Raises:
        OSError: if the local callback port is already in use.
    """
    return oauth.run_auth_flow(auto_open_browser=open_browser, progress=progress)


# --- Events and exports --------------------------------------------------------------


def list_events(oauth: MSROAuth, organization_id: str) -> List[Dict[str, Any]]:
    """
    The organization's events from its MSR calendar.

    Returns:
        MSR's event records, unmodified, in the order MSR returns them.

    Raises:
        AuthenticationError: if there is no saved sign-in.
        APIError: if MSR returns an error.
    """
    client = create_client_from_oauth(oauth, organization_id=organization_id)
    calendar = client.get_organization_calendar()
    return list(calendar.get("events", []))


def export_event(
    oauth: MSROAuth,
    event_id: str,
    output_dir: PathLike,
    organization_id: Optional[str] = None,
    name: Optional[str] = None,
    progress: Optional[ProgressCallback] = None,
) -> ExportResult:
    """
    Download one event's data from MSR into a new timestamped folder under ``output_dir``.

    Args:
        name: Prefix for the folder name (default ``"export"``).
        organization_id: Defaults to the first organization on the user's profile.
        progress: Receives ``"export"`` stage events, ending at fraction 1.0 on success.

    Raises:
        AuthenticationError: if there is no saved sign-in, or MSR rejects it.
        ExportError: if data the report requires could not be downloaded.
    """
    oauth.validate_connection()
    client = create_client_from_oauth(oauth, organization_id=organization_id)
    exporter = DataExporter(output_dir=str(output_dir), name=name)
    files = exporter.export_all_data(client, event_id, verbose=True, progress=progress)
    return ExportResult(export_dir=Path(files["summary"]).parent, files=files)


# --- Reports -------------------------------------------------------------------------


def build_tt_report(export_dir: PathLike) -> ReportTable:
    """Build the Time Trials report rows from an export folder, without writing a file."""
    return ReportGenerator(str(export_dir)).build_tt_report()


def create_tt_report(
    export_dir: PathLike,
    output_path: Optional[PathLike] = None,
    progress: Optional[ProgressCallback] = None,
) -> Path:
    """
    Build the Time Trials report and save it as an Excel workbook.

    Args:
        output_path: Defaults to a timestamped ``tt_report_*.xlsx`` in ``export_dir``.
        progress: Receives ``"report"`` stage events, ending at fraction 1.0.

    Returns:
        The path of the written workbook.
    """
    generator = ReportGenerator(str(export_dir))
    emit(progress, "report", "Building the report", 0.0)
    table = generator.build_tt_report()
    emit(progress, "report", f"Saving {len(table.rows)} drivers to Excel", 0.5)
    path = write_excel(table, str(output_path or generator.default_report_path()))
    emit(progress, "report", "Report saved", 1.0)
    return Path(path)
