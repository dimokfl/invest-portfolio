"""Explicit additive income schema; never activated by legacy startup.

The SQL is packaged in a Python module so copied-source and frozen distributions
share one immutable migration definition. This registry is module-local.
"""
SCHEMA_VERSION = 2
SQL = """
CREATE TABLE income_schema_meta(version INTEGER PRIMARY KEY, checksum TEXT NOT NULL);
CREATE TABLE income_import_runs(id TEXT PRIMARY KEY, provider TEXT NOT NULL, started_at TEXT NOT NULL,
    finished_at TEXT, checkpoint TEXT, state TEXT NOT NULL);
CREATE TABLE income_accounts(id TEXT PRIMARY KEY);
CREATE TABLE income_instruments(id TEXT PRIMARY KEY);
CREATE TABLE income_account_aliases(provider TEXT NOT NULL, account_ref TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES income_accounts(id), PRIMARY KEY(provider,account_ref));
CREATE TABLE income_instrument_aliases(provider TEXT NOT NULL, external_id TEXT NOT NULL,
    instrument_id TEXT NOT NULL REFERENCES income_instruments(id), PRIMARY KEY(provider,external_id));
CREATE TABLE income_source_records(id TEXT PRIMARY KEY, provider TEXT NOT NULL, account_ref TEXT NOT NULL,
    external_id TEXT NOT NULL, revision TEXT NOT NULL, payload_ref TEXT NOT NULL,
    source_hash TEXT NOT NULL, received_at TEXT NOT NULL,
    UNIQUE(provider,account_ref,external_id,revision));
CREATE TABLE income_events(id TEXT PRIMARY KEY, instrument_id TEXT NOT NULL REFERENCES income_instruments(id),
    revision INTEGER NOT NULL CHECK(revision>0), payload TEXT NOT NULL);
CREATE TABLE income_event_history(event_id TEXT NOT NULL REFERENCES income_events(id), revision INTEGER NOT NULL,
    payload TEXT NOT NULL, source_id TEXT NOT NULL REFERENCES income_source_records(id), PRIMARY KEY(event_id,revision));
CREATE TABLE income_entitlements(id TEXT PRIMARY KEY,event_id TEXT NOT NULL REFERENCES income_events(id),
    account_id TEXT NOT NULL REFERENCES income_accounts(id), payload TEXT NOT NULL);
CREATE TABLE income_entitlement_history(entitlement_id TEXT NOT NULL REFERENCES income_entitlements(id),
    source_id TEXT NOT NULL REFERENCES income_source_records(id), payload TEXT NOT NULL,
    PRIMARY KEY(entitlement_id,source_id));
CREATE TABLE income_settlements(id TEXT PRIMARY KEY,entitlement_id TEXT NOT NULL REFERENCES income_entitlements(id),
    correction_of TEXT REFERENCES income_settlements(id), payload TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES income_source_records(id));
CREATE TABLE income_source_links(source_id TEXT PRIMARY KEY REFERENCES income_source_records(id),
    settlement_id TEXT NOT NULL REFERENCES income_settlements(id), evidence_ref TEXT NOT NULL);
CREATE TABLE income_issues(id TEXT PRIMARY KEY, code TEXT NOT NULL, source_id TEXT REFERENCES income_source_records(id),
    details TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'open');
CREATE TABLE income_legacy_map(table_name TEXT NOT NULL, row_id TEXT NOT NULL, source_hash TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES income_source_records(id), settlement_id TEXT REFERENCES income_settlements(id),
    payload TEXT NOT NULL, PRIMARY KEY(table_name,row_id));
"""

# Additive v2; SQL above is frozen as the v1 checksum contract.
SQL_V2 = """
CREATE TABLE income_event_source_links(source_id TEXT PRIMARY KEY REFERENCES income_source_records(id),
    event_id TEXT NOT NULL, revision INTEGER NOT NULL,
    FOREIGN KEY(event_id,revision) REFERENCES income_event_history(event_id,revision));
CREATE TABLE income_entitlement_source_links(source_id TEXT PRIMARY KEY REFERENCES income_source_records(id),
    entitlement_id TEXT NOT NULL REFERENCES income_entitlements(id));
INSERT INTO income_event_source_links SELECT source_id,event_id,revision FROM income_event_history;
INSERT INTO income_entitlement_source_links SELECT source_id,entitlement_id FROM income_entitlement_history;
"""
