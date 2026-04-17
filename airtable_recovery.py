#!/usr/bin/env python3
"""
Airtable Recovery Toolkit

Features:
- Backup all tables in a base to local JSON files
- Delete all records from selected tables
- Restore records from backup files

Requirements:
    pip install requests python-dotenv

Environment variables:
    AIRTABLE_TOKEN=your_personal_access_token
    AIRTABLE_BASE_ID=appXXXXXXXXXXXXXX

Usage examples:
    python airtable_recovery.py backup --out ./airtable_backup
    python airtable_recovery.py list-tables
    python airtable_recovery.py cleanup --tables Users Orders Logs
    python airtable_recovery.py cleanup --all-tables
    python airtable_recovery.py update-partial --tables "Brief Sections"
    python airtable_recovery.py restore --backup-dir ./airtable_backup
    python airtable_recovery.py restore --backup-dir ./airtable_backup --tables Users Orders
"""

import argparse
import json
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from dotenv import load_dotenv

load_dotenv()

AIRTABLE_TOKEN: Optional[str] = None
AIRTABLE_BASE_ID: Optional[str] = None
BASE_URL: Optional[str] = None
DATA_URL: Optional[str] = None
SESSION: Optional[requests.Session] = None


def init_client() -> None:
    global AIRTABLE_TOKEN, AIRTABLE_BASE_ID, BASE_URL, DATA_URL, SESSION

    AIRTABLE_TOKEN = os.getenv("AIRTABLE_TOKEN")
    AIRTABLE_BASE_ID = os.getenv("AIRTABLE_BASE_ID")

    if not AIRTABLE_TOKEN or not AIRTABLE_BASE_ID:
        raise SystemExit("Missing AIRTABLE_TOKEN or AIRTABLE_BASE_ID environment variables.")

    BASE_URL = f"https://api.airtable.com/v0/meta/bases/{AIRTABLE_BASE_ID}/tables"
    DATA_URL = f"https://api.airtable.com/v0/{AIRTABLE_BASE_ID}"
    headers = {
        "Authorization": f"Bearer {AIRTABLE_TOKEN}",
        "Content-Type": "application/json",
    }

    SESSION = requests.Session()
    SESSION.headers.update(headers)


def sanitize_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", name).strip("_")


def request_with_retry(method: str, url: str, **kwargs: Any) -> requests.Response:
    if SESSION is None:
        raise RuntimeError("Airtable client not initialized.")

    max_attempts = 6
    backoff = 1.5

    for attempt in range(1, max_attempts + 1):
        response = SESSION.request(method, url, timeout=60, **kwargs)

        if response.status_code in (429, 500, 502, 503, 504):
            if attempt == max_attempts:
                response.raise_for_status()
            sleep_seconds = backoff**attempt
            time.sleep(min(sleep_seconds, 20))
            continue

        response.raise_for_status()
        return response

    raise RuntimeError("Unexpected retry failure")


def list_tables() -> List[Dict[str, Any]]:
    if BASE_URL is None:
        raise RuntimeError("Airtable URLs not initialized.")

    response = request_with_retry("GET", BASE_URL)
    data = response.json()
    return data.get("tables", [])


def get_table_meta_by_name(table_name: str) -> Optional[Dict[str, Any]]:
    normalized = table_name.strip().lower()
    for table in list_tables():
        if table.get("name", "").strip().lower() == normalized:
            return table
    return None


def get_writable_field_names(table_name: str) -> set[str]:
    table_meta = get_table_meta_by_name(table_name)
    if not table_meta:
        return set()

    read_only_types = {
        "autoNumber",
        "button",
        "count",
        "createdBy",
        "createdTime",
        "externalSyncSource",
        "formula",
        "lastModifiedBy",
        "lastModifiedTime",
        "lookup",
        "multipleLookupValues",
        "rollup",
    }

    writable: set[str] = set()
    for field in table_meta.get("fields", []):
        name = field.get("name")
        field_type = field.get("type")
        if not name:
            continue
        if field_type in read_only_types:
            continue
        writable.add(name)
    return writable


def get_table_field_types(table_name: str) -> Dict[str, str]:
    table_meta = get_table_meta_by_name(table_name)
    if not table_meta:
        return {}

    return {
        field.get("name"): field.get("type", "")
        for field in table_meta.get("fields", [])
        if field.get("name")
    }


def get_table_names() -> List[str]:
    return [table["name"] for table in list_tables()]


def fetch_all_records(table_name: str) -> List[Dict[str, Any]]:
    if DATA_URL is None:
        raise RuntimeError("Airtable URLs not initialized.")

    records: List[Dict[str, Any]] = []
    offset: Optional[str] = None

    while True:
        params: Dict[str, Any] = {"pageSize": 100}
        if offset:
            params["offset"] = offset

        url = f"{DATA_URL}/{requests.utils.quote(table_name, safe='')}"
        response = request_with_retry("GET", url, params=params)
        data = response.json()

        records.extend(data.get("records", []))
        offset = data.get("offset")

        if not offset:
            break

    return records


def backup_all_tables(output_dir: str) -> None:
    if AIRTABLE_BASE_ID is None:
        raise RuntimeError("Airtable base id not initialized.")

    tables = list_tables()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = Path(output_dir) / timestamp
    output_path.mkdir(parents=True, exist_ok=True)

    manifest: Dict[str, Any] = {
        "base_id": AIRTABLE_BASE_ID,
        "created_at_epoch": int(time.time()),
        "tables": [],
    }

    for table in tables:
        table_name = table["name"]
        safe_name = sanitize_filename(table_name)
        print(f"Backing up table: {table_name}")

        records = fetch_all_records(table_name)

        payload = {
            "table": table_name,
            "table_id": table.get("id"),
            "fields_meta": table.get("fields", []),
            "views_meta": table.get("views", []),
            "record_count": len(records),
            "records": records,
        }

        table_file = output_path / f"{safe_name}.json"
        with table_file.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)

        manifest["tables"].append(
            {
                "table": table_name,
                "table_id": table.get("id"),
                "file": table_file.name,
                "record_count": len(records),
            }
        )

    manifest_file = output_path / "_manifest.json"
    with manifest_file.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)

    print(f"\nBackup complete: {output_path.resolve()}")


def chunked(items: List[Any], size: int) -> List[List[Any]]:
    return [items[index : index + size] for index in range(0, len(items), size)]


def delete_records(table_name: str, record_ids: List[str]) -> None:
    if DATA_URL is None:
        raise RuntimeError("Airtable URLs not initialized.")

    if not record_ids:
        return

    url = f"{DATA_URL}/{requests.utils.quote(table_name, safe='')}"
    for batch in chunked(record_ids, 10):
        params = [("records[]", record_id) for record_id in batch]
        request_with_retry("DELETE", url, params=params)
        print(f"Deleted {len(batch)} records from {table_name}")
        time.sleep(0.2)


def cleanup_table(table_name: str) -> None:
    print(f"Cleaning table: {table_name}")
    records = fetch_all_records(table_name)
    record_ids = [record["id"] for record in records]

    if not record_ids:
        print(f"Table {table_name} is already empty")
        return

    delete_records(table_name, record_ids)
    print(f"Finished cleaning table: {table_name}")


def create_records(table_name: str, fields_list: List[Dict[str, Any]]) -> None:
    if DATA_URL is None:
        raise RuntimeError("Airtable URLs not initialized.")

    if not fields_list:
        return

    url = f"{DATA_URL}/{requests.utils.quote(table_name, safe='')}"
    for batch in chunked(fields_list, 10):
        payload = {"records": [{"fields": fields} for fields in batch], "typecast": True}
        request_with_retry("POST", url, json=payload)
        print(f"Restored {len(batch)} records into {table_name}")
        time.sleep(0.2)


def update_records(table_name: str, records: List[Dict[str, Any]]) -> None:
    if DATA_URL is None:
        raise RuntimeError("Airtable URLs not initialized.")

    if not records:
        return

    url = f"{DATA_URL}/{requests.utils.quote(table_name, safe='')}"
    for batch in chunked(records, 10):
        payload = {"records": batch, "typecast": True}
        request_with_retry("PATCH", url, json=payload)
        print(f"Updated {len(batch)} records in {table_name}")
        time.sleep(0.2)


def truncate_middle(text: str, remove_ratio: float = 0.6) -> str:
    if not text:
        return text

    remove_len = max(1, int(len(text) * remove_ratio))
    if remove_len >= len(text):
        return text[:1]

    start = (len(text) - remove_len) // 2
    end = start + remove_len
    return text[:start] + text[end:]


def swap_letters_at_random_positions(text: str, swaps: int = 5) -> str:
    chars = list(text)
    letter_indexes = [index for index, char in enumerate(chars) if char.isalpha()]
    max_swaps = min(swaps, len(letter_indexes) // 2)
    if max_swaps <= 0:
        return text

    chosen = random.sample(letter_indexes, k=max_swaps * 2)
    for index in range(0, len(chosen), 2):
        first = chosen[index]
        second = chosen[index + 1]
        chars[first], chars[second] = chars[second], chars[first]
    return "".join(chars)


def remove_random_positions(text: str, count: int) -> str:
    if not text or count <= 0:
        return text

    remove_count = min(count, len(text))
    indexes = set(random.sample(range(len(text)), k=remove_count))
    return "".join(char for idx, char in enumerate(text) if idx not in indexes)


def remove_random_items(items: List[str], min_remove: int, max_remove: int) -> List[str]:
    if not items:
        return items

    upper = min(max_remove, len(items))
    lower = min(min_remove, upper)
    if upper <= 0:
        return items

    remove_count = random.randint(lower, upper)
    indexes = set(random.sample(range(len(items)), k=remove_count))
    return [item for idx, item in enumerate(items) if idx not in indexes]


def remove_random_middle_chunk(text: str) -> str:
    if not text:
        return text

    text_len = len(text)
    if text_len <= 1:
        return text

    one_third = max(1, text_len // 3)
    half = max(1, text_len // 2)
    two_thirds = max(1, (text_len * 2) // 3)

    lower = random.randint(1, one_third)
    upper = random.randint(min(half, text_len), min(two_thirds, text_len))
    chunk_len = min(text_len - 1, random.randint(min(lower, upper), max(lower, upper)))

    start = (text_len - chunk_len) // 2
    end = start + chunk_len
    return text[:start] + text[end:]


def is_linked_id_list(value: Any) -> bool:
    if not isinstance(value, list) or not value:
        return False
    return all(isinstance(item, str) and item.startswith("rec") for item in value)


def build_brief_sections_updates(
    fields: Dict[str, Any], writable_fields: set[str], field_types: Dict[str, str]
) -> Dict[str, Any]:
    updates: Dict[str, Any] = {}

    if "Content Brief" in writable_fields:
        content_brief = fields.get("Content Brief")
        is_linked_field = field_types.get("Content Brief") in {"multipleRecordLinks", "singleRecordLink"}
        if (
            isinstance(content_brief, list)
            and content_brief
            and isinstance(content_brief[0], str)
            and not is_linked_field
            and not is_linked_id_list(content_brief)
        ):
            updated = list(content_brief)
            updated[0] = swap_letters_at_random_positions(updated[0], swaps=5)
            if updated != content_brief:
                updates["Content Brief"] = updated

    if "Section Order" in writable_fields:
        updates["Section Order"] = random.randint(10, 250)

    if "Section Content" in writable_fields:
        section_content = fields.get("Section Content")
        if isinstance(section_content, str):
            updates["Section Content"] = truncate_middle(section_content, remove_ratio=0.6)

    return updates


def mutate_brief_sections_lookup(values: Any) -> Any:
    if not isinstance(values, list) or not values:
        return values

    if not all(isinstance(item, str) for item in values):
        return values

    # Linked record arrays usually contain rec... IDs; keep them valid and only remove some.
    return remove_random_items(values, min_remove=1, max_remove=len(values))


def mutate_section_content_lookup(values: Any) -> Any:
    if values is None:
        return values

    if not isinstance(values, list) or not values:
        return values

    if not all(isinstance(item, str) for item in values):
        return values

    reduced_items = remove_random_items(values, min_remove=1, max_remove=len(values))
    if not reduced_items:
        return reduced_items

    return [remove_random_middle_chunk(item) for item in reduced_items]


def build_content_briefs_updates(
    fields: Dict[str, Any], writable_fields: set[str], field_types: Dict[str, str]
) -> Dict[str, Any]:
    updates: Dict[str, Any] = {}
    if "Overall Score" in writable_fields:
        updates["Overall Score"] = random.randint(20, 90)
    if "Readiness Score" in writable_fields:
        updates["Readiness Score"] = random.randint(20, 90)
    if "Completion Percentage" in writable_fields:
        updates["Completion Percentage"] = random.randint(80, 100)
    if "Total Sections" in writable_fields:
        updates["Total Sections"] = random.randint(5, 20)

    if "Brief Sections" in writable_fields and "Brief Sections" in fields:
        brief_sections_value = fields["Brief Sections"]
        is_linked_field = field_types.get("Brief Sections") in {"multipleRecordLinks", "singleRecordLink"}
        if not is_linked_field and not is_linked_id_list(brief_sections_value):
            updated_brief_sections = mutate_brief_sections_lookup(brief_sections_value)
            if updated_brief_sections != brief_sections_value:
                updates["Brief Sections"] = updated_brief_sections

    if "Section Content (from Brief Sections)" in writable_fields and "Section Content (from Brief Sections)" in fields:
        updated_lookup = mutate_section_content_lookup(fields["Section Content (from Brief Sections)"])
        if updated_lookup != fields["Section Content (from Brief Sections)"]:
            updates["Section Content (from Brief Sections)"] = updated_lookup

    return updates


def build_partial_update_fields(
    table_name: str, fields: Dict[str, Any], writable_fields: set[str], field_types: Dict[str, str]
) -> Dict[str, Any]:
    normalized = table_name.strip().lower()
    if normalized == "brief sections":
        return build_brief_sections_updates(fields, writable_fields, field_types)
    if normalized == "content briefs":
        return build_content_briefs_updates(fields, writable_fields, field_types)
    return {}


def update_table_partially(table_name: str) -> None:
    print(f"Applying partial update to table: {table_name}")
    writable_fields = get_writable_field_names(table_name)
    field_types = get_table_field_types(table_name)
    if not writable_fields:
        print(f"Unable to determine writable fields for {table_name}; skipping updates")
        return

    records = fetch_all_records(table_name)

    updates: List[Dict[str, Any]] = []
    for record in records:
        fields = record.get("fields", {})
        updated_fields = build_partial_update_fields(table_name, fields, writable_fields, field_types)
        if updated_fields:
            updates.append({"id": record["id"], "fields": updated_fields})

    if not updates:
        print(f"No compatible fields found for partial update in {table_name}")
    else:
        update_records(table_name, updates)

    normalized = table_name.strip().lower()
    if normalized == "brief sections":
        record_ids = [record["id"] for record in records if "id" in record]
        if len(record_ids) >= 2:
            remove_count = random.randint(2, min(3, len(record_ids)))
            to_delete = random.sample(record_ids, k=remove_count)
            delete_records(table_name, to_delete)
            print(f"Randomly removed {remove_count} records from {table_name}")
        else:
            print(f"Skipped random removals for {table_name}: fewer than 2 records")

    print(f"Finished partial update for table: {table_name}")


def restore_table_from_file(backup_file: Path) -> None:
    with backup_file.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)

    table_name = payload["table"]
    records = payload.get("records", [])

    print(f"Restoring table: {table_name}")

    fields_only: List[Dict[str, Any]] = []
    for record in records:
        if "fields" in record:
            fields_only.append(record["fields"])

    if not fields_only:
        print(f"No records to restore for {table_name}")
        return

    create_records(table_name, fields_only)
    print(f"Finished restoring table: {table_name}")


def restore_from_backup_dir(backup_dir: str, only_tables: Optional[List[str]] = None) -> None:
    backup_path = Path(backup_dir)
    manifest_file = backup_path / "_manifest.json"

    if not manifest_file.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_file}")

    with manifest_file.open("r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    selected = set(only_tables) if only_tables else None

    for table_info in manifest["tables"]:
        table_name = table_info["table"]
        if selected and table_name not in selected:
            continue

        file_path = backup_path / table_info["file"]
        restore_table_from_file(file_path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Airtable Recovery Toolkit")
    subparsers = parser.add_subparsers(dest="command", required=True)

    backup_parser = subparsers.add_parser("backup", help="Backup all tables")
    backup_parser.add_argument(
        "--out",
        default="./airtable_backup",
        help="Parent output directory (timestamped subfolder is created inside)",
    )

    subparsers.add_parser("list-tables", help="List all tables in the base")

    cleanup_parser = subparsers.add_parser("cleanup", help="Delete all records from tables")
    cleanup_group = cleanup_parser.add_mutually_exclusive_group(required=True)
    cleanup_group.add_argument("--tables", nargs="+", help="Table names to clean")
    cleanup_group.add_argument("--all-tables", action="store_true", help="Clean all tables")

    restore_parser = subparsers.add_parser("restore", help="Restore from backup")
    restore_parser.add_argument("--backup-dir", required=True, help="Backup directory")
    restore_parser.add_argument("--tables", nargs="+", help="Optional table names to restore")

    partial_parser = subparsers.add_parser(
        "update-partial",
        help="Mutate selected fields without deleting records",
    )
    partial_parser.add_argument("--tables", nargs="+", required=True, help="Table names to update")

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    init_client()

    if args.command == "list-tables":
        for name in get_table_names():
            print(name)
        return

    if args.command == "backup":
        backup_all_tables(args.out)
        return

    if args.command == "cleanup":
        if args.all_tables:
            tables = get_table_names()
        else:
            tables = args.tables

        print("WARNING: This permanently deletes all records in the selected tables.")
        confirm = input("Type DELETE to continue: ").strip()
        if confirm != "DELETE":
            print("Cancelled.")
            return

        for table_name in tables:
            cleanup_table(table_name)
        return

    if args.command == "restore":
        restore_from_backup_dir(args.backup_dir, args.tables)
        return

    if args.command == "update-partial":
        for table_name in args.tables:
            update_table_partially(table_name)
        return


if __name__ == "__main__":
    main()
