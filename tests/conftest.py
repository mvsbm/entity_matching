"""The fixtures: what pytest hands a test that names it as an argument. Both are made once for every test that runs."""

import os
from dataclasses import replace
from pathlib import Path

import pytest

from design.generate import Generated, generate, load_reference, load_spec

pytest.register_assert_rewrite("tests.helpers", "tests.fake_bigquery")  # their asserts say what differs, as a test's do

ROOT = Path(__file__).resolve().parents[1]
# a process a test starts imports this checkout's nayose: the venv's install names the checkout it was made from
os.environ["PYTHONPATH"] = os.pathsep.join([str(ROOT), *filter(None, [os.environ.get("PYTHONPATH")])])


@pytest.fixture(scope="session")
def population() -> Generated:
    """Return about 500 generated customers (df) and who they truly are (truth). The tests count on them, so what is
    drawn is fixed here: config/generator.toml's, at 400 entities and without households."""
    spec = replace(load_spec(ROOT / "config" / "generator.toml")[0], entities=400, households={})
    return generate(spec, *load_reference(ROOT / "data" / "reference"))


@pytest.fixture(scope="session")
def population_file(population: Generated, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return the population's records as a Parquet file, as a job is given them."""
    path = tmp_path_factory.mktemp("population") / "records.parquet"
    population.df.to_parquet(path, index=False)
    return path
