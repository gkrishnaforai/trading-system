"""Database connection and utilities (Postgres-only)."""
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ResourceClosedError
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from contextlib import contextmanager
from typing import Optional, Dict, Any, List, Union, Tuple
from pathlib import Path
import os
import re

import asyncpg

from app.config import settings

logger = logging.getLogger(__name__)


class Database:
    """Database connection manager"""
    
    def __init__(self):
        self.engine = None
        self.async_engine = None
        self.session_factory = None
        
    def initialize(self):
        """Initialize database connection"""
        db_url = settings.database_url

        if db_url.startswith("sqlite") or db_url.startswith("file:"):
            raise ValueError("SQLite is no longer supported. Configure DATABASE_URL for PostgreSQL.")

        pool_size = int(os.getenv("DB_POOL_SIZE", "5"))
        max_overflow = int(os.getenv("DB_MAX_OVERFLOW", "5"))
        pool_timeout = int(os.getenv("DB_POOL_TIMEOUT_SECONDS", "30"))
        self.engine = create_engine(
            db_url,
            echo=False,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_pre_ping=True,
        )
        async_url = db_url.replace("postgresql://", "postgresql+asyncpg://")
        self.async_engine = create_async_engine(
            async_url,
            echo=False,
            pool_size=pool_size,
            max_overflow=max_overflow,
            pool_timeout=pool_timeout,
            pool_pre_ping=True,
        )
        logger.info("✅ Connected to PostgreSQL database")
        
        self.session_factory = sessionmaker(bind=self.engine)
    
    @contextmanager
    def get_session(self):
        """Get database session (context manager)"""
        if self.session_factory is None:
            self.initialize()
        session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            pgcode = getattr(getattr(e, "orig", None), "pgcode", None)
            if pgcode == "42P01":
                logger.warning(f"Database session warning (undefined table): {e}")
            else:
                logger.exception(f"Database session error: {e}")
            raise
        finally:
            session.close()
    
    def execute_query(self, query: str, params: Optional[Union[Dict[str, Any], List[Any], Tuple[Any, ...]]] = None) -> List[Dict[str, Any]]:
        """Execute a SELECT query and return results"""
        with self.get_session() as session:
            sql, named = self._normalize_params(query, params)
            result = session.execute(text(sql), named)
            try:
                rows = result.fetchall()
            except ResourceClosedError:
                # Some statements (DDL or driver-specific commands) don't return rows.
                # Keep this method safe so callers that use execute_query for CREATE TABLE won't crash.
                return []
            # Convert to list of dicts
            if rows:
                columns = result.keys()
                return [dict(zip(columns, row)) for row in rows]
            return []

    def execute_query_positional(self, query: str, params: List[Any]) -> List[Dict[str, Any]]:
        """Execute a SELECT query using $1/$2 positional placeholders."""
        sql, named = self._convert_positional_sql(query, params)
        return self.execute_query(sql, named)
    
    def execute_update(self, query: str, params: Optional[Union[Dict[str, Any], List[Any], Tuple[Any, ...]]] = None) -> int:
        """Execute an INSERT/UPDATE/DELETE query"""
        with self.get_session() as session:
            sql, named = self._normalize_params(query, params)
            result = session.execute(text(sql), named)
            session.commit()
            return result.rowcount

    def execute_update_positional(self, query: str, params: List[Any]) -> int:
        """Execute an INSERT/UPDATE/DELETE using $1/$2 positional placeholders."""
        sql, named = self._convert_positional_sql(query, params)
        return self.execute_update(sql, named)
    
    def execute_many(self, query: str, params_list: List[Dict[str, Any]]) -> int:
        """Execute multiple queries with different parameters"""
        # Validate that all items are dictionaries
        if not isinstance(params_list, list):
            raise ValueError(f"params_list must be a list, got {type(params_list)}")
        
        for i, item in enumerate(params_list):
            if not isinstance(item, dict):
                raise ValueError(f"List argument must consist only of dictionaries. Item {i} is {type(item)}: {item}")
        
        with self.get_session() as session:
            result = session.execute(text(query), params_list)
            session.commit()
            return result.rowcount
    
    def close(self):
        """Close database connections"""
        if self.engine:
            self.engine.dispose()
        if self.async_engine:
            # Async engine cleanup would be done with async context
            pass
        logger.info("Database connections closed")

    def _convert_positional_sql(self, query: str, params: List[Any]) -> (str, Dict[str, Any]):
        """Convert a SQL query using $1/$2 positional placeholders to SQLAlchemy bind params."""
        named_params = {}
        for i, param in enumerate(params, start=1):
            named_params[f"param_{i}"] = param
            query = re.sub(rf"\${i}", f":param_{i}", query)
        return query, named_params

    def _convert_percent_sql(self, query: str, params: List[Any]) -> (str, Dict[str, Any]):
        named_params: Dict[str, Any] = {}
        sql = query
        for i, param in enumerate(params, start=1):
            key = f"param_{i}"
            if "%s" not in sql:
                raise ValueError("Not enough %s placeholders for positional params")
            named_params[key] = param
            sql = sql.replace("%s", f":{key}", 1)
        if "%s" in sql:
            raise ValueError("Too many %s placeholders for positional params")
        return sql, named_params

    def _normalize_params(
        self,
        query: str,
        params: Optional[Union[Dict[str, Any], List[Any], Tuple[Any, ...]]],
    ) -> (str, Dict[str, Any]):
        if params is None:
            return query, {}
        if isinstance(params, dict):
            return query, params
        if isinstance(params, (list, tuple)):
            params_list = list(params)
            if re.search(r"\$\d+", query):
                return self._convert_positional_sql(query, params_list)
            if "%s" in query:
                return self._convert_percent_sql(query, params_list)
            raise ValueError("Positional params provided but query has no $1/$2 or %s placeholders")
        raise ValueError(f"Invalid params type: {type(params)}")


# Global database instance
db = Database()


def run_migrations():
    """Run database migrations from SQL files"""
    project_root = Path(__file__).resolve().parent.parent.parent
    migrations_dir = project_root / "supabase" / "migrations"
    if not migrations_dir.exists():
        migrations_dir = project_root / "db" / "migrations_postgres"

    if not migrations_dir.exists():
        # Docker image layout: WORKDIR=/app, code in /app/app
        docker_supabase = Path("/app/supabase/migrations")
        docker_pg = Path("/app/db/migrations_postgres")
        if docker_supabase.exists():
            migrations_dir = docker_supabase
        elif docker_pg.exists():
            migrations_dir = docker_pg

    if not migrations_dir.exists():
        logger.warning(f"Postgres migrations directory not found: {migrations_dir}")
        return

    migration_files = sorted([p.name for p in migrations_dir.glob("*.sql")])
    if not migration_files:
        logger.info("No Postgres migrations found")
        return

    # Ensure migration tracking table exists (+ content hash for drift
    # detection — a file edited AFTER apply must be caught, not
    # silently skipped: appended statements never ran)
    db.execute_update(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
          migration_name TEXT PRIMARY KEY,
          applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    db.execute_update(
        "ALTER TABLE schema_migrations"
        " ADD COLUMN IF NOT EXISTS content_sha TEXT")

    try:
        applied = db.execute_query(
            "SELECT migration_name, content_sha FROM schema_migrations")
    except Exception as e:
        # If a legacy/incompatible schema_migrations table exists, reset it.
        # This is safe for non-production environments and avoids crashing startup.
        logger.warning(f"schema_migrations table incompatible, resetting: {e}")
        db.execute_update("DROP TABLE IF EXISTS schema_migrations")
        db.execute_update(
            """
            CREATE TABLE schema_migrations (
              migration_name TEXT PRIMARY KEY,
              applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              content_sha TEXT
            )
            """
        )
        applied = []

    applied_map = {row["migration_name"]: row.get("content_sha")
                   for row in applied}

    import hashlib
    report: dict[str, Any] = {"applied": len(applied_map),
                              "failed": [], "drifted": []}

    logger.info("📝 Running Postgres migrations...")
    for migration_file in migration_files:
        migration_path = migrations_dir / migration_file
        try:
            sql = migration_path.read_text()
        except Exception as e:
            logger.error(f"❌ Cannot read migration {migration_file}: {e}")
            report["failed"].append(migration_file)
            continue
        sha = hashlib.sha1(sql.encode()).hexdigest()
        if migration_file in applied_map:
            known = applied_map[migration_file]
            if known is None:
                # applied before hashing existed — backfill so future
                # edits are caught
                db.execute_update(
                    "UPDATE schema_migrations SET content_sha=:s"
                    " WHERE migration_name=:n",
                    {"s": sha, "n": migration_file})
            elif known != sha:
                report["drifted"].append(migration_file)
                logger.error(
                    f"❌ Migration {migration_file} changed since apply"
                    " — appended statements NEVER RAN. Ship a new"
                    " migration file instead of editing applied ones.")
            continue
        try:
            with db.get_session() as session:
                try:
                    # raw DBAPI cursor — text() would parse ':40' inside
                    # JSON literals as bindparams, and exec_driver_sql's
                    # implicit params make psycopg2 %-interpolate seed
                    # data ('100%'). cursor() with no params does neither.
                    conn = session.connection()
                    cur = conn._dbapi_connection.cursor()
                    try:
                        for stmt in _split_sql_statements(sql):
                            cur.execute(stmt)
                    finally:
                        cur.close()
                    session.commit()
                    logger.info(f"✅ Applied migration {migration_file}")

                    # Record as applied
                    db.execute_update(
                        """
                        INSERT INTO schema_migrations
                            (migration_name, content_sha)
                        VALUES (:migration_name, :sha)
                        ON CONFLICT (migration_name) DO NOTHING
                        """,
                        {"migration_name": migration_file, "sha": sha},
                    )
                    report["applied"] += 1
                except Exception as e:
                    logger.error(f"❌ Failed to apply migration {migration_file}: {e}")
                    session.rollback()
                    raise
        except Exception as e:
            report["failed"].append(migration_file)
            logger.error(f"❌ Error applying migration {migration_file}: {e}")

    db.migration_report = report


def _split_sql_statements(sql: str) -> List[str]:
    """Split a SQL migration file into executable statements.

    Removes line comments and splits on semicolons — but ONLY on
    semicolons outside string literals and dollar-quoted bodies. A
    naive split corrupts any statement whose text contains ';'
    (e.g. a job_definitions purpose string), producing unterminated
    literals and silently-never-applied migrations.
    """
    cleaned_lines: List[str] = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("--"):
            continue
        cleaned_lines.append(line)

    cleaned_sql = "\n".join(cleaned_lines)
    statements: List[str] = []
    buf: List[str] = []
    i, n = 0, len(cleaned_sql)
    while i < n:
        ch = cleaned_sql[i]
        two = cleaned_sql[i:i + 2]
        if two == "--":
            # line comment → skip to newline. Comments can contain ';'
            # and quotes — neither may delimit or open a literal.
            j = cleaned_sql.find("\n", i)
            i = n if j == -1 else j + 1
            continue
        if two == "/*":
            j = cleaned_sql.find("*/", i + 2)
            i = n if j == -1 else j + 2
            continue
        if ch == "'":
            # single-quoted literal — copy through, honoring '' escapes
            buf.append(ch)
            i += 1
            while i < n:
                buf.append(cleaned_sql[i])
                if cleaned_sql[i] == "'":
                    if i + 1 < n and cleaned_sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue
        m = re.match(r"\$[A-Za-z_0-9]*\$", cleaned_sql[i:])
        if m:
            # dollar-quoted body ($tag$ ... $tag$) — copy verbatim
            tag = m.group(0)
            end = cleaned_sql.find(tag, i + len(tag))
            if end == -1:
                buf.append(cleaned_sql[i:])
                i = n
                break
            buf.append(cleaned_sql[i:end + len(tag)])
            i = end + len(tag)
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def init_database():
    """Initialize database connection and run migrations"""
    db.initialize()
    run_migrations()
    return db


def get_db():
    """FastAPI dependency for database connection"""
    return db

