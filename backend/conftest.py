import io

import pytest


@pytest.fixture(scope="session")
def django_db_modify_db_settings(
    django_db_modify_db_settings, django_db_use_migrations
):
    """Fresh test databases take the fresh-install fast path (see startup.sh):
    bootstrap_schema builds the final schema at once, then migrate only seeds."""
    from django.core import management

    from library import starters

    real_call_command = management.call_command

    def call_command(name, *args, **kwargs):
        # create_test_db's migrate is the only run_syncdb=True call; nothing to
        # bootstrap when --nomigrations builds tables straight from the models
        if name == "migrate" and kwargs.get("run_syncdb") and django_db_use_migrations:
            real_call_command(
                "bootstrap_schema",
                database=kwargs.get("database", "default"),
                stdout=io.StringIO(),
            )
        return real_call_command(name, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(management, "call_command", call_command)
        # A new install loads the forms of its modules: tests load those they need.
        mp.setattr(starters, "STARTERS", {})
        yield


@pytest.fixture
def autocommit_hooks(db, monkeypatch):
    """on_commit callbacks behave as under transaction=True, inside the test's
    rollback transaction: they run at once outside any atomic block, when the
    outermost block exits cleanly, never after a rollback. Spares transaction=True's
    teardown, which flushes every table and re-runs startup() for each test."""
    from django.db import connection
    from django.db.backends.base.base import BaseDatabaseWrapper
    from django.db.transaction import Atomic

    depth = len(connection.savepoint_ids)  # the test's own atomic blocks
    queued_before = list(connection.run_on_commit)  # never ran, and still won't
    real_on_commit, real_exit = BaseDatabaseWrapper.on_commit, Atomic.__exit__

    def run(func, robust):
        try:
            func()
        except Exception:
            if not robust:
                raise

    def on_commit(self, func, robust=False):
        if len(self.savepoint_ids) > depth:
            return real_on_commit(self, func, robust)
        run(func, robust)

    def exit_(self, exc_type, exc_value, traceback):
        result = real_exit(self, exc_type, exc_value, traceback)
        if len(connection.savepoint_ids) == depth:
            pending = [e for e in connection.run_on_commit if e not in queued_before]
            connection.run_on_commit = queued_before[:]
            if exc_type is None and not connection.needs_rollback:
                for _, func, robust in pending:
                    run(func, robust)
        return result

    monkeypatch.setattr(BaseDatabaseWrapper, "on_commit", on_commit)
    monkeypatch.setattr(Atomic, "__exit__", exit_)


@pytest.fixture(autouse=True)
def _cold_feature_flags_cache():
    """Test-DB rollbacks don't fire post_save, so a flags dict cached by one
    test would otherwise leak into the next; every test starts cold."""
    from global_settings.utils import clear_feature_flags_cache

    clear_feature_flags_cache()
    yield


@pytest.fixture
def mcp_on(db, monkeypatch):
    monkeypatch.setattr("iam.mcp_access.has_shared_cache", lambda: True)
    from global_settings.models import GlobalSettings
    from global_settings.utils import clear_feature_flags_cache

    settings_row, _ = GlobalSettings.objects.get_or_create(
        name=GlobalSettings.Names.FEATURE_FLAGS, defaults={"value": {}}
    )
    settings_row.value = {**(settings_row.value or {}), "mcp": True}
    settings_row.save()
    clear_feature_flags_cache()


@pytest.fixture
def mcp_write_on(mcp_on):
    from global_settings.models import GlobalSettings
    from global_settings.utils import clear_feature_flags_cache

    settings_row = GlobalSettings.objects.get(name=GlobalSettings.Names.FEATURE_FLAGS)
    settings_row.value = {**settings_row.value, "mcp_write": True}
    settings_row.save()
    clear_feature_flags_cache()
