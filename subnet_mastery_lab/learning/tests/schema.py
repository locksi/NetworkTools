"""Migration tests rewind the database; this brings every app back to the latest schema."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor


def restore_latest():
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())
