from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sklearn.cross_decomposition import PLSRegression

from soil_mir.services import fixed_comparison as fc


def test_loso_matches_separate_pls_fits():
    rng = np.random.default_rng(234)
    x = rng.normal(size=(14, 23))
    y = rng.uniform(0.1, 4, len(x))
    path, _ = fc.loso(x, y, "log", 5)
    for i in range(len(x)):
        train = np.arange(len(y)) != i
        for r in range(1, 6):
            model = PLSRegression(n_components=r, scale=False).fit(x[train], np.log1p(y[train]))
            expected = np.expm1(model.predict(x[[i]]).item())
            assert path[r - 1, i] == pytest.approx(expected, abs=1e-8)


def test_shared_grid_and_pairing(monkeypatch):
    rng = np.random.default_rng(13)
    scans = rng.normal(size=(9, 101))

    def source(rep, step):
        ids = np.repeat(np.arange(9), rep)[::-1]
        return SimpleNamespace(
            sample_ids=ids,
            y=ids.astype(float),
            exclude_co2=False,
            transform="none",
            units="%",
            scan_names=list(map(str, range(len(ids)))),
            raw_spectra=[(scans[i, ::step], np.arange(700.0, 599.0, -step)) for i in ids],
        )

    data = {"a": source(3, 2), "b": source(2, 1)}
    monkeypatch.setattr(fc, "load_calibration_dataset", lambda key, *args: data[key])

    def run():
        return fc.compare(
            {k: (k, k) for k in data},
            ["SOC"],
            (600, 700),
            [(604, 640), (660, 690)],
            "1st Derivative",
            7,
            2,
            3,
            False,
        )

    tables = run()
    pred = tables["LOSO predictions"]
    assert len(pred) == 36
    np.testing.assert_allclose(pred.Predicted[:18], pred.Predicted[18:])
    assert len(tables["Grid"]) == 35
    assert len(pd.read_excel(BytesIO(fc.workbook(tables)))) == 4
    data["b"].y[:2] += 1
    with pytest.raises(ValueError, match="measured values"):
        run()
    data["b"].sample_ids[:2] = 99
    with pytest.raises(ValueError, match="soil IDs"):
        run()
