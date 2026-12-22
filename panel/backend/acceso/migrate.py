"""Migración de la base v2 (Tkinter), v3, v4, v5, v6, v7, v8 y v9 al esquema v10 del panel web.

v2, v3 y v4 se convierten primero a v5 (con el esquema v5 congelado en _SCHEMA_SQL_V5), v5 pasa a
v6 (con el esquema v6 congelado en _SCHEMA_SQL_V6), v6 pasa a v7, v7 a v8, v8 a v9 y v9 a v10, cada paso en su transacción; el
respaldo es siempre el de la versión de origen.
"""
import fcntl
import os
import re
import sqlite3
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .constants import SCHEMA_VERSION
from .db import connect, now_ms, transaction
from .inputs import DEFAULT_INPUT_ROWS_SQL, INPUT_SETTINGS_SQL
from .schema import _sync_triggers, create_schema

V1_MESSAGE = "Base v1 no soportada: ábrela primero con access_control_admin_gui.py"
LEGACY_TABLES = ("users", "user_permissions", "permissions", "outputs", "cards",
                 "controls", "control_buttons", "access_logs")

_CREATE_TABLE = re.compile(r"CREATE TABLE IF NOT EXISTS (\w+)")
_CREATE_TABLE_V3 = re.compile(r"CREATE TABLE (\w+)_v3")
_REFERENCES = re.compile(r"REFERENCES (\w+)\(")

# Esquema v5 congelado: v2, v3 y v4 se convierten a estas tablas y de ahí pasan a v6. No se edita.
_SCHEMA_SQL_V5 = """
CREATE TABLE IF NOT EXISTS holders (holder_id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('persona','domicilio')), name TEXT NOT NULL CHECK(length(trim(name)) > 0),
  department TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  pin TEXT CHECK(pin IS NULL OR (length(pin) BETWEEN 4 AND 6 AND pin NOT GLOB '*[^0-9]*')));
CREATE TABLE IF NOT EXISTS permissions (permission_id INTEGER PRIMARY KEY CHECK(permission_id BETWEEN 0 AND 31),
  name TEXT NOT NULL, output_mask INTEGER NOT NULL CHECK(output_mask BETWEEN 0 AND 15),
  card_reader_mask INTEGER NOT NULL CHECK(card_reader_mask BETWEEN 0 AND 15),
  pin_reader_mask INTEGER NOT NULL CHECK(pin_reader_mask BETWEEN 0 AND 15),
  weekday_mask INTEGER NOT NULL CHECK(weekday_mask BETWEEN 0 AND 127),
  start_minute INTEGER NOT NULL CHECK(start_minute BETWEEN 0 AND 1439), end_minute INTEGER NOT NULL CHECK(end_minute BETWEEN 0 AND 1439),
  allow_rf INTEGER NOT NULL DEFAULT 0 CHECK(allow_rf IN (0,1)));
CREATE TABLE IF NOT EXISTS holder_permissions (
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE,
  permission_id INTEGER NOT NULL REFERENCES permissions(permission_id) ON DELETE CASCADE, PRIMARY KEY(holder_id, permission_id));
CREATE TABLE IF NOT EXISTS outputs (output_id INTEGER PRIMARY KEY CHECK(output_id BETWEEN 0 AND 3),
  duration_ms INTEGER NOT NULL CHECK(duration_ms BETWEEN 0 AND 65535),
  reader_mask INTEGER NOT NULL CHECK(reader_mask BETWEEN 0 AND 15), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
CREATE TABLE IF NOT EXISTS cards (card_code INTEGER PRIMARY KEY CHECK(card_code BETWEEN 0 AND 4294967295),
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE, description TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS controls (control_id INTEGER PRIMARY KEY,
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE, description TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS control_buttons (
  control_id INTEGER NOT NULL REFERENCES controls(control_id) ON DELETE CASCADE,
  button INTEGER NOT NULL CHECK(button BETWEEN 0 AND 3),
  rf_code INTEGER NOT NULL UNIQUE CHECK(rf_code BETWEEN 0 AND 4294967295),
  output_id INTEGER REFERENCES outputs(output_id), PRIMARY KEY(control_id, button));
CREATE TABLE IF NOT EXISTS access_logs (log_id INTEGER PRIMARY KEY AUTOINCREMENT,
  timestamp INTEGER NOT NULL, allowed INTEGER NOT NULL, source INTEGER NOT NULL,
  holder_id INTEGER REFERENCES holders(holder_id) ON DELETE SET NULL, holder_name TEXT, holder_kind TEXT,
  credential_label TEXT, control_id INTEGER REFERENCES controls(control_id) ON DELETE SET NULL,
  code INTEGER, device_id INTEGER, output_id INTEGER, reason INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS access_logs_timestamp ON access_logs(timestamp);
CREATE INDEX IF NOT EXISTS access_logs_holder ON access_logs(holder_id);
CREATE UNIQUE INDEX IF NOT EXISTS holders_pin ON holders(pin);
"""
LAST_LEGACY_VERSION = 5

# Esquema v6 congelado: v5 se convierte a estas tablas y de ahí pasa a v7. No se edita.
_SCHEMA_SQL_V6 = """
CREATE TABLE IF NOT EXISTS holders (holder_id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('persona','domicilio')), name TEXT NOT NULL CHECK(length(trim(name)) > 0),
  department TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
  pin TEXT CHECK(pin IS NULL OR (length(pin) BETWEEN 4 AND 6 AND pin NOT GLOB '*[^0-9]*')),
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local');
CREATE TABLE IF NOT EXISTS permissions (permission_id INTEGER PRIMARY KEY CHECK(permission_id BETWEEN 0 AND 31),
  name TEXT NOT NULL, output_mask INTEGER NOT NULL CHECK(output_mask BETWEEN 0 AND 15),
  card_reader_mask INTEGER NOT NULL CHECK(card_reader_mask BETWEEN 0 AND 15),
  pin_reader_mask INTEGER NOT NULL CHECK(pin_reader_mask BETWEEN 0 AND 15),
  weekday_mask INTEGER NOT NULL CHECK(weekday_mask BETWEEN 0 AND 127),
  start_minute INTEGER NOT NULL CHECK(start_minute BETWEEN 0 AND 1439), end_minute INTEGER NOT NULL CHECK(end_minute BETWEEN 0 AND 1439),
  allow_rf INTEGER NOT NULL DEFAULT 0 CHECK(allow_rf IN (0,1)),
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local');
CREATE TABLE IF NOT EXISTS holder_permissions (
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE,
  permission_id INTEGER NOT NULL REFERENCES permissions(permission_id) ON DELETE CASCADE,
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local',
  PRIMARY KEY(holder_id, permission_id));
CREATE TABLE IF NOT EXISTS outputs (output_id INTEGER PRIMARY KEY CHECK(output_id BETWEEN 0 AND 3),
  duration_ms INTEGER NOT NULL CHECK(duration_ms BETWEEN 0 AND 65535),
  reader_mask INTEGER NOT NULL CHECK(reader_mask BETWEEN 0 AND 15), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
  alias TEXT NOT NULL DEFAULT '',
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local');
CREATE TABLE IF NOT EXISTS cards (card_code INTEGER PRIMARY KEY CHECK(card_code BETWEEN 0 AND 4294967295),
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE, description TEXT NOT NULL DEFAULT '',
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local');
CREATE TABLE IF NOT EXISTS controls (control_id INTEGER PRIMARY KEY,
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE, description TEXT NOT NULL DEFAULT '',
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local');
CREATE TABLE IF NOT EXISTS control_buttons (
  control_id INTEGER NOT NULL REFERENCES controls(control_id) ON DELETE CASCADE,
  button INTEGER NOT NULL CHECK(button BETWEEN 0 AND 3),
  rf_code INTEGER NOT NULL UNIQUE CHECK(rf_code BETWEEN 0 AND 4294967295),
  output_id INTEGER REFERENCES outputs(output_id),
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local',
  PRIMARY KEY(control_id, button));
CREATE TABLE IF NOT EXISTS access_logs (log_id INTEGER PRIMARY KEY AUTOINCREMENT,
  timestamp INTEGER NOT NULL, allowed INTEGER NOT NULL, source INTEGER NOT NULL,
  holder_id INTEGER REFERENCES holders(holder_id) ON DELETE SET NULL, holder_name TEXT, holder_kind TEXT,
  credential_label TEXT, control_id INTEGER REFERENCES controls(control_id) ON DELETE SET NULL,
  code INTEGER, device_id INTEGER, output_id INTEGER, reason INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS access_logs_timestamp ON access_logs(timestamp);
CREATE INDEX IF NOT EXISTS access_logs_holder ON access_logs(holder_id);
CREATE UNIQUE INDEX IF NOT EXISTS holders_pin ON holders(pin);
CREATE TABLE IF NOT EXISTS sync_outbox (seq INTEGER PRIMARY KEY AUTOINCREMENT,
  change_id TEXT NOT NULL UNIQUE, table_name TEXT NOT NULL,
  op TEXT NOT NULL CHECK(op IN ('upsert','delete')), row_uuid TEXT NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sync_guard (id INTEGER PRIMARY KEY CHECK(id=1), applying INTEGER NOT NULL DEFAULT 0);
"""
V6_VERSION = 6

# v6 -> v7: misma definición de columna que SCHEMA_SQL, al final de la tabla como la deja ALTER
# (el test de esquemas idénticos vigila que no se desvíe).
_V7_ALTERS = (
    "ALTER TABLE permissions ADD COLUMN allow_remote INTEGER NOT NULL DEFAULT 0"
    " CHECK(allow_remote IN (0,1))",
)

V7_VERSION = 7

# Tablas replicadas del esquema v6/v7 (las que conoce _convert_v5; no se edita) y sus triggers.
_V6_REPLICATED = ("holders", "cards", "controls", "control_buttons", "permissions",
                  "holder_permissions", "outputs")

# v7 -> v8: allow_call (misma definición que SCHEMA_SQL), tablas phones y call_settings.
_V8_STATEMENTS = (
    "ALTER TABLE permissions ADD COLUMN allow_call INTEGER NOT NULL DEFAULT 0"
    " CHECK(allow_call IN (0,1))",
    """CREATE TABLE IF NOT EXISTS phones (phone_id INTEGER PRIMARY KEY,
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE,
  number TEXT NOT NULL UNIQUE CHECK(length(number) = 10 AND number NOT GLOB '*[^0-9]*'),
  description TEXT NOT NULL DEFAULT '',
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local')""",
    """CREATE TABLE IF NOT EXISTS call_settings (id INTEGER PRIMARY KEY CHECK(id = 1),
  enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
  mode TEXT NOT NULL DEFAULT 'single' CHECK(mode IN ('single','menu')),
  output_id INTEGER NOT NULL DEFAULT 0 CHECK(output_id BETWEEN 0 AND 3),
  menu_mask INTEGER NOT NULL DEFAULT 0 CHECK(menu_mask BETWEEN 0 AND 15),
  default_output INTEGER CHECK(default_output IS NULL OR default_output BETWEEN 0 AND 3),
  call_limit_per_minute INTEGER NOT NULL DEFAULT 3 CHECK(call_limit_per_minute BETWEEN 1 AND 20),
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local')""",
)

V8_VERSION = 8
V9_VERSION = 9

# v9 -> v10: tabla local de entradas (misma definición que SCHEMA_SQL) y sus dos filas.
_V10_STATEMENTS = (INPUT_SETTINGS_SQL, DEFAULT_INPUT_ROWS_SQL)

# Tablas replicadas del esquema v8 (congeladas; v9 agrega qr_codes).
_V8_REPLICATED = _V6_REPLICATED + ("phones", "call_settings")

# v8 -> v9: qr_reader_mask (misma definición que SCHEMA_SQL) y tablas de códigos QR.
_V9_STATEMENTS = (
    "ALTER TABLE permissions ADD COLUMN qr_reader_mask INTEGER NOT NULL DEFAULT 0"
    " CHECK(qr_reader_mask BETWEEN 0 AND 15)",
    """CREATE TABLE IF NOT EXISTS qr_codes (qr_id INTEGER PRIMARY KEY,
  holder_id INTEGER NOT NULL REFERENCES holders(holder_id) ON DELETE CASCADE,
  code INTEGER NOT NULL UNIQUE CHECK(code BETWEEN 0 AND 4294967295),
  label TEXT NOT NULL DEFAULT '',
  valid_from INTEGER NOT NULL, valid_until INTEGER NOT NULL,
  max_uses INTEGER NOT NULL DEFAULT 1 CHECK(max_uses BETWEEN 1 AND 100),
  created_at INTEGER NOT NULL,
  uuid TEXT NOT NULL UNIQUE, updated_at INTEGER NOT NULL, origin TEXT NOT NULL DEFAULT 'local',
  CHECK(valid_until > valid_from))""",
    "CREATE INDEX IF NOT EXISTS qr_codes_valid_until_idx ON qr_codes(valid_until)",
    """CREATE TABLE IF NOT EXISTS qr_uses (
  qr_id INTEGER NOT NULL REFERENCES qr_codes(qr_id) ON DELETE CASCADE,
  reader INTEGER NOT NULL CHECK(reader BETWEEN 0 AND 3),
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(qr_id, reader))""",
    """CREATE TABLE IF NOT EXISTS qr_settings (id INTEGER PRIMARY KEY CHECK(id = 1),
  digit INTEGER NOT NULL DEFAULT 9 CHECK(digit BETWEEN 1 AND 9),
  max_active INTEGER NOT NULL DEFAULT 1000 CHECK(max_active BETWEEN 1 AND 100000),
  uuid TEXT, updated_at INTEGER, origin TEXT)""",
)

_COPY_SQL = (
    "INSERT INTO holders_v3(holder_id, kind, name, department, address, notes)"
    " SELECT user_id, 'persona', name, department, address, '' FROM users",
    "INSERT INTO permissions_v3(permission_id, name, output_mask, card_reader_mask,"
    " pin_reader_mask, weekday_mask, start_minute, end_minute, allow_rf)"
    " SELECT permission_id, name, output_mask & 15, reader_mask & 15, 0,"
    " weekday_mask & 127, start_minute, end_minute, 1 FROM permissions",
    "INSERT INTO holder_permissions_v3(holder_id, permission_id)"
    " SELECT user_id, permission_id FROM user_permissions",
    "INSERT INTO outputs_v3 SELECT output_id, duration_ms, reader_mask & 15, enabled != 0"
    " FROM outputs WHERE output_id BETWEEN 0 AND 3",
    "INSERT INTO cards_v3(card_code, holder_id, description)"
    " SELECT card_code, user_id, description FROM cards",
    "INSERT INTO controls_v3(control_id, holder_id, description)"
    " SELECT control_id, user_id, description FROM controls",
    "INSERT INTO control_buttons_v3(control_id, button, rf_code, output_id)"
    " SELECT control_id, button, rf_code,"
    " CASE WHEN output_id BETWEEN 0 AND 3 THEN output_id END FROM control_buttons",
    "INSERT INTO access_logs_v3(log_id, timestamp, allowed, source, holder_id, holder_name,"
    " holder_kind, credential_label, control_id, code, device_id, output_id, reason)"
    " SELECT l.log_id, l.timestamp, l.allowed, l.source, u.user_id, u.name,"
    " CASE WHEN u.user_id IS NOT NULL THEN 'persona' END,"
    " CASE l.source"
    "  WHEN 0 THEN (SELECT NULLIF(c.description, '') FROM cards c WHERE c.card_code = l.code)"
    "  WHEN 1 THEN (SELECT NULLIF(k.description, '') FROM controls k WHERE k.control_id = l.control_id)"
    " END,"
    " l.control_id, l.code, l.device_id, l.output_id, l.reason"
    " FROM access_logs l LEFT JOIN users u ON u.user_id = l.user_id ORDER BY l.log_id",
)


# v3 -> v4: misma definición de columna que SCHEMA_SQL (el test de esquemas idénticos vigila
# que no se desvíe); el índice único se toma de SCHEMA_SQL. La columna allow_pin de permissions
# ya no existe en v5: _rebuild_permissions la convierte.
_V4_ALTERS = (
    "ALTER TABLE holders ADD COLUMN pin TEXT"
    " CHECK(pin IS NULL OR (length(pin) BETWEEN 4 AND 6 AND pin NOT GLOB '*[^0-9]*'))",
    "ALTER TABLE permissions ADD COLUMN allow_pin INTEGER NOT NULL DEFAULT 0"
    " CHECK(allow_pin IN (0,1))",
)


MAX_DATED_BACKUPS = 3


class MigrationError(Exception):
    """La base no se puede migrar."""


@dataclass(frozen=True)
class MigrationResult:
    from_version: int
    to_version: int
    backup_path: Optional[Path]


def _schema_statements(sql: str = _SCHEMA_SQL_V5) -> List[str]:
    return [s.strip() for s in sql.split(";\n") if s.strip()]


def _suffixed_table_statements(suffix: str, sql: str = _SCHEMA_SQL_V5,
                               tables: Optional[tuple] = None) -> List[str]:
    """Las tablas de `sql` (o solo `tables`) con sufijo y sus referencias, para convivir con las viejas."""
    result = []
    for statement in _schema_statements(sql):
        match = _CREATE_TABLE.match(statement)
        if match and (tables is None or match.group(1) in tables):
            statement = _CREATE_TABLE.sub(
                "CREATE TABLE %s%s" % (match.group(1), suffix), statement, count=1)
            result.append(_REFERENCES.sub(lambda m: "REFERENCES %s%s(" % (m.group(1), suffix), statement))
    return result


def _v3_table_statements() -> List[str]:
    return _suffixed_table_statements("_v3")


def _index_statements(sql: str = _SCHEMA_SQL_V5) -> List[str]:
    return [s for s in _schema_statements(sql)
            if s.startswith(("CREATE INDEX", "CREATE UNIQUE INDEX"))]


def _unique_index_statements() -> List[str]:
    return [s for s in _schema_statements() if s.startswith("CREATE UNIQUE INDEX")]


def _tables(conn: sqlite3.Connection) -> List[str]:
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]


def _detect_version(conn: sqlite3.Connection) -> int:
    tables = _tables(conn)
    if not tables:
        return 0
    user_version = conn.execute("PRAGMA user_version").fetchone()[0]
    if user_version == SCHEMA_VERSION:
        return SCHEMA_VERSION
    if user_version in (3, 4, LAST_LEGACY_VERSION, V6_VERSION, V7_VERSION, V8_VERSION, V9_VERSION) and "holders" in tables:
        return user_version
    if "users" in tables:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(users)")]
        if "card_code" in columns:
            raise MigrationError(V1_MESSAGE)
        if "cards" in tables:
            return 2
    raise MigrationError("Base con esquema desconocido; no se migra")


def _backup(conn: sqlite3.Connection, db_path: Path, version: int) -> Path:
    """Respalda a un .tmp y lo publica con os.replace; un respaldo previo se conserva con fecha."""
    backup_path = db_path.with_name("%s_backup_v%d.sqlite" % (db_path.stem, version))
    tmp_path = backup_path.with_name(backup_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    target = sqlite3.connect(str(tmp_path))
    try:
        conn.backup(target)
    finally:
        target.close()
    os.chmod(str(tmp_path), 0o600)  # la base guarda PIN en texto plano
    if backup_path.exists():
        stamp = datetime.fromtimestamp(backup_path.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
        os.replace(str(backup_path), str(backup_path.with_name(
            "%s_backup_v%d.%s.sqlite" % (db_path.stem, version, stamp))))
    os.replace(str(tmp_path), str(backup_path))
    _prune_backups(db_path, version)
    return backup_path


def _prune_backups(db_path: Path, version: int) -> None:
    """Conserva solo las MAX_DATED_BACKUPS copias con fecha más recientes de esa versión."""
    dated = sorted(
        db_path.parent.glob("%s_backup_v%d.*.sqlite" % (db_path.stem, version)),
        key=lambda p: (p.stat().st_mtime, p.name),
    )
    for old in dated[:-MAX_DATED_BACKUPS]:
        old.unlink()


def _convert_v2(conn: sqlite3.Connection) -> None:
    # foreign_keys no se puede cambiar dentro de una transaccion.
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with transaction(conn):
            for statement in _v3_table_statements():
                conn.execute(statement)
            for statement in _COPY_SQL:
                conn.execute(statement)
            for table in LEGACY_TABLES:
                conn.execute("DROP TABLE %s" % table)
            for statement in _v3_table_statements():
                name = _CREATE_TABLE_V3.match(statement).group(1)
                conn.execute("ALTER TABLE %s_v3 RENAME TO %s" % (name, name))
            for statement in _index_statements():
                conn.execute(statement)
            conn.execute("PRAGMA user_version=%d" % LAST_LEGACY_VERSION)
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _permissions_v5_statement() -> str:
    for statement in _schema_statements():
        if statement.startswith("CREATE TABLE IF NOT EXISTS permissions "):
            return statement.replace("CREATE TABLE IF NOT EXISTS permissions ",
                                     "CREATE TABLE permissions_v5 ", 1)
    raise MigrationError("SCHEMA_SQL sin tabla permissions")


def _rebuild_permissions(conn: sqlite3.Connection) -> None:
    """Reconstruye permissions al formato v5 dentro de la transacción actual.

    Requiere foreign_keys=OFF (si no, el DROP borraría holder_permissions en cascada).
    reader_mask -> card_reader_mask; pin_reader_mask = reader_mask si allow_pin=1, si no 0;
    allow_rf = 1 (hoy el control RF pasa con cualquier permiso que cubra la salida).
    """
    columns = [r[1] for r in conn.execute("PRAGMA table_info(permissions)")]
    pin_expr = "CASE WHEN allow_pin = 1 THEN reader_mask ELSE 0 END" if "allow_pin" in columns else "0"
    conn.execute(_permissions_v5_statement())
    conn.execute(
        "INSERT INTO permissions_v5(permission_id, name, output_mask, card_reader_mask,"
        " pin_reader_mask, weekday_mask, start_minute, end_minute, allow_rf)"
        " SELECT permission_id, name, output_mask, reader_mask, %s, weekday_mask,"
        " start_minute, end_minute, 1 FROM permissions" % pin_expr)
    conn.execute("DROP TABLE permissions")
    conn.execute("ALTER TABLE permissions_v5 RENAME TO permissions")


def _holder_permission_orphans(conn: sqlite3.Connection) -> set:
    return {(r[1], r[2], r[3]) for r in conn.execute("PRAGMA foreign_key_check(holder_permissions)")}


def _convert_v3_or_v4(conn: sqlite3.Connection, version: int) -> None:
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with transaction(conn):
            if version == 3:
                for statement in _V4_ALTERS:
                    conn.execute(statement)
                for statement in _unique_index_statements():
                    conn.execute(statement)
            # Huérfanos previos (p. ej. de una importación con FK apagadas) se conservan;
            # solo aborta lo que la reconstrucción introduzca.
            orphans_before = _holder_permission_orphans(conn)
            _rebuild_permissions(conn)
            if _holder_permission_orphans(conn) - orphans_before:
                raise sqlite3.IntegrityError("foreign_key_check falló tras reconstruir permissions")
            conn.execute("PRAGMA user_version=%d" % LAST_LEGACY_VERSION)
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _convert_v5(conn: sqlite3.Connection) -> None:
    """v5 -> v6: uuid, updated_at, origin y alias; bandeja de salida y triggers de sincronización.

    SQLite no agrega columnas NOT NULL UNIQUE con ALTER, así que cada tabla replicada se
    reconstruye (requiere foreign_keys=OFF, si no el DROP borraría en cascada). Cada fila recibe un
    uuid4 y updated_at = ahora. Los triggers se crean al final: la migración no llena la bandeja.
    """
    conn.execute("PRAGMA foreign_keys=OFF")
    try:
        with transaction(conn):
            conn.create_function("uuid4", 0, lambda: str(uuid.uuid4()))
            stamp = now_ms()
            counts = {}
            for statement in _suffixed_table_statements("_v6", _SCHEMA_SQL_V6, _V6_REPLICATED):
                conn.execute(statement)
            for table in _V6_REPLICATED:
                columns = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(%s)" % table))
                counts[table] = conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
                conn.execute(
                    "INSERT INTO %(t)s_v6(%(c)s, uuid, updated_at) SELECT %(c)s, uuid4(), ?"
                    " FROM %(t)s ORDER BY rowid" % {"t": table, "c": columns}, (stamp,))
            for table in _V6_REPLICATED:
                if conn.execute("SELECT COUNT(*) FROM %s_v6" % table).fetchone()[0] != counts[table]:
                    raise sqlite3.IntegrityError("la copia de %s perdió filas" % table)
                conn.execute("DROP TABLE %s" % table)
                conn.execute("ALTER TABLE %s_v6 RENAME TO %s" % (table, table))
            for statement in _index_statements(_SCHEMA_SQL_V6):  # los de las tablas viejas se fueron con ellas
                conn.execute(statement)
            for statement in _schema_statements(_SCHEMA_SQL_V6):
                if statement.startswith("CREATE TABLE IF NOT EXISTS sync_"):
                    conn.execute(statement)
            conn.execute("INSERT OR IGNORE INTO sync_guard(id, applying) VALUES (1, 0)")
            for statement in _sync_triggers(_V6_REPLICATED):  # no enumeran columnas
                conn.execute(statement)
            conn.execute("PRAGMA user_version=%d" % V6_VERSION)
    finally:
        conn.execute("PRAGMA foreign_keys=ON")


def _convert_v6(conn: sqlite3.Connection) -> None:
    """v6 -> v7: permissions.allow_remote, apagado en los permisos existentes.

    ALTER ADD COLUMN no toca filas, uuid, updated_at ni la bandeja (no dispara triggers).
    """
    with transaction(conn):
        for statement in _V7_ALTERS:
            conn.execute(statement)
        conn.execute("PRAGMA user_version=%d" % V7_VERSION)


def _convert_v7(conn: sqlite3.Connection) -> None:
    """v7 -> v8: permissions.allow_call (apagado), phones y call_settings (fila 1 apagada).

    La fila 1 se inserta antes de crear los triggers de las tablas nuevas: no llena la bandeja.
    Los permisos existentes conservan uuid y updated_at (ALTER no dispara triggers).
    """
    with transaction(conn):
        for statement in _V8_STATEMENTS:
            conn.execute(statement)
        conn.execute("INSERT OR IGNORE INTO call_settings(id, uuid, updated_at) VALUES (1, ?, ?)",
                     (str(uuid.uuid4()), now_ms()))
        for statement in _sync_triggers(("phones", "call_settings")):
            conn.execute(statement)
        conn.execute("PRAGMA user_version=%d" % V8_VERSION)


def _convert_v8(conn: sqlite3.Connection) -> None:
    """v8 -> v9: permissions.qr_reader_mask (0), qr_codes, qr_uses y qr_settings (fila 1).

    La fila de qr_settings se inserta antes de los triggers de qr_codes; qr_settings y qr_uses no
    llevan triggers. Los permisos existentes conservan uuid y updated_at (ALTER no dispara
    triggers) y la bandeja no recibe filas nuevas.
    """
    with transaction(conn):
        for statement in _V9_STATEMENTS:
            conn.execute(statement)
        conn.execute("INSERT OR IGNORE INTO qr_settings(id) VALUES (1)")
        for statement in _sync_triggers(("qr_codes",)):
            conn.execute(statement)
        conn.execute("PRAGMA user_version=%d" % V9_VERSION)


def _convert_v9(conn: sqlite3.Connection) -> None:
    """v9 -> v10: input_settings (local, sin uuid ni triggers) con las filas 0 y 1 en modo botón."""
    with transaction(conn):
        for statement in _V10_STATEMENTS:
            conn.execute(statement)
        conn.execute("PRAGMA user_version=%d" % SCHEMA_VERSION)


def migrate(db_path: Path) -> MigrationResult:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = db_path.with_name(db_path.name + ".lock")
    with open(str(lock_path), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        conn = connect(db_path)
        try:
            version = _detect_version(conn)
            if version == SCHEMA_VERSION:
                return MigrationResult(SCHEMA_VERSION, SCHEMA_VERSION, None)
            if version == 0:
                create_schema(conn)
                return MigrationResult(0, SCHEMA_VERSION, None)
            # v2 se convierte directo a las tablas v5 y v3 y v4 agregan lo que falta y reconstruyen
            # permissions; después, todas pasan de v5 a v6 y de v6 a v7, de v7 a v8 y de v8 a v9. El respaldo es el de la
            # versión de origen. Si falla un paso, la base queda en la última versión alcanzada y el
            # siguiente arranque lo reintenta.
            reached = version
            try:
                backup_path = _backup(conn, db_path, version)
                if version == 2:
                    _convert_v2(conn)
                elif version < LAST_LEGACY_VERSION:
                    _convert_v3_or_v4(conn, version)
                if version <= LAST_LEGACY_VERSION:
                    reached = LAST_LEGACY_VERSION
                    _convert_v5(conn)
                if version <= V6_VERSION:
                    reached = V6_VERSION
                    _convert_v6(conn)
                if version <= V7_VERSION:
                    reached = V7_VERSION
                    _convert_v7(conn)
                if version <= V8_VERSION:
                    reached = V8_VERSION
                    _convert_v8(conn)
                reached = V9_VERSION
                _convert_v9(conn)
            except (sqlite3.Error, OSError) as exc:
                raise MigrationError(
                    "No se pudo migrar la base (sigue en v%d): %s" % (reached, exc)) from exc
            return MigrationResult(version, SCHEMA_VERSION, backup_path)
        finally:
            conn.close()


def main() -> int:
    from .config import ConfigError, load_settings

    try:
        settings = load_settings()
        result = migrate(settings.db_path)
    except (ConfigError, MigrationError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if result.backup_path is None:
        print("La base ya está en v%d." % result.to_version)
    else:
        print("Migrada de v%d a v%d. Respaldo: %s"
              % (result.from_version, result.to_version, result.backup_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
