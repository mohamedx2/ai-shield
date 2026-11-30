"""Unit tests for the ML pipeline: cleaning, splitting, windowing, inference.

These run without the dataset and without training. They pin the decisions that
are cheap to get subtly wrong and expensive to notice: label canonicalisation,
temporal order preservation, class coverage across splits, window labelling, and
the raw-vs-scaled inference paths.
"""

from __future__ import annotations

import pytest

# The API test image is built without the ML stack (INSTALL_INFERENCE=false for
# the tests target). Skip the module there instead of aborting collection of the
# whole suite; it runs wherever numpy/pandas/torch are installed.
np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
torch = pytest.importorskip("torch")

from src.features.engineering import (  # noqa: E402

    FlowScaler,
    build_windows,
    contiguous_split,
    select_features,
)
from src.inference.detector import Detector, severity_for  # noqa: E402
from src.models.lstm import LSTMAutoencoder  # noqa: E402
from src.preprocessing.clean import LabelTaxonomy, cap_rows, clean, normalise_label  # noqa: E402

LABELS_CFG = {
    "normal": ["BENIGN"],
    "classes": {"dos": ["DoS Hulk", "DoS GoldenEye"], "port_scan": ["PortScan"]},
}


def make_taxonomy() -> LabelTaxonomy:
    return LabelTaxonomy.from_config(LABELS_CFG)


def test_normalise_label_folds_dashes_case_and_spacing():
    assert normalise_label("Web Attack \u2013 Brute Force") == normalise_label(
        "web attack -  brute force"
    )
    assert normalise_label(" BEnign ") == "benign"
    assert normalise_label(None) == ""


def test_taxonomy_maps_known_labels_and_rejects_unknown():
    taxonomy = make_taxonomy()
    assert taxonomy.canonical("BENIGN") == "normal"
    assert taxonomy.canonical("DoS Hulk") == "dos"
    assert taxonomy.canonical("PortScan") == "port_scan"
    assert taxonomy.canonical("Heartbleed") is None


def test_taxonomy_rejects_conflicting_assignment():
    with pytest.raises(ValueError):
        LabelTaxonomy.from_config({"normal": ["BENIGN"], "classes": {"dos": ["BENIGN"]}})


def test_clean_drops_non_finite_and_preserves_order():
    frame = pd.DataFrame(
        {
            "Destination Port": [80, 443, 8080, 22],
            "Flow Duration": [1.0, np.inf, 2.0, np.nan],
            "Flow Bytes/s": [10.0, 20.0, 30.0, 40.0],
            "Label": ["BENIGN", "DoS Hulk", "BENIGN", "BENIGN"],
            "source_file": ["a.csv"] * 4,
        }
    )
    cleaned, features, report = clean(frame, make_taxonomy(), "Label", seed=0)
    assert sorted(features) == ["Destination Port", "Flow Bytes/s", "Flow Duration"]
    # Rows 1 (inf) and 3 (nan) are removed; 0 and 2 survive in order.
    assert list(cleaned["Destination Port"]) == [80, 8080]
    assert report.dropped_non_finite == 2
    assert report.rows_out == 2


def test_clean_reports_unknown_labels_without_silently_keeping_them():
    frame = pd.DataFrame(
        {
            "f1": [1.0, 2.0],
            "Label": ["BENIGN", "ZeroDay"],
            "source_file": ["a.csv"] * 2,
        }
    )
    cleaned, _, report = clean(frame, make_taxonomy(), "Label", seed=0)
    assert report.dropped_unknown_label == 1
    assert "ZeroDay" in report.unknown_labels
    assert len(cleaned) == 1


def test_cap_rows_keeps_temporal_order_and_every_class():
    frame = pd.DataFrame({"label": ["normal"] * 60 + ["dos"] * 40, "row_id": range(100)})
    capped = cap_rows(frame, cap=20, seed=0)
    assert capped["row_id"].is_monotonic_increasing
    assert set(capped["label"]) == {"normal", "dos"}
    assert len(capped) <= 20


def test_contiguous_split_puts_every_class_in_every_split():
    frame = pd.DataFrame(
        {
            "label": ["normal"] * 100 + ["dos"] * 40 + ["normal"] * 100,
            "source_file": ["a.csv"] * 240,
            "x": range(240),
        }
    )
    splits = contiguous_split(frame, {"train": 0.7, "val": 0.15, "test": 0.15})
    for name, part in splits.items():
        assert set(part["label"]) == {"normal", "dos"}, name


def test_select_features_drops_constant_duplicate_and_near_constant():
    frame = pd.DataFrame(
        {
            "constant": [7.0, 7.0, 7.0, 7.0],
            "mostly_zero": [0.0, 0.0, 0.0, 1.0],
            "signal": [1.0, 2.0, 3.0, 4.0],
            "signal_copy": [1.0, 2.0, 3.0, 4.0],
        }
    )
    kept, dropped = select_features(
        frame,
        ["constant", "mostly_zero", "signal", "signal_copy"],
        max_mode_fraction=0.7,
    )
    assert kept == ["signal"]
    assert dropped == {
        "constant": "constant",
        "mostly_zero": "near-constant",
        "signal_copy": "duplicate",
    }


def test_build_windows_labels_any_attack():
    scaled = np.arange(30, dtype=np.float32).reshape(10, 3)
    is_attack = np.array([False] * 5 + [True] * 5)
    class_ids = np.array([0] * 5 + [1] * 5)
    windows = build_windows(scaled, is_attack, class_ids, ("normal", "dos"), length=4, stride=2)
    assert list(windows.is_attack) == [False, True, True, True]
    assert list(windows.class_ids) == [0, 1, 1, 1]
    assert windows.sequences.shape == (4, 4, 3)


def test_severity_bands():
    assert severity_for(0.0) == "LOW"
    assert severity_for(0.30) == "MEDIUM"
    assert severity_for(0.60) == "HIGH"
    assert severity_for(0.95) == "CRITICAL"


def test_detector_scaled_path_matches_batched_error():
    rng = np.random.default_rng(0)
    columns = ["a", "b", "c"]
    train = pd.DataFrame(rng.random((64, 3)) * 10.0, columns=columns)
    scaler = FlowScaler.fit(train, kind="standard", clip_quantile=0.999)

    model = LSTMAutoencoder(n_features=3, hidden_size=8, latent_size=4)
    detector = Detector(
        autoencoder=model,
        classifier=None,
        scaler=scaler,
        class_names=("normal", "dos"),
        threshold=0.5,
        error_scale=1.0,
        model_version="test",
        sequence_length=30,
    )

    window = rng.random((30, 3)).astype(np.float32)
    result = detector.score_scaled(window)
    expected_error = float(model.reconstruction_error(torch.from_numpy(window).unsqueeze(0)).item())
    assert result.reconstruction_error == pytest.approx(expected_error, rel=1e-4)

    # Invariant: score(raw) == score_scaled(transform(raw)), i.e. the raw path
    # scales exactly once. Passing an already-scaled window to score() would
    # scale twice and produce a different error.
    raw = pd.DataFrame(window.astype(np.float64), columns=columns)
    scaled_once = scaler.transform(raw)
    assert detector.score(raw).reconstruction_error == pytest.approx(
        detector.score_scaled(scaled_once).reconstruction_error, rel=1e-4
    )
