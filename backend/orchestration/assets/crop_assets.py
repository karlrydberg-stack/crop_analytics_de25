import os
import shutil
import subprocess
from pathlib import Path

from dagster import asset

from backend.setup_db import setup_db
from backend.ingestion.pipeline import run_pipeline
from backend.transformations.clean_crops import main as clean_crops


PROJECT_ROOT = Path(__file__).resolve().parents[3]
DBT_PROJECT_DIR = PROJECT_ROOT / "backend" / "dbt"
DBT_PROFILES_DIR = PROJECT_ROOT / "backend" / "docker" / "dbt"

@asset
def database_setup(context):
    """Create schemas and the read-only users (safe to repeat)."""
    setup_db()
    context.log.info("Database setup completed.")

@asset
def raw_crops(context, database_setup):
    """Ingest the source CSV into PostgreSQL staging."""

    context.log.info("Starting dlt ingestion.")

    load_info = run_pipeline()

    context.log.info("dlt ingestion completed.")
    context.log.info(str(load_info))


@asset
def cleaned_crops(context, raw_crops):
    """Clean staging data and load it into cleaned.crops."""

    context.log.info("Starting crop data transformation.")

    clean_crops()

    context.log.info("Cleaning and loading completed.")


def run_dbt_command(context, command):
    """Execute a dbt CLI command and capture its output."""

    dbt_executable = shutil.which("dbt")

    if dbt_executable is None:
        raise RuntimeError(
            "Could not find dbt executable. "
            "Make sure dbt is installed in the active environment."
        )

    # Tell dbt where profiles.yml is, unless it's already set (Docker sets it)
    env = os.environ.copy()
    env.setdefault("DBT_PROFILES_DIR", str(DBT_PROFILES_DIR))

    result = subprocess.run(
        [dbt_executable, *command],
        cwd=DBT_PROJECT_DIR,
        capture_output=True,
        text=True,
        env=env,
    )

    if result.stdout:
        context.log.info(result.stdout)

    if result.stderr:
        context.log.info(result.stderr)

    if result.returncode != 0:
        raise RuntimeError(
            f"dbt {' '.join(command)} failed "
            f"with exit code {result.returncode}"
        )


@asset
def warehouse_models(context, cleaned_crops):
    """Build the dbt warehouse models."""

    context.log.info("Reloading dbt seeds (full refresh, so new seed columns are picked up).")
    run_dbt_command(context, ["seed", "--full-refresh"])

    context.log.info("Starting dbt build.")
    run_dbt_command(context, ["build"])

    context.log.info("dbt models built successfully.")


@asset
def warehouse_tests(context, warehouse_models):
    """Run dbt data quality tests."""

    context.log.info("Starting dbt tests.")

    run_dbt_command(context, ["test"])

    context.log.info("All dbt tests passed.")
