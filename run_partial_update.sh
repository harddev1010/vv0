#!/usr/bin/env sh
set -eu

# Comma-separated list, defaulting to both required tables.
TABLES_CSV="${TABLES_CSV:-Brief Sections,Content Briefs}"

IFS=','
set -- $TABLES_CSV

python /app/airtable_recovery.py list-tables
