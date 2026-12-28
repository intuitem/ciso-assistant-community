import numpy as np
import pytest

from crq.utils import run_combined_simulation, simulate_portfolio_annual_losses

SCENARIOS = {
    "frequent": {"probability": 0.5, "lower_bound": 1_000, "upper_bound": 50_000},
    "rare": {"probability": 0.05, "lower_bound": 100_000, "upper_bound": 2_000_000},
    "never": {"probability": 0, "lower_bound": 1_000, "upper_bound": 2_000},
}


def test_portfolio_losses_follow_scenario_parameters():
    params = [{"name": name, **values} for name, values in SCENARIOS.items()]
    results = simulate_portfolio_annual_losses(params, 100_000, random_seed=42)

    for name in ("frequent", "rare"):
        hits = results[name][results[name] > 0]
        scenario = SCENARIOS[name]
        assert len(hits) / 100_000 == pytest.approx(scenario["probability"], rel=0.05)
        assert np.mean(hits <= scenario["lower_bound"]) == pytest.approx(0.05, abs=0.02)
        assert np.mean(hits <= scenario["upper_bound"]) == pytest.approx(0.95, abs=0.02)
    assert not results["never"].any()

    both = np.mean((results["frequent"] > 0) & (results["rare"] > 0))
    assert both == pytest.approx(0.5 * 0.05, abs=0.005)
    np.testing.assert_allclose(
        results["Portfolio_Total"], sum(results[name] for name in SCENARIOS)
    )


def test_combined_simulation_is_reproducible():
    first, second = (
        run_combined_simulation(SCENARIOS, random_seed=42, loss_threshold=100_000)[
            "Portfolio_Total"
        ]
        for _ in range(2)
    )

    assert first["metrics"] == second["metrics"]
    assert first["loss"] == second["loss"]
    assert first["metrics"]["prob_above_threshold"] > 0
