from django.core.management.base import BaseCommand
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.recorder import MigrationRecorder


class Command(BaseCommand):
    help = (
        "On a database with no migration history, create the schema straight from the "
        "final migration state and record every migration as applied. Replaying "
        "hundreds of migrations takes minutes; this takes about a second. "
        "Does nothing on an existing database. Run `migrate` afterwards."
    )

    def add_arguments(self, parser):
        parser.add_argument("--database", default=DEFAULT_DB_ALIAS)

    def handle(self, *args, database, **options):
        connection = connections[database]
        recorder = MigrationRecorder(connection)
        if recorder.has_table():
            self.stdout.write("Migration history found, nothing to bootstrap.")
            return

        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        # Only valid while no migration touches the DB outside its model state (RunSQL,
        # SeparateDatabaseAndState) or seeds rows startup() does not recreate; CI diffs this
        # path against a full replay to keep that true.
        state_apps = executor.loader.project_state().apps
        models = [
            m
            for m in state_apps.get_models()
            if m._meta.managed and not m._meta.proxy and not m._meta.swapped
        ]

        # One atomic schema editor: a crash leaves no django_migrations table, so the next
        # boot retries cleanly (or falls back to a normal replay).
        with connection.schema_editor() as editor:
            for model in models:
                editor.create_model(model)  # also creates auto-created M2M tables
            editor.create_model(recorder.Migration)
            for migration, _ in plan:
                executor.record_migration(migration.app_label, migration.name)

        self.stdout.write(
            f"Bootstrapped {len(models)} tables and {len(plan)} migrations."
        )
