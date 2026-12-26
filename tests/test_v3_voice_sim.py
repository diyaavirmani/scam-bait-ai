"""P1-9: scripts/sim_calls.py at 10 simultaneous calls (real bridge, real orchestrator, fake providers, temp SQLite)."""
import importlib.util
import pathlib


def _load():
    path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "sim_calls.py"
    spec = importlib.util.spec_from_file_location("sim_calls", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_sim_ten_calls(tmp_path):
    sim = _load()
    result = await sim.run_sim(10, tmp_path)
    assert result["ok"], (result["checks"], result["errors"])
    assert result["sessions"] == 10 and result["orphan_tasks"] == 0
    assert result["persona_delivery"].get("interrupted", 0) >= 1 and result["persona_delivery"].get("played", 0) > 0
    assert result["max_outbox_peak"] <= 500 and result["clears_sent"] >= 1
    summary = {"label": sim.LABEL, "machine": sim.machine()}
    assert summary["label"] == "synthetic simulation, not telephone capacity"
    assert set(summary["machine"]) == {"platform", "python", "cpu_count"}
