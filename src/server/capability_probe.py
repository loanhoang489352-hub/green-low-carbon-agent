"""Observe local startup and schemas without initializing models or reading users."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

from server.capabilities import build_capability_report
from server.startup_observations import get_startup_observations


_SCHEMAS = {
    "accounts": {"accounts": {"account_id", "username", "password_hash", "is_active", "is_admin"},
                 "user_sessions": {"session_id", "account_id", "expires_at", "is_valid", "last_active"},
                 "account_profiles": {"account_id", "user_id"}},
    "profiles": {"user_profiles": {"user_id", "profile_data", "created_at", "updated_at",
                                    "last_interaction", "conversation_count"}},
    "short_term": {"conversations": {"conversation_id", "payload", "updated_at"},
                   "conversation_meta": {"conversation_id", "user_id", "message_count", "last_activity", "created_at"}},
    "households": {"household_profiles": {"user_id", "profile_json", "delegation_level", "updated_at"},
                   "household_plans": {"plan_id", "user_id", "variant_id", "plan_json", "status", "created_at"}},
}


def schema_observation(path, schema):
    """Inspect fixed schema metadata through a read-only connection, no migrations."""
    try:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as conn:
            conn.execute("PRAGMA query_only=ON")
            for table, required in schema.items():
                # Identifiers are quoted even though production callers use constants.
                name = table.replace('"', '""')
                present = {row[1] for row in conn.execute('PRAGMA table_info("' + name + '")')}
                if not required.issubset(present):
                    return {"state": "failed", "reason": "required_schema_missing"}
        return {"state": "ready", "reason": "required_schema_present"}
    except (OSError, ValueError, sqlite3.Error):
        return {"state": "failed", "reason": "schema_unavailable"}


def local_capability_probe():
    """This HTTP-safe probe never calls handler.agent, getters or external APIs."""
    from paths import ACCOUNTS_DB, USER_PROFILES_DB, SHORT_TERM_DB, HOUSEHOLDS_DB

    startup = get_startup_observations().snapshot()
    paths = {"accounts": ACCOUNTS_DB, "profiles": USER_PROFILES_DB,
             "short_term": SHORT_TERM_DB, "households": HOUSEHOLDS_DB}
    schemas = {name: schema_observation(paths[name], schema) for name, schema in _SCHEMAS.items()}
    storage = "ready" if all(schemas[name]["state"] == "ready"
                             for name in ("accounts", "profiles", "short_term")) else "failed"
    planner = sys.modules.get("agent.energy.planner")
    rules = "ready" if (planner is not None and callable(getattr(planner, "EnergyPlanner", None))
                         and isinstance(getattr(planner, "APPLIANCE_SAVINGS", None), dict)
                         and bool(planner.APPLIANCE_SAVINGS)) else "unknown"
    result = build_capability_report(
        process_alive=True, agent_state=startup["agent"], storage_state=storage,
        retrieval_state=startup["retrieval"], energy_rules_state=rules,
        energy_storage_state=schemas["households"]["state"],
    )
    result.update(schema_checks=schemas, initialization_generation=startup["generation"],
                  observation_scope="local_initialization_schema_and_loaded_rules",
                  external_provider_checks="not_performed")
    return result
