"""
Data Export Module

Exports raw API data to various formats for review.
"""

import csv
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Set

from hpde_analytics_cli.progress import ProgressCallback, emit

logger = logging.getLogger(__name__)

#: Endpoints the report cannot be generated without. ``report_generator`` reads
#: entrylist.csv and attendees.csv by hardcoded filename, so an export missing either
#: one only fails later, as a FileNotFoundError at a distance. assignments is absent from
#: this set deliberately: ``_build_tire_lookup`` checks for the file and degrades to a
#: blank tire brand, so a failure there costs one column rather than the whole report.
REQUIRED_ENDPOINTS = ("raw_entrylist", "raw_attendees")

#: Human-readable names for the endpoints, in fetch order, for progress messages.
_ENDPOINT_LABELS = {
    "raw_profile": "your profile",
    "raw_calendar": "the organization calendar",
    "raw_entrylist": "the entry list",
    "raw_attendees": "attendees",
    "raw_assignments": "assignments",
}
#: Progress steps: one per endpoint, then the filtered copies and summary.
_EXPORT_STEPS = len(_ENDPOINT_LABELS) + 1


class ExportError(Exception):
    """Raised when an export completes without data the report requires."""


class DataExporter:
    """Exports MSR API data to files for review."""

    def __init__(self, output_dir: str = "output", name: Optional[str] = None):
        """
        Initialize the data exporter.

        Args:
            output_dir: Base directory for output files
            name: Optional custom name for the export folder
        """
        self.output_dir = output_dir
        self.export_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.custom_name = name
        #: endpoint name -> error text, for endpoints that failed during this export
        self.failures: Dict[str, str] = {}
        #: Progress callback for the export in flight; set by export_all_data.
        self._progress: Optional[ProgressCallback] = None

    def _ensure_dir(self, path: str) -> None:
        """Ensure directory exists."""
        os.makedirs(path, exist_ok=True)

    def _flatten_dict(self, d: Dict, parent_key: str = "", sep: str = ".") -> Dict:
        """
        Flatten a nested dictionary.

        Args:
            d: Dictionary to flatten
            parent_key: Key prefix for nested items
            sep: Separator between keys

        Returns:
            Flattened dictionary
        """
        items: List[tuple] = []
        for k, v in d.items():
            new_key = f"{parent_key}{sep}{k}" if parent_key else k
            if isinstance(v, dict):
                items.extend(self._flatten_dict(v, new_key, sep).items())
            elif isinstance(v, list):
                # For lists, store as JSON string to preserve data
                items.append((new_key, json.dumps(v) if v else ""))
            else:
                items.append((new_key, v))
        return dict(items)

    def export_json(self, data: Any, filename: str, include_timestamp: bool = True) -> str:
        """
        Export data to JSON file.

        Args:
            data: Data to export
            filename: Base filename (without extension)
            include_timestamp: Whether to include timestamp in filename

        Returns:
            Path to exported file
        """
        self._ensure_dir(self.output_dir)

        if include_timestamp:
            filepath = os.path.join(self.output_dir, f"{filename}_{self.export_timestamp}.json")
        else:
            filepath = os.path.join(self.output_dir, f"{filename}.json")

        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)

        return filepath

    def export_csv(self, data: List[Dict], filename: str, include_timestamp: bool = True) -> str:
        """
        Export list of dictionaries to CSV file.

        Args:
            data: List of dictionaries to export
            filename: Base filename (without extension)
            include_timestamp: Whether to include timestamp in filename

        Returns:
            Path to exported file
        """
        self._ensure_dir(self.output_dir)

        if include_timestamp:
            filepath = os.path.join(self.output_dir, f"{filename}_{self.export_timestamp}.csv")
        else:
            filepath = os.path.join(self.output_dir, f"{filename}.csv")

        if not data:
            # Create empty file with note
            with open(filepath, "w", encoding="utf-8") as f:
                f.write("# No data available\n")
            return filepath

        # Flatten all records
        flat_data = [self._flatten_dict(record) for record in data]

        # Collect all unique keys
        all_keys: Set[str] = set()
        for record in flat_data:
            all_keys.update(record.keys())
        fieldnames = sorted(all_keys)

        with open(filepath, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(flat_data)

        return filepath

    def _log_export_success(self, json_filepath: str, items: Optional[List] = None) -> None:
        """
        Log successful export with optional item count.

        Args:
            json_filepath: Path to the JSON file
            items: Optional list of items for count display
        """
        if items:
            logger.info(f"    [OK] {json_filepath} ({len(items)} items)")
        else:
            logger.info(f"    [OK] {json_filepath}")

    def _export_csv_if_needed(
        self,
        data: Dict[str, Any],
        extract_list_key: str,
        endpoint_name: str,
        base_filename: str,
        exported_files: Dict[str, str],
    ) -> Optional[List]:
        """
        Export CSV file if list data is available.

        Args:
            data: Response data
            extract_list_key: Key to extract list data from
            endpoint_name: Name for the exported file key
            base_filename: Base name for output files
            exported_files: Dict to store file paths

        Returns:
            List of items if available, None otherwise
        """
        items = data.get(extract_list_key, [])
        if items:
            csv_key = f"{endpoint_name}_csv"
            exported_files[csv_key] = self.export_csv(items, base_filename, include_timestamp=False)
        return items if items else None

    def _export_endpoint_data(
        self,
        endpoint_name: str,
        fetch_func,
        base_filename: str,
        exported_files: Dict[str, str],
        verbose: bool,
        extract_list_key: Optional[str] = None,
    ) -> Any:
        """
        Export data from a single endpoint (JSON and optionally CSV).

        Args:
            endpoint_name: Name for the exported file key
            fetch_func: Function to call to fetch the data
            base_filename: Base name for output files
            exported_files: Dict to store file paths
            verbose: Print progress messages
            extract_list_key: Optional key to extract list data for CSV export

        Returns:
            The fetched data, or None if error occurred
        """
        if verbose:
            logger.info(f"  Exporting {endpoint_name}...")

        if endpoint_name in _ENDPOINT_LABELS:
            step = list(_ENDPOINT_LABELS).index(endpoint_name)
            emit(
                self._progress,
                "export",
                f"Downloading {_ENDPOINT_LABELS[endpoint_name]}",
                step / _EXPORT_STEPS,
            )

        try:
            data = fetch_func()
            json_key = f"{endpoint_name}"
            exported_files[json_key] = self.export_json(
                data, base_filename, include_timestamp=False
            )

            # Export CSV if list data is available
            items = None
            if extract_list_key:
                items = self._export_csv_if_needed(
                    data, extract_list_key, endpoint_name, base_filename, exported_files
                )

            if verbose:
                self._log_export_success(exported_files[json_key], items)

            return data
        except Exception as e:
            # Record the failure so export_all_data can report it and fail the run if
            # this endpoint was required. Printed unconditionally: an endpoint that did
            # not export is not a progress message.
            self.failures[endpoint_name] = str(e)
            logger.error(f"    [ERROR] {endpoint_name}: {e}")
            return None

    def _fetch_raw_data(
        self, client, event_id: str, exported_files: Dict[str, str], verbose: bool
    ) -> Dict[str, Any]:
        """Fetch and export raw data from all endpoints."""
        raw_data = {}

        # 1. Export user profile
        data = self._export_endpoint_data(
            "raw_profile",
            client.get_me,
            "profile_full",
            exported_files,
            verbose,
        )
        if data:
            raw_data["me"] = data

        # 2. Export organization calendar
        data = self._export_endpoint_data(
            "raw_calendar",
            client.get_organization_calendar,
            "calendar_full",
            exported_files,
            verbose,
            extract_list_key="events",
        )
        if data:
            raw_data["calendar"] = data

        # 3. Export entry list
        data = self._export_endpoint_data(
            "raw_entrylist",
            lambda: client.get_event_entrylist(event_id),
            "entrylist_full",
            exported_files,
            verbose,
            extract_list_key="assignments",
        )
        if data:
            raw_data["entrylist"] = data

        # 4. Export attendees
        data = self._export_endpoint_data(
            "raw_attendees",
            lambda: client.get_event_attendees(event_id),
            "attendees_full",
            exported_files,
            verbose,
            extract_list_key="attendees",
        )
        if data:
            raw_data["attendees"] = data

        # 5. Export assignments
        data = self._export_endpoint_data(
            "raw_assignments",
            lambda: client.get_event_assignments(event_id),
            "assignments_full",
            exported_files,
            verbose,
            extract_list_key="assignments",
        )
        if data:
            raw_data["assignments"] = data

        return raw_data

    def _export_single_filtered_endpoint(
        self,
        raw_data: Dict[str, Any],
        raw_key: str,
        export_key: str,
        base_filename: str,
        list_key: Optional[str],
        exported_files: Dict[str, str],
        verbose: bool,
    ) -> None:
        """Export a single filtered endpoint."""
        if raw_key not in raw_data:
            return

        if verbose:
            logger.info(f"  Exporting {export_key}...")

        exported_files[export_key] = self.export_json(
            raw_data[raw_key], base_filename, include_timestamp=False
        )

        if list_key:
            items = raw_data[raw_key].get(list_key, [])
            if items:
                exported_files[f"{export_key}_csv"] = self.export_csv(
                    items, base_filename, include_timestamp=False
                )
                if verbose:
                    logger.info(f"    [OK] {exported_files[export_key]} ({len(items)} items)")
            else:
                if verbose:
                    logger.info(f"    [OK] {exported_files[export_key]}")
        else:
            if verbose:
                logger.info(f"    [OK] {exported_files[export_key]}")

    def _export_filtered_data(
        self, raw_data: Dict[str, Any], exported_files: Dict[str, str], verbose: bool
    ) -> None:
        """Export filtered/curated data for Time Trials use."""
        endpoints = [
            ("me", "profile", "profile", None),
            ("calendar", "calendar", "calendar_events", "events"),
            ("entrylist", "entrylist", "entrylist", "assignments"),
            ("attendees", "attendees", "attendees", "attendees"),
            ("assignments", "assignments", "assignments", "assignments"),
        ]

        for raw_key, export_key, base_filename, list_key in endpoints:
            self._export_single_filtered_endpoint(
                raw_data, raw_key, export_key, base_filename, list_key, exported_files, verbose
            )

    def export_all_data(
        self,
        client,
        event_id: str,
        verbose: bool = False,
        progress: Optional[ProgressCallback] = None,
    ) -> Dict[str, str]:
        """
        Export all available data for an event.

        Creates two sets of exports:
        1. Full raw data (raw_data/ subfolder) - complete API responses for reference
        2. Filtered data (main folder) - curated exports for Time Trials use

        Args:
            client: MSRClient instance
            event_id: Event ID to export data for
            verbose: Log progress messages at INFO (errors are logged regardless)
            progress: Optional callback, called with stage ``"export"`` as each step starts

        Returns:
            Dictionary mapping endpoint names to exported file paths. The export folder
            itself is ``exported_files["summary"]``'s parent directory.

        Raises:
            ExportError: if an endpoint the report requires failed. The folder and its
                ``export_summary.json`` are still written, recording why.
        """
        exported_files: Dict[str, str] = {}
        self._progress = progress

        # Setup directories
        if self.custom_name:
            folder_name = f"{self.custom_name}_{self.export_timestamp}"
        else:
            folder_name = f"export_{self.export_timestamp}"
        export_subdir = os.path.join(self.output_dir, folder_name)
        raw_data_subdir = os.path.join(export_subdir, "raw_data")
        self._ensure_dir(export_subdir)
        self._ensure_dir(raw_data_subdir)

        original_output_dir = self.output_dir

        try:
            # Phase 1: Fetch and export raw data
            if verbose:
                logger.info("\n  --- Exporting Full Raw Data (raw_data/) ---")
            self.output_dir = raw_data_subdir
            raw_data = self._fetch_raw_data(client, event_id, exported_files, verbose)

            # Phase 2: Export filtered data
            emit(progress, "export", "Saving the export", (_EXPORT_STEPS - 1) / _EXPORT_STEPS)
            if verbose:
                logger.info("\n  --- Exporting Filtered Data (Time Trials) ---")
            self.output_dir = export_subdir
            self._export_filtered_data(raw_data, exported_files, verbose)

            # Create summary file
            if verbose:
                logger.info("  Creating export summary...")
            missing_required = sorted(set(REQUIRED_ENDPOINTS) & self.failures.keys())
            summary = {
                "export_timestamp": self.export_timestamp,
                "event_id": event_id,
                "organization_id": client.organization_id,
                "files_exported": list(exported_files.keys()),
                "export_directory": export_subdir,
                "raw_data_directory": raw_data_subdir,
                "failed_endpoints": dict(self.failures),
                "missing_required_endpoints": missing_required,
            }
            exported_files["summary"] = self.export_json(
                summary, "export_summary", include_timestamp=False
            )
            if verbose:
                logger.info(f"    [OK] {exported_files['summary']}")

        finally:
            self.output_dir = original_output_dir
            self._progress = None

        # The summary is written first, so a failed export still leaves a record on disk
        # explaining why. Raising here is what stops "Export Complete" from being printed
        # over an export the report cannot consume.
        if missing_required:
            raise ExportError(
                "Export is missing data the report requires: "
                + ", ".join(missing_required)
                + ". Details in "
                + exported_files["summary"]
            )

        emit(progress, "export", "Export complete", 1.0)
        return exported_files
