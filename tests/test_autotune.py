from edge import autotune, smoke
from edge.config import ROOT
from edge.preflight import collect


def test_mock_profiles_recommend_without_inventing_a_winner():
    fixture = ROOT / "tests/fixtures/realme.json"
    device = collect(fixture)
    for ram, expected in [
        (None, [None] * 3),
        (2700, [True, False, False]),
        (4000, [True, True, False]),
        (5000, [True] * 3),
    ]:
        device["available_ram_mb"] = ram
        data = autotune.run(device, "qwen3-1.7b", 1, fixture)
        assert data["mode"] == "SIMULATED"
        assert [m["fits_estimate"] for m in data["recommendations"]] == expected
        assert data["best"] is None and data["comparisons"] == []


def test_rank_uses_median_and_excludes_failed_or_missing_timings():
    def samples(values, success=True):
        return [dict(tokens_per_second=value, latency_s=1.0, success=success) for value in values]

    rows = [
        dict(threads=2, requests=samples([1, 10, 15])),
        dict(threads=4, requests=samples([11, 12, 18])),
        dict(threads=6, requests=samples([99, None])),
        dict(threads=8, requests=samples([99], False)),
    ]
    assert autotune.rank(rows)["threads"] == 4
    assert autotune.rank(rows[2:]) is None


def test_smoke_fails_on_non_android_without_install_or_inference(monkeypatch):
    fixture = ROOT / "tests/fixtures/realme.json"
    monkeypatch.setattr(smoke, "collect", lambda: {**collect(fixture), "android_sdk": None})
    result = smoke.run()
    assert result["Device"]["status"] == "FAIL"
    assert result["Model"]["status"] == "SKIP"
    assert result["Local inference"]["status"] == "SKIP"
