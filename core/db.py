import os
import re
from datetime import datetime

import psycopg2
from flask import g
from werkzeug.security import generate_password_hash

import config

_SCHEMA_INITIALIZERS = []
_STR_LIT_RE = re.compile(r"('(?:''|[^'])*')")
_PRAGMA_TABLE_INFO_RE = re.compile(
    r"^\s*PRAGMA\s+table_info\s*\(\s*[\"'`]?([a-zA-Z_][a-zA-Z0-9_]*)[\"'`]?\s*\)\s*;?\s*$",
    re.IGNORECASE,
)
_PRAGMA_ANY_RE = re.compile(r"^\s*PRAGMA\b", re.IGNORECASE)
_INSERT_INTO_RE = re.compile(
    r"^\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+\"?([a-zA-Z_][a-zA-Z0-9_]*)\"?",
    re.IGNORECASE,
)
_DDL_TABLE_RE = re.compile(r"^\s*(CREATE|ALTER|DROP)\s+TABLE\b", re.IGNORECASE)


def register_schema_init(fn):
    """Any new module can register its own CREATE TABLE / migration function here."""
    if fn not in _SCHEMA_INITIALIZERS:
        _SCHEMA_INITIALIZERS.append(fn)


def _load_local_env():
    core_dir = os.path.dirname(os.path.abspath(__file__))
    app_dir = os.path.dirname(core_dir)
    root_dir = os.path.dirname(app_dir)
    for env_path in (os.path.join(app_dir, ".env"), os.path.join(root_dir, ".env")):
        if not os.path.isfile(env_path):
            continue
        with open(env_path, "r", encoding="utf-8-sig") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and not (os.environ.get(k) or "").strip():
                    os.environ[k] = v


def _get_database_url():
    if not (os.environ.get("DATABASE_URL") or "").strip():
        _load_local_env()
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL environment variable is not set. "
            "Set it to your Neon PostgreSQL connection string before starting the app."
        )
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def _translate_sql(sql, has_params=False):
    """Translates common SQLite syntax used by app modules into PostgreSQL syntax."""
    sql = re.sub(
        r"(?is)\bSELECT\s+name\s+FROM\s+sqlite_master\s+WHERE\s+type\s*=\s*'table'\s+AND\s+name\s*=\s*\?",
        "SELECT table_name AS name FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = LOWER(?)",
        sql,
    )
    sql = re.sub(
        r"(?is)\bFROM\s+sqlite_master\s+WHERE\s+type\s*=\s*'table'\s+AND\s+name\s*=\s*\?",
        "FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = LOWER(?)",
        sql,
    )
    sql = re.sub(
        r"(?is)\bFROM\s+sqlite_master\s+WHERE\s+type\s*=\s*'table'\s+AND\s+name\s*=\s*'([^']+)'",
        lambda m: (
            "FROM information_schema.tables "
            f"WHERE table_schema = current_schema() AND table_name = LOWER('{m.group(1)}')"
        ),
        sql,
    )

    parts = _STR_LIT_RE.split(sql)
    for i, part in enumerate(parts):
        if i % 2 == 1:
            # Inside single-quoted SQL string literal
            if has_params:
                parts[i] = part.replace("%", "%%")
        else:
            p = re.sub(
                r"\bINTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT\b",
                "SERIAL PRIMARY KEY",
                part,
                flags=re.IGNORECASE,
            )
            p = re.sub(r"\bIFNULL\s*\(", "COALESCE(", p, flags=re.IGNORECASE)
            p = re.sub(r"\bLIKE\b", "ILIKE", p, flags=re.IGNORECASE)
            if has_params:
                p = p.replace("%", "%%").replace("?", "%s")
            parts[i] = p
    return "".join(parts)


class _Row(dict):
    """Dict-like row supporting both row['col'] and row[0] indexing like sqlite3.Row."""

    def __init__(self, columns, values):
        super().__init__(zip(columns, values))
        self._values = tuple(values)

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return self._values[key]
        return super().__getitem__(key)


class _CompatCursor:
    """Cursor wrapper providing sqlite3-compatible rows, rowcount, and lastrowid."""

    def __init__(self, cursor=None, lastrowid=None, static_rows=None, rowcount=0):
        self._cursor = cursor
        self.lastrowid = lastrowid
        self._static_rows = static_rows
        self._static_idx = 0
        if cursor is not None:
            self.rowcount = cursor.rowcount
            self._columns = [desc[0] for desc in (cursor.description or ())]
        else:
            self.rowcount = rowcount
            self._columns = []

    def _wrap(self, raw_row):
        if raw_row is None:
            return None
        return _Row(self._columns, raw_row)

    def fetchone(self):
        if self._static_rows is not None:
            if self._static_idx >= len(self._static_rows):
                return None
            row = self._static_rows[self._static_idx]
            self._static_idx += 1
            return row
        return self._wrap(self._cursor.fetchone()) if self._cursor is not None else None

    def fetchall(self):
        if self._static_rows is not None:
            rows = self._static_rows[self._static_idx:]
            self._static_idx = len(self._static_rows)
            return rows
        if self._cursor is None:
            return []
        return [self._wrap(r) for r in self._cursor.fetchall()]

    def fetchmany(self, size=None):
        if self._static_rows is not None:
            count = 1 if size is None else size
            rows = self._static_rows[self._static_idx:self._static_idx + count]
            self._static_idx += len(rows)
            return rows
        if self._cursor is None:
            return []
        raw = self._cursor.fetchmany() if size is None else self._cursor.fetchmany(size)
        return [self._wrap(r) for r in raw]

    def __iter__(self):
        while True:
            row = self.fetchone()
            if row is None:
                break
            yield row

    def close(self):
        if self._cursor is not None:
            self._cursor.close()


class _PGConnection:
    """Thin psycopg2 connection wrapper exposing sqlite3-style execute() & executemany()."""

    def __init__(self, raw_conn):
        self._conn = raw_conn
        self._has_id_cache = {}

    def _table_has_id(self, table_name):
        tname = table_name.lower()
        if tname in self._has_id_cache:
            return self._has_id_cache[tname]
        cur = self._conn.cursor()
        try:
            cur.execute(
                """SELECT 1
                   FROM information_schema.columns
                   WHERE table_schema = current_schema()
                     AND table_name = %s
                     AND column_name = 'id'""",
                (tname,),
            )
            has_id = cur.fetchone() is not None
        finally:
            cur.close()
        if has_id:
            self._has_id_cache[tname] = True
        return has_id

    def _pragma_table_info(self, table_name):
        cur = self._conn.cursor()
        try:
            cur.execute(
                """SELECT
                       c.ordinal_position - 1 AS cid,
                       c.column_name AS name,
                       UPPER(c.data_type) AS type,
                       CASE WHEN c.is_nullable = 'NO' THEN 1 ELSE 0 END AS notnull,
                       c.column_default AS dflt_value,
                       CASE WHEN EXISTS (
                           SELECT 1
                           FROM information_schema.table_constraints tc
                           JOIN information_schema.key_column_usage kcu
                             ON tc.constraint_name = kcu.constraint_name
                            AND tc.table_schema = kcu.table_schema
                           WHERE tc.constraint_type = 'PRIMARY KEY'
                             AND tc.table_schema = c.table_schema
                             AND tc.table_name = c.table_name
                             AND kcu.column_name = c.column_name
                       ) THEN 1 ELSE 0 END AS pk
                   FROM information_schema.columns c
                   WHERE c.table_schema = current_schema()
                     AND c.table_name = %s
                   ORDER BY c.ordinal_position""",
                (table_name.lower(),),
            )
            cols = [desc[0] for desc in (cur.description or ())]
            rows = [_Row(cols, r) for r in cur.fetchall()]
        finally:
            cur.close()
        return _CompatCursor(static_rows=rows, rowcount=len(rows))

    def raw_execute(self, sql, params=None):
        """Executes native PostgreSQL SQL directly using %s placeholders."""
        cur = self._conn.cursor()
        if params:
            cur.execute(sql, params)
        else:
            cur.execute(sql)
        return _CompatCursor(cur)

    def execute(self, sql, params=None):
        stripped = (sql or "").strip()
        pragma_match = _PRAGMA_TABLE_INFO_RE.match(stripped)
        if pragma_match:
            return self._pragma_table_info(pragma_match.group(1))
        if _PRAGMA_ANY_RE.match(stripped):
            return _CompatCursor(static_rows=[], rowcount=0)

        if _DDL_TABLE_RE.match(stripped):
            self._has_id_cache.clear()

        has_params = bool(params)
        pg_sql = _translate_sql(sql, has_params=has_params).rstrip().rstrip(";")

        if re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b", pg_sql, re.IGNORECASE):
            pg_sql = re.sub(
                r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b",
                "INSERT INTO",
                pg_sql,
                count=1,
                flags=re.IGNORECASE,
            )
            if not re.search(r"\bON\s+CONFLICT\b", pg_sql, re.IGNORECASE):
                pg_sql += " ON CONFLICT DO NOTHING"

        returning_id = False
        ins_match = _INSERT_INTO_RE.match(pg_sql)
        if ins_match and not re.search(r"\bRETURNING\b", pg_sql, re.IGNORECASE):
            if self._table_has_id(ins_match.group(1)):
                pg_sql += " RETURNING id"
                returning_id = True

        cur = self._conn.cursor()
        if has_params:
            cur.execute(pg_sql, params)
        else:
            cur.execute(pg_sql)

        lastrowid = None
        if returning_id:
            fetched = cur.fetchone()
            lastrowid = fetched[0] if fetched else None

        return _CompatCursor(cur, lastrowid=lastrowid)

    def executemany(self, sql, seq_of_params):
        params_list = list(seq_of_params)
        cur = self._conn.cursor()
        if not params_list:
            return _CompatCursor(cur)

        pg_sql = _translate_sql(sql, has_params=True).rstrip().rstrip(";")
        if re.match(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b", pg_sql, re.IGNORECASE):
            pg_sql = re.sub(
                r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b",
                "INSERT INTO",
                pg_sql,
                count=1,
                flags=re.IGNORECASE,
            )
            if not re.search(r"\bON\s+CONFLICT\b", pg_sql, re.IGNORECASE):
                pg_sql += " ON CONFLICT DO NOTHING"

        cur.executemany(pg_sql, params_list)
        return _CompatCursor(cur)

    def cursor(self):
        return self._conn.cursor()

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


def _open_raw_connection():
    conn = psycopg2.connect(_get_database_url(), connect_timeout=15)
    conn.autocommit = False
    return conn


def get_db():
    if "db" not in g:
        g.db = _PGConnection(_open_raw_connection())
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        if error is not None:
            try:
                db.rollback()
            except Exception:
                pass
        db.close()


def add_column_if_missing(conn, table_name, column_name, column_def):
    """Safely adds new columns to existing live databases without wiping shop data."""
    sql = """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = %s
    """
    if hasattr(conn, "raw_execute"):
        rows = conn.raw_execute(sql, (table_name.lower(),)).fetchall()
        existing = {row[0].lower() for row in rows}
    else:
        cur = conn.cursor()
        try:
            cur.execute(sql, (table_name.lower(),))
            existing = {row[0].lower() for row in cur.fetchall()}
        finally:
            cur.close()

    if column_name.lower() not in existing:
        stmt = f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def}"
        if hasattr(conn, "raw_execute"):
            conn.raw_execute(stmt)
        else:
            cur = conn.cursor()
            try:
                cur.execute(stmt)
            finally:
                cur.close()


def _init_core_schema(conn):
    conn.raw_execute("""
        CREATE TABLE IF NOT EXISTS shops (
            id SERIAL PRIMARY KEY,
            shop_name TEXT NOT NULL,
            owner_name TEXT NOT NULL,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            city_area TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)

    # Non-destructive upgrades for shops
    add_column_if_missing(conn, "shops", "address", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "shops", "latitude", "DOUBLE PRECISION")
    add_column_if_missing(conn, "shops", "longitude", "DOUBLE PRECISION")
    add_column_if_missing(conn, "shops", "place_id", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "shops", "map_source", "TEXT DEFAULT ''")

    conn.raw_execute("""
        CREATE TABLE IF NOT EXISTS items (
            id SERIAL PRIMARY KEY,
            shop_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            size TEXT DEFAULT '',
            color TEXT DEFAULT '',
            price DOUBLE PRECISION NOT NULL DEFAULT 0,
            quantity INTEGER NOT NULL DEFAULT 0,
            in_stock INTEGER NOT NULL DEFAULT 1,
            image_filename TEXT DEFAULT '',
            updated_at TEXT NOT NULL,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)

    # Non-destructive upgrades for rich catalog, trending, MRP & QR Inventory
    add_column_if_missing(conn, "items", "mrp", "DOUBLE PRECISION")
    add_column_if_missing(conn, "items", "description", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "items", "is_trending", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "items", "views_count", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_missing(conn, "items", "badge_label", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "items", "created_at", "TEXT DEFAULT ''")
    add_column_if_missing(conn, "items", "qr_token", "TEXT")
    add_column_if_missing(conn, "items", "sku_key", "TEXT DEFAULT ''")
    conn.raw_execute("UPDATE items SET created_at = updated_at WHERE created_at IS NULL OR created_at = ''")

    # Multi-photo gallery per item (1,000+ photos per shop supported)
    conn.raw_execute("""
        CREATE TABLE IF NOT EXISTS item_images (
            id SERIAL PRIMARY KEY,
            item_id INTEGER NOT NULL,
            filename TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE
        )
    """)

    # Customer reviews & 1-5 star ratings (item_id IS NULL = shop review)
    conn.raw_execute("""
        CREATE TABLE IF NOT EXISTS reviews (
            id SERIAL PRIMARY KEY,
            shop_id INTEGER NOT NULL,
            item_id INTEGER,
            reviewer_name TEXT NOT NULL,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            comment TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE,
            FOREIGN KEY (item_id) REFERENCES items (id) ON DELETE CASCADE
        )
    """)

    # Owner "New Updates" / announcements feed inside each shop storefront
    conn.raw_execute("""
        CREATE TABLE IF NOT EXISTS shop_updates (
            id SERIAL PRIMARY KEY,
            shop_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            message TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (shop_id) REFERENCES shops (id) ON DELETE CASCADE
        )
    """)

    # Contact Us & Support messages
    conn.raw_execute("""
        CREATE TABLE IF NOT EXISTS contact_messages (
            id SERIAL PRIMARY KEY,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Performance & QR Inventory uniqueness indexes
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_items_shop_id ON items (shop_id)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_items_updated ON items (updated_at)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_items_trending ON items (shop_id, is_trending)")
    conn.raw_execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_items_qr_token ON items (qr_token)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_items_sku_key ON items (shop_id, sku_key)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_item_images_item ON item_images (item_id)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_reviews_shop ON reviews (shop_id)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_reviews_item ON reviews (item_id)")
    conn.raw_execute("CREATE INDEX IF NOT EXISTS idx_shop_updates_shop ON shop_updates (shop_id)")

    if config.SEED_DEMO_SHOP:
        count = conn.raw_execute("SELECT COUNT(*) FROM shops").fetchone()[0]
        if count == 0:
            now = datetime.now().strftime("%Y-%m-%d %H:%M")
            cur = conn.execute(
                """INSERT INTO shops (shop_name, owner_name, username, password_hash, city_area, phone, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    "Sharma Garments (Demo)",
                    "Rajesh Sharma",
                    "demo_shop",
                    generate_password_hash("1234"),
                    "Main Market",
                    "9876543210",
                    now,
                ),
            )
            demo_id = cur.lastrowid
            sample_items = [
                (demo_id, "Cotton Formal Shirt", "Shirt", "M, L, XL", "White", 899, 1299, 12, 1, "", "Breathable pure cotton office wear shirt.", 1, 18, "Bestseller", now, now),
                (demo_id, "Slim Fit Denim Jeans", "Jeans", "30, 32, 34", "Dark Blue", 1499, 1999, 6, 1, "", "Stretchable comfort denim jeans.", 1, 11, "Hot", now, now),
                (demo_id, "Festive Silk Kurta", "Kurta / Ethnic", "L, XL", "Maroon", 1899, 2499, 4, 1, "", "Rich festive silk blend kurta.", 0, 5, "New", now, now),
            ]
            conn.executemany(
                """INSERT INTO items
                   (shop_id, name, category, size, color, price, mrp, quantity, in_stock, image_filename,
                    description, is_trending, views_count, badge_label, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                sample_items,
            )
            conn.execute(
                """INSERT INTO shop_updates (shop_id, title, message, created_at)
                   VALUES (?, ?, ?, ?)""",
                (demo_id, "Fresh Stock Arrived!", "New cotton shirts and stretch denim jeans now available in all sizes.", now),
            )


def init_all_dbs():
    os.makedirs(config.UPLOAD_FOLDER, exist_ok=True)
    conn = _PGConnection(_open_raw_connection())
    try:
        _init_core_schema(conn)
        for fn in _SCHEMA_INITIALIZERS:
            fn(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


