"""
HPDE Analytics CLI: MotorsportsReg API integration for HPDE and Time Trials programs.

Entry point for the application.
"""

import argparse
import getpass
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from dotenv import load_dotenv

from hpde_analytics_cli import __version__, paths
from hpde_analytics_cli.api.client import create_client_from_oauth
from hpde_analytics_cli.auth.credentials import CredentialManager, CredentialStatus
from hpde_analytics_cli.auth.oauth import MSROAuth, create_oauth_from_env
from hpde_analytics_cli.integrations.email_populator import EmailPopulator, NameMatcher
from hpde_analytics_cli.integrations.google_sheets import GoogleSheetsClient
from hpde_analytics_cli.progress import Progress
from hpde_analytics_cli.utils.data_export import DataExporter
from hpde_analytics_cli.utils.field_discovery import run_field_discovery
from hpde_analytics_cli.utils.report_generator import generate_report

ERR_NO_VALID_TOKENS = "Error: No valid tokens found. Run with --auth first."


class _CurrentStdoutHandler(logging.StreamHandler):
    """
    Write log records to whatever ``sys.stdout`` is at the time of each record.

    A plain StreamHandler binds the stream once. Resolving it per record keeps output
    going to the right place when stdout is swapped later, as pytest's capsys does.
    """

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    @property  # type: ignore[override]
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, value) -> None:
        pass


def configure_logging(verbose: bool = False) -> None:
    """
    Print the package's log messages to stdout, as plain lines.

    The library modules log instead of printing; this makes the CLI show the same text
    they used to print. Idempotent, so calling main() repeatedly (as tests do) does not
    stack handlers.
    """
    package_logger = logging.getLogger("hpde_analytics_cli")
    package_logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    if not any(isinstance(h, _CurrentStdoutHandler) for h in package_logger.handlers):
        handler = _CurrentStdoutHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        package_logger.addHandler(handler)
    # The CLI is the application here: don't also hand records to any root handler.
    package_logger.propagate = False


def print_profile(profile: Dict[str, Any]) -> None:
    """Print user profile information in a formatted way."""
    print("\n" + "-" * 40)
    print("User Profile")
    print("-" * 40)

    if "firstName" in profile or "lastName" in profile:
        name = f"{profile.get('firstName', '')} {profile.get('lastName', '')}".strip()
        print(f"  Name: {name}")

    if "email" in profile:
        print(f"  Email: {profile['email']}")

    if "id" in profile:
        print(f"  Profile ID: {profile['id']}")

    orgs = profile.get("organizations", [])
    if orgs:
        print(f"\n  Organizations ({len(orgs)}):")
        for org in orgs:
            org_name = org.get("name", "Unknown")
            org_id = org.get("id", "N/A")
            print(f"    - {org_name} (ID: {org_id})")
    else:
        print("\n  No organizations found")

    print("-" * 40)


def show_authorization_url(event: Progress) -> None:
    """Print the sign-in URL so it can be copied if the browser does not open."""
    if event.stage == "authorize" and "url" in event.data:
        print(f"\nAuthorization URL:\n\n  {event.data['url']}\n")


def run_authentication(oauth: MSROAuth, verbose: bool = False) -> Dict[str, Any]:
    """Run the authentication flow and return profile data."""
    profile = oauth.run_auth_flow(progress=show_authorization_url)

    if verbose:
        print("\nFull profile response:")
        print(json.dumps(profile, indent=2))

    print_profile(profile)
    return profile


def fetch_api_data(
    client: Any, event_id: Optional[str] = None, verbose: bool = False
) -> Dict[str, Any]:
    """Fetch data from all API endpoints."""
    print("\n" + "=" * 60)
    print("Fetching API Data")
    print("=" * 60)

    results = client.get_all_endpoint_data(event_id=event_id)

    if verbose:
        print("\n" + "-" * 40)
        print("Raw API Responses")
        print("-" * 40)
        for endpoint, data in results.items():
            print(f"\n[{endpoint}]")
            print(json.dumps(data, indent=2, default=str)[:2000])
            if len(json.dumps(data, default=str)) > 2000:
                print("... (truncated)")

    return results


def handle_discover(oauth, args) -> None:
    """Handle field discovery command."""
    print("Running field discovery...")
    if not oauth.has_valid_tokens():
        print(ERR_NO_VALID_TOKENS)
        sys.exit(1)

    profile = oauth.validate_connection()
    print_profile(profile)

    client = create_client_from_oauth(oauth, organization_id=args.org_id)
    api_data = fetch_api_data(client, event_id=args.event_id, verbose=args.verbose)

    output_path = Path(args.output)
    run_field_discovery(api_data, output_path=str(output_path))


def handle_report(args) -> None:
    """Handle report generation command."""
    print("Generating Time Trials report...")

    if not args.export_dir:
        print("Error: --export-dir is required for report generation.")
        print("Usage: python -m src.main --report --export-dir <EXPORT_DIR>")
        sys.exit(1)

    export_dir = Path(args.export_dir)
    if not export_dir.exists():
        print(f"Error: Export directory not found: {export_dir}")
        sys.exit(1)

    print("\n" + "=" * 60)
    print("Generating Report")
    print("=" * 60)

    report_output = args.report_file
    if not report_output and args.name:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_output = str(export_dir / f"{args.name}_{timestamp}.xlsx")

    report_path = generate_report(
        export_dir=str(export_dir),
        output_path=report_output,
        verbose=True,
    )

    print("\n" + "=" * 60)
    print("Report Complete")
    print("=" * 60)
    print(f"\nReport saved to: {report_path}")


def handle_export(oauth, args) -> None:
    """Handle data export command."""
    print("Exporting event data...")
    if not oauth.has_valid_tokens():
        print(ERR_NO_VALID_TOKENS)
        sys.exit(1)

    if not args.event_id:
        print("Error: --event-id is required for export.")
        print("Usage: python -m src.main --export --event-id <EVENT_ID>")
        sys.exit(1)

    profile = oauth.validate_connection()
    print_profile(profile)

    client = create_client_from_oauth(oauth, organization_id=args.org_id)

    print("\n" + "=" * 60)
    print("Exporting Data")
    print("=" * 60)

    if args.output_dir:
        output_dir = Path(args.output_dir)
    else:
        output_dir = paths.default_output_dir()

    exporter = DataExporter(output_dir=str(output_dir), name=args.name)
    exported_files = exporter.export_all_data(
        client,
        event_id=args.event_id,
        verbose=True,
    )

    print("\n" + "=" * 60)
    print("Export Complete")
    print("=" * 60)
    if args.name:
        folder_name = f"{args.name}_{exporter.export_timestamp}"
    else:
        folder_name = f"export_{exporter.export_timestamp}"
    print(f"\nFiles exported to: {output_dir / folder_name}")
    print("\nExported files:")
    for file_name, path in exported_files.items():
        print(f"  - {file_name}: {path}")


def handle_populate_emails(args) -> None:
    """
    Handle the --populate-emails command.

    Takes no OAuth handler: the --export-dir path reads local CSVs only, so credentials
    are resolved lazily on the --event-id path, which is the only one that calls the API.
    """
    print("\n" + "=" * 60)
    print("Populating Student Emails")
    print("=" * 60)

    if not args.sheet_id:
        print("Error: --sheet-id is required for --populate-emails.")
        sys.exit(1)

    sa_key_path = args.service_account_key or os.environ.get("GOOGLE_SERVICE_ACCOUNT_KEY")
    if not sa_key_path:
        print(
            "Error: Google service account key required. "
            "Use --service-account-key or set GOOGLE_SERVICE_ACCOUNT_KEY in .env."
        )
        sys.exit(1)
    sa_key_path = os.path.expanduser(sa_key_path)

    populator = EmailPopulator(verbose=args.verbose)

    # Load MSR data from export directory or fresh API call
    if args.export_dir:
        print(f"\n  Loading data from export directory: {args.export_dir}")
        entrylist, attendees = populator.load_msr_data_from_export(args.export_dir)
    elif args.event_id:
        print("\n  Fetching data from MSR API...")
        oauth = create_oauth_from_env()
        if not oauth.has_valid_tokens():
            print(ERR_NO_VALID_TOKENS)
            sys.exit(1)
        oauth.validate_connection()
        client = create_client_from_oauth(oauth, organization_id=args.org_id)
        entrylist, attendees = populator.load_msr_data_from_api(client, args.event_id)
    else:
        print("Error: Either --export-dir or --event-id is required for --populate-emails.")
        sys.exit(1)

    # Build name -> email lookup filtered by run group
    group_filter = args.group_filter
    print(f"\n  Run group filter: '{group_filter}'")
    email_lookup = NameMatcher.build_email_lookup(entrylist, attendees, group_filter)
    print(f"  Found {len(email_lookup)} student(s) with emails in MSR data")

    if not email_lookup:
        print(f"\n  Warning: No students found matching group filter '{group_filter}'.")
        print("  Check --group-filter against your event's run group names.")
        return

    # Dry run: show matches without writing
    if args.dry_run:
        print("\n  [DRY RUN] Matching preview (no changes written to Sheet):")
        for name, email in sorted(email_lookup.items()):
            print(f"    {name} -> {email}")
        return

    # Connect to Google Sheets and populate emails
    sheets_client = GoogleSheetsClient(sa_key_path)
    results = populator.populate_emails(
        sheets_client=sheets_client,
        sheet_id=args.sheet_id,
        worksheet_name=args.worksheet,
        name_column=args.name_column,
        email_column=args.email_column,
        email_lookup=email_lookup,
    )

    print("\n" + "=" * 60)
    print("Results")
    print("=" * 60)
    print(f"  Total data rows:    {results['total_rows']}")
    print(f"  Emails populated:   {results['matched']}")
    print(f"  Already had email:  {results['already_filled']}")
    print(f"  Skipped (no name):  {results['skipped']}")
    print(f"  Unmatched names:    {len(results['unmatched'])}")

    if results["unmatched"]:
        print("\n  Unmatched names (require manual lookup):")
        for item in results["unmatched"]:
            print(f"    Row {item['row']}: {item['name']}")


def handle_auth(oauth, args) -> None:
    """Handle authentication-only command."""
    print("Running authentication flow...")
    run_authentication(oauth, verbose=args.verbose)


def handle_full_flow(oauth, args) -> None:
    """Handle full flow (auth + discovery)."""
    print("Running full flow (authentication + field discovery)...")
    run_authentication(oauth, verbose=args.verbose)

    client = create_client_from_oauth(oauth, organization_id=args.org_id)
    api_data = fetch_api_data(client, event_id=args.event_id, verbose=args.verbose)

    output_path = Path(args.output)
    run_field_discovery(api_data, output_path=str(output_path))


def load_environment(verbose: bool = False) -> None:
    """
    Load environment variables from .env files.

    Loads the project .env (searched upward from the working directory) before the
    per-user one. load_dotenv leaves already-set keys alone, so the project file wins and
    the user file fills in whatever it omits.
    """
    for env_path in paths.find_env_files():
        load_dotenv(env_path)
        if verbose:
            print(f"Loaded environment from {env_path}")


def configure_credentials_interactive(manager: CredentialManager) -> bool:
    """
    Interactively configure credentials via command line prompts.

    Returns:
        True if configuration successful
    """
    print("\n" + "=" * 60)
    print("HPDE Analytics - Credential Configuration")
    print("=" * 60)

    if not manager.keyring_available():
        print("\nWarning: System keyring is not available.")
        print("Credentials will need to be set via environment variables.")
        print("\nTo use environment variables, add to your .env file:")
        print("  MSR_CONSUMER_KEY=your_key_here")
        print("  MSR_CONSUMER_SECRET=your_secret_here")
        return False

    print("\nThis will store your MotorsportsReg OAuth credentials securely")
    print("in your system's credential manager (Keychain/Credential Locker).")

    # Check for existing credentials
    if manager.has_stored_credentials():
        print("\nExisting credentials found in keyring.")
        response = input("Do you want to replace them? (y/N): ").strip().lower()
        if response != "y":
            print("Configuration cancelled.")
            return False

    print("\nEnter your MotorsportsReg OAuth credentials:")
    print("(These are provided by MotorsportsReg for API access)")
    print()

    consumer_key = input("Consumer Key: ").strip()
    if not consumer_key:
        print("Error: Consumer key cannot be empty.")
        return False

    # Hidden input for the secret
    consumer_secret = getpass.getpass("Consumer Secret: ").strip()
    if not consumer_secret:
        print("Error: Consumer secret cannot be empty.")
        return False

    if manager.store_credentials(consumer_key, consumer_secret):
        print("\n[OK] Credentials stored securely in system keyring.")
        print("     You can now run the application without environment variables.")
        return True

    print("\n[ERROR] Failed to store credentials.")
    return False


def show_credential_status(status: CredentialStatus) -> None:
    """Display current credential configuration status."""
    print("\n" + "=" * 60)
    print("Credential Status")
    print("=" * 60)

    print(f"\nSystem keyring available: {'Yes' if status.keyring_available else 'No'}")
    print(f"Credentials in keyring: {'Yes' if status.in_keyring else 'No'}")
    print(f"Credentials in environment: {'Yes' if status.in_environment else 'No'}")

    if status.active_source == "keyring":
        print("\n[Active] Using credentials from system keyring")
    elif status.active_source == "environment":
        print("\n[Active] Using credentials from environment variables")
    else:
        print("\n[Warning] No credentials configured")
        print("          Run with --configure to set up credentials")

    print()


def handle_credential_commands(args) -> bool:
    """Handle credential management commands. Returns True if handled."""
    credential_manager = CredentialManager()

    if args.configure:
        success = configure_credentials_interactive(credential_manager)
        sys.exit(0 if success else 1)

    if args.credential_status:
        show_credential_status(credential_manager.status())
        sys.exit(0)

    return False


def create_parser() -> argparse.ArgumentParser:
    """Create and configure the argument parser."""
    parser = argparse.ArgumentParser(
        prog="hpde-analytics-cli",
        description=(
            "HPDE Analytics - MotorsportsReg API integration for HPDE and Time Trials programs"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  hpde-analytics-cli --configure      # Set up API credentials securely
  hpde-analytics-cli --auth           # Authentication only
  hpde-analytics-cli --export         # Export all data (JSON + CSV)
  hpde-analytics-cli --report         # Generate TT report from exported data
  hpde-analytics-cli --verbose        # Enable verbose output
        """,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
        help="Show the installed version and exit",
    )
    parser.add_argument(
        "--configure",
        action="store_true",
        help="Configure API credentials (stores securely in system keyring)",
    )
    parser.add_argument(
        "--credential-status",
        action="store_true",
        help="Show current credential configuration status",
    )
    parser.add_argument(
        "--auth",
        action="store_true",
        help="Run authentication flow only",
    )
    parser.add_argument(
        "--discover",
        action="store_true",
        help="Run field discovery only (requires existing auth)",
    )
    parser.add_argument(
        "--export",
        action="store_true",
        help="Export all event data to JSON and CSV files",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Generate Time Trials report from exported data (requires --export-dir)",
    )
    parser.add_argument(
        "--export-dir",
        type=str,
        help="Directory containing exported CSV files (for --report and --populate-emails)",
    )
    parser.add_argument(
        "--report-file",
        type=str,
        help="Output path for the report file (for --report, default: saves to export-dir)",
    )
    parser.add_argument(
        "--event-id",
        type=str,
        help="Specific event ID to query for field discovery",
    )
    parser.add_argument(
        "--org-id",
        type=str,
        help="Organization ID to use for API requests (overrides default)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="output/field_inventory.json",
        help="Output file for field inventory (default: output/field_inventory.json)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        help="Directory for export output files (default: output/ in project dir)",
    )
    parser.add_argument(
        "--name",
        type=str,
        help="Custom name for export folder or report file (e.g., 'HPDE_TT_1_2025')",
    )
    parser.add_argument(
        "--populate-emails",
        action="store_true",
        help="Populate student emails in a Google Sheet from MSR Novice run group data",
    )
    parser.add_argument(
        "--sheet-id",
        type=str,
        help="Google Sheet ID (from the sheet URL) for --populate-emails",
    )
    parser.add_argument(
        "--worksheet",
        type=str,
        help="Worksheet/tab name in the Google Sheet (default: first sheet)",
    )
    parser.add_argument(
        "--name-column",
        type=str,
        default="name",
        help="Column header or letter for student names (default: 'name')",
    )
    parser.add_argument(
        "--email-column",
        type=str,
        default="email",
        help="Column header or letter for email addresses (default: 'email')",
    )
    parser.add_argument(
        "--group-filter",
        type=str,
        default="novice",
        help="Run group substring filter for student lookup (default: 'novice')",
    )
    parser.add_argument(
        "--service-account-key",
        type=str,
        help="Path to Google service account JSON key file "
        "(default: GOOGLE_SERVICE_ACCOUNT_KEY env var)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview email matches without writing to the Sheet",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose output",
    )

    return parser


def main():
    """Main entry point."""
    parser = create_parser()
    args = parser.parse_args()

    configure_logging(verbose=args.verbose)
    load_environment(verbose=args.verbose)
    handle_credential_commands(args)

    try:
        # Build the OAuth handler only in the branches that reach the network.
        # --report is pure local file processing, and --populate-emails is too on its
        # --export-dir path, so neither may require MSR credentials to exist.
        if args.auth:
            handle_auth(create_oauth_from_env(), args)
        elif args.discover:
            handle_discover(create_oauth_from_env(), args)
        elif args.report:
            handle_report(args)
        elif args.export:
            handle_export(create_oauth_from_env(), args)
        elif args.populate_emails:
            handle_populate_emails(args)
        else:
            handle_full_flow(create_oauth_from_env(), args)

        print("\nDone!")

    except ValueError as e:
        print(f"Configuration error: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n\nOperation cancelled by user")
        sys.exit(130)
    except Exception as e:
        print(f"Error: {e}")
        if args.verbose:
            import traceback

            traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
