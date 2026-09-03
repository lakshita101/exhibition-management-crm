"""Guarded one-time copy from the current SQLite/PostgreSQL DB to PostgreSQL.

The target must be empty. The script creates the current Alembic schema first,
copies common columns in dependency order inside one transaction, resets PostgreSQL
sequences, and records the Alembic revision. It never deletes source data.
"""
import argparse
import os
import subprocess
import sys

from sqlalchemy import MetaData, and_, create_engine, func, inspect, select, text


def suspend_foreign_keys(connection):
    """Temporarily remove target FKs without requiring PostgreSQL superuser rights.

    Managed PostgreSQL services such as Render do not permit changing
    ``session_replication_role``.  The migration user owns the application
    schema, so it can remove and recreate its FK constraints transactionally.
    If copying, verification, or constraint recreation fails, PostgreSQL rolls
    the entire transaction back and restores the original empty schema.
    """
    constraints = connection.execute(text("""
        SELECT namespace.nspname AS schema_name,
               relation.relname AS table_name,
               constraint_record.conname AS constraint_name,
               pg_get_constraintdef(constraint_record.oid) AS definition
        FROM pg_constraint AS constraint_record
        JOIN pg_class AS relation ON relation.oid = constraint_record.conrelid
        JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
        WHERE constraint_record.contype = 'f'
          AND namespace.nspname = current_schema()
        ORDER BY namespace.nspname, relation.relname, constraint_record.conname
    """)).mappings().all()
    quote = connection.dialect.identifier_preparer.quote
    for item in constraints:
        table_name = f"{quote(item['schema_name'])}.{quote(item['table_name'])}"
        connection.execute(text(
            f"ALTER TABLE {table_name} DROP CONSTRAINT {quote(item['constraint_name'])}"
        ))
    return [dict(item) for item in constraints]


def restore_foreign_keys(connection, constraints):
    quote = connection.dialect.identifier_preparer.quote
    for item in constraints:
        table_name = f"{quote(item['schema_name'])}.{quote(item['table_name'])}"
        connection.execute(text(
            f"ALTER TABLE {table_name} ADD CONSTRAINT {quote(item['constraint_name'])} "
            f"{item['definition']}"
        ))


def verify_foreign_keys(connection, metadata):
    """Fail the transaction if any copied foreign-key value has no parent row."""
    violations = []
    for table in metadata.tables.values():
        if table.name == "alembic_version":
            continue
        for constraint in table.foreign_key_constraints:
            elements = list(constraint.elements)
            if not elements:
                continue
            parent = elements[0].column.table
            child_alias = table.alias("child")
            parent_alias = parent.alias("parent")
            joins = [
                child_alias.c[element.parent.name] == parent_alias.c[element.column.name]
                for element in elements
            ]
            populated = and_(*[child_alias.c[element.parent.name].is_not(None) for element in elements])
            missing = parent_alias.c[elements[0].column.name].is_(None)
            count = connection.execute(
                select(func.count())
                .select_from(child_alias.outerjoin(parent_alias, and_(*joins)))
                .where(populated, missing)
            ).scalar_one()
            if count:
                columns = ", ".join(element.parent.name for element in elements)
                violations.append(f"{table.name}({columns}) -> {parent.name}: {count} orphan row(s)")
    if violations:
        raise RuntimeError("Foreign-key verification failed: " + "; ".join(violations))


def source_foreign_key_violations(connection, source_metadata, target_metadata):
    """Validate source values against the stricter current production schema."""
    violations = []
    for target_table in target_metadata.tables.values():
        if target_table.name == "alembic_version" or target_table.name not in source_metadata.tables:
            continue
        child = source_metadata.tables[target_table.name]
        for constraint in target_table.foreign_key_constraints:
            elements = list(constraint.elements)
            if not elements:
                continue
            parent_name = elements[0].column.table.name
            if parent_name not in source_metadata.tables:
                continue
            parent = source_metadata.tables[parent_name]
            child_columns = [element.parent.name for element in elements]
            parent_columns = [element.column.name for element in elements]
            if any(name not in child.c for name in child_columns) or any(name not in parent.c for name in parent_columns):
                continue
            child_alias = child.alias("source_child")
            parent_alias = parent.alias("source_parent")
            joins = [
                child_alias.c[child_name] == parent_alias.c[parent_name]
                for child_name, parent_name in zip(child_columns, parent_columns)
            ]
            populated = and_(*[child_alias.c[name].is_not(None) for name in child_columns])
            missing = parent_alias.c[parent_columns[0]].is_(None)
            count = connection.execute(
                select(func.count())
                .select_from(child_alias.outerjoin(parent_alias, and_(*joins)))
                .where(populated, missing)
            ).scalar_one()
            if count:
                violations.append(
                    f"{target_table.name}({', '.join(child_columns)}) -> {parent_name}: {count} orphan row(s)"
                )
    return violations


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=os.getenv("SOURCE_DATABASE_URL"))
    parser.add_argument("--target", default=os.getenv("TARGET_DATABASE_URL"))
    parser.add_argument("--execute", action="store_true", help="perform the copy; otherwise run preflight only")
    return parser.parse_args()


def main():
    args = parse_args()
    if not args.source or not args.target:
        raise SystemExit("Set SOURCE_DATABASE_URL and TARGET_DATABASE_URL or pass --source and --target")
    if args.source == args.target:
        raise SystemExit("Source and target databases must be different")
    if not args.target.startswith(("postgresql://", "postgresql+psycopg2://")):
        raise SystemExit("The target must be PostgreSQL")

    source_engine = create_engine(args.source)
    target_engine = create_engine(args.target)
    source_tables = set(inspect(source_engine).get_table_names())
    target_tables = set(inspect(target_engine).get_table_names()) - {"alembic_version"}
    nonempty = []
    with target_engine.connect() as connection:
        for table in target_tables:
            if connection.execute(text(f'SELECT 1 FROM "{table}" LIMIT 1')).first():
                nonempty.append(table)
    if nonempty:
        raise SystemExit(f"Target is not empty; refusing to overwrite tables: {', '.join(sorted(nonempty))}")
    print(f"Preflight passed: {len(source_tables)} source tables; empty PostgreSQL target.")
    if not args.execute:
        print("No data changed. Re-run with --execute after taking and verifying a source backup.")
        return

    migration_env = dict(os.environ, DATABASE_URL=args.target, APP_ENV="development")
    subprocess.run([sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
                   check=True, env=migration_env)
    source_meta = MetaData(); source_meta.reflect(bind=source_engine)
    target_meta = MetaData(); target_meta.reflect(bind=target_engine)
    with source_engine.connect() as source:
        source_violations = source_foreign_key_violations(source, source_meta, target_meta)
    if source_violations:
        raise SystemExit(
            "Source integrity preflight failed. Reconcile these legacy references in a reviewed "
            "source backup before production migration: " + "; ".join(source_violations)
        )
    copied = {}
    with source_engine.connect() as source, target_engine.begin() as target:
        # The live schema contains intentional circular references (for example,
        # bookings <-> quotations/invoices and designs <-> final versions).  A
        # Managed PostgreSQL users cannot change session_replication_role.
        # Remove only FK constraints transactionally, copy all related rows,
        # verify every relationship explicitly, and restore the constraints
        # before commit.
        foreign_keys = suspend_foreign_keys(target)
        for target_table in target_meta.sorted_tables:
            if target_table.name == "alembic_version" or target_table.name not in source_meta.tables:
                continue
            source_table = source_meta.tables[target_table.name]
            common = [column.name for column in target_table.columns if column.name in source_table.columns]
            rows = [dict(row._mapping) for row in source.execute(select(*(source_table.c[name] for name in common)))]
            if rows:
                target.execute(target_table.insert(), rows)
            copied[target_table.name] = len(rows)
            target_count = target.execute(select(func.count()).select_from(target_table)).scalar_one()
            if target_count != len(rows):
                raise RuntimeError(
                    f"Row-count verification failed for {target_table.name}: "
                    f"source={len(rows)}, target={target_count}"
                )
        verify_foreign_keys(target, target_meta)
        restore_foreign_keys(target, foreign_keys)
        for table in target_meta.sorted_tables:
            if "id" not in table.c or table.name == "alembic_version":
                continue
            sequence = target.execute(text("SELECT pg_get_serial_sequence(:table_name, 'id')"),
                                      {"table_name": table.name}).scalar()
            if sequence:
                maximum = target.execute(select(func.max(table.c.id))).scalar() or 0
                target.execute(text("SELECT setval(CAST(:sequence AS regclass), :value, :called)"),
                               {"sequence": sequence, "value": max(maximum, 1), "called": bool(maximum)})
    print("Migration completed and row counts verified: " +
          ", ".join(f"{name}={count}" for name, count in sorted(copied.items())))


if __name__ == "__main__":
    main()
