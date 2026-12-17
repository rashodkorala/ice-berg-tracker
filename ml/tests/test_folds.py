"""The fold harness of the improvement round: which years it reads, fits and scores (rule F7),
the rows it scores (rule F8), and probes that show it tells forecasts apart."""

import json
import math
import shutil
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from forecast_data import RANDOM_WEEKS, RANDOM_YEARS, changed_years, dense_table, random_table

from iceberg_forecast import candidates, folds
from iceberg_forecast.candidates import Climatology, History, Persistence, SecondRun, Zero
from iceberg_forecast.features import cubes_by_year, feature_rows
from iceberg_forecast.folds import (
    BASELINES,
    FOLDS,
    HARNESS_FILES,
    Fold,
    FoldFailure,
    ForecastError,
    HarnessError,
    fit_and_forecast,
    harness_digest,
    main,
    score_fold,
    score_folds,
    week_resamples,
)
from iceberg_forecast.model import Settings
from iceberg_forecast.region import REGION_COLS, REGION_ROWS, cell_name
from iceberg_forecast.scoring import SCORES, skill
from iceberg_forecast.table import TABLE_SCHEMA, Variant, table_path

SMALL_GRID = (Settings(0.1, 3, 20), Settings(0.1, 3, 40))
FOLD_2023 = FOLDS[0]


def floored_deviance(labels: pd.Series) -> float:
    """The mean Poisson deviance of forecasting each label exactly, floored at 0.01."""
    total = 0.0
    for y in labels:
        mu = max(y, 0.01)
        total += 2 * ((y * math.log(y / mu) if y > 0 else 0.0) - y + mu)
    return total / len(labels)


def write_table(out_dir, table: pd.DataFrame) -> None:
    path = table_path(out_dir, Variant.ALL_DETECTIONS)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pandas(table, schema=TABLE_SCHEMA, preserve_index=False), path)


@dataclass(frozen=True)
class Oracle:
    """A probe that forecasts the label. It is handed the table when built, as no candidate is:
    the harness gives a forecaster neither the label nor a later week."""

    table: pd.DataFrame

    def fit(self, history: History) -> Oracle:
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        rate = self.table.set_index(["iso_year", "iso_week", "cell"])["rate"]
        next_week = pd.MultiIndex.from_arrays(
            [rows["iso_year"], rows["iso_week"] + 1, rows["cell"]]
        )
        return rate.reindex(next_week).to_numpy(dtype=float)


@dataclass(frozen=True)
class PersistenceTimesTwo:
    """A probe that must lose to persistence: twice this week's rate. A factor other than 2
    makes a related probe, compared with it on the same rows."""

    factor: float = 2.0

    def fit(self, history: History) -> PersistenceTimesTwo:
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        return self.factor * rows["rate"].to_numpy(dtype=float)


@dataclass(frozen=True)
class OracleUntil2025:
    """The oracle in the folds of 2023 and 2024, and twice persistence in the fold of 2025."""

    table: pd.DataFrame

    def fit(self, history: History) -> Oracle | PersistenceTimesTwo:
        return PersistenceTimesTwo() if 2024 in history.years else Oracle(self.table)


@dataclass(frozen=True)
class HistoryMean:
    """Forecasts the mean rate of everything it was fitted on, so any row that reaches its
    history moves every forecast."""

    mean: float = 0.0

    def fit(self, history: History) -> HistoryMean:
        return HistoryMean(float(history.table["rate"].mean()))

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        return np.full(len(rows), self.mean)


@dataclass
class Recorder:
    """Records the history it was fitted on and the rows of every call to predict."""

    histories: list[History] = field(default_factory=list)
    calls: list[pd.DataFrame] = field(default_factory=list)

    def fit(self, history: History) -> Recorder:
        self.histories.append(history)
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        self.calls.append(rows)
        return np.ones(len(rows))


@dataclass(frozen=True)
class FailsFrom:
    """Fails to fit when its history holds `year`."""

    year: int

    def fit(self, history: History) -> Persistence:
        if self.year in history.years:
            raise RuntimeError(f"cannot fit on {self.year}")
        return Persistence()


@pytest.fixture(scope="module")
def table() -> pd.DataFrame:
    return random_table(1)


@pytest.mark.parametrize(
    "fold", [Fold((2020, 2021), 2026), Fold((2026,), 2027)], ids=["scores_2026", "fits_2026"]
)
def test_F7_the_harness_refuses_a_fold_that_fits_or_scores_a_year_after_2025(table, fold):
    recorder = Recorder()

    with pytest.raises(HarnessError):
        score_fold(table, fold, recorder)
    with pytest.raises(HarnessError):
        score_folds(table, recorder, folds=[FOLD_2023, fold])

    # The run stops before any fold is fitted, the one before the late fold included.
    assert recorder.histories == []


def test_F7_changing_2026_in_the_table_changes_nothing_the_command_writes(
    table, tmp_path, monkeypatch
):
    monkeypatch.setitem(candidates.CANDIDATES, "history_mean", HistoryMean())
    outputs = []
    for name, version in (("original", table), ("changed", changed_years(table, [2026], 2))):
        out = tmp_path / name
        write_table(out, version)
        main(["--candidate", "history_mean", "--out", str(out), "--json", str(out / "run.json")])
        outputs.append(json.loads((out / "run.json").read_text()))

    original, changed = outputs
    assert changed["years_read"] == [2020, 2021, 2022, 2023, 2024, 2025]
    assert changed["errors"] == 0
    assert {key: value for key, value in changed.items() if key != "table"} == {
        key: value for key, value in original.items() if key != "table"
    }


def test_F7_changing_the_scored_year_changes_nothing_fitted_in_its_fold(table):
    changed = changed_years(table, [FOLD_2023.scored_year], 3)

    runs = []
    for version in (table, changed):
        recorder = Recorder()
        forecasts = fit_and_forecast(
            version, FOLD_2023, {"second_run": SecondRun(SMALL_GRID), "recorder": recorder}
        )
        runs.append((forecasts, recorder.histories[0]))

    (original, original_history), (after, after_history) = runs
    assert set(original_history.table["iso_year"]) == {2020, 2021, 2022}
    pd.testing.assert_frame_equal(after_history.table, original_history.table)
    pd.testing.assert_frame_equal(after_history.rows, original_history.rows)
    model, model_after = original.fitted["second_run"], after.fitted["second_run"]
    assert model_after.cap == model.cap
    probe = feature_rows(cubes_by_year(table), [2020, 2021, 2022], [2020, 2021, 2022])
    np.testing.assert_array_equal(model_after.predict(probe), model.predict(probe))
    # The change did reach the scored year.
    assert not after.scored["label"].equals(original.scored["label"])


def test_F7_a_folds_climatology_comes_only_from_its_fitting_years(table):
    later = changed_years(table, [2023, 2024, 2025, 2026], 4)
    forecasters = {"climatology": Climatology()}

    original = fit_and_forecast(table, FOLD_2023, forecasters).scored
    after = fit_and_forecast(later, FOLD_2023, forecasters).scored

    both = original.merge(after, on=["iso_week", "cell"], suffixes=("", "_after"))
    assert len(both) > 100
    np.testing.assert_array_equal(both["climatology_after"], both["climatology"])
    # The cell's mean rate in weeks t, t + 1 and t + 2 of 2020 to 2022.
    row = original.iloc[0]
    past = table[
        (table["cell"] == row["cell"])
        & table["iso_year"].between(2020, 2022)
        & table["iso_week"].isin([row["iso_week"], row["iso_week"] + 1, row["iso_week"] + 2])
    ]
    assert row["climatology"] == pytest.approx(past["rate"].mean())


def test_F7_a_folds_region_climatology_comes_only_from_its_fitting_years():
    random = np.random.default_rng(5)
    never = (int(REGION_ROWS[100]), int(REGION_COLS[100]))
    table = dense_table(
        {year: RANDOM_WEEKS for year in RANDOM_YEARS},
        lambda year, week, row, col: (
            np.nan
            if (year < 2023 and (row, col) == never) or random.random() < 0.3
            else float(random.gamma(0.4, 3.0))
        ),
    )

    scored = fit_and_forecast(table, FOLD_2023, {"climatology": Climatology()}).scored

    rows = scored[scored["cell"] == cell_name(*never)]
    assert len(rows) > 0
    past = table[table["iso_year"].between(2020, 2022)]
    for _, row in rows.iterrows():
        weeks = [row["iso_week"], row["iso_week"] + 1, row["iso_week"] + 2]
        assert row["climatology"] == pytest.approx(
            past.loc[past["iso_week"].isin(weeks), "rate"].mean()
        )


def test_F8_the_candidate_and_baselines_are_scored_on_the_same_rows(table):
    forecasters = {
        "second_run": SecondRun(SMALL_GRID),
        "persistence": Persistence(),
        "climatology": Climatology(),
        "zero": Zero(),
    }

    scored = fit_and_forecast(table, FOLD_2023, forecasters).scored

    rate = table.set_index(["iso_year", "iso_week", "cell"])["rate"]
    expected = {
        (week, cell)
        for (year, week, cell), value in rate.items()
        if year == 2023
        and not np.isnan(value)
        and not np.isnan(rate.get((2023, week + 1, cell), np.nan))
    }
    assert set(zip(scored["iso_week"], scored["cell"], strict=True)) == expected
    assert scored[[*forecasters, "label"]].notna().all().all()
    assert (scored["persistence"] == scored["rate"]).all()
    assert (scored["zero"] == 0.0).all()
    assert score_fold(table, FOLD_2023, Zero()).rows_scored == len(expected)


def test_a_forecaster_sees_one_week_at_a_time_in_week_order_and_never_a_label(table):
    recorder = Recorder()

    fit_and_forecast(table, FOLD_2023, {"recorder": recorder})

    weeks = [call["iso_week"].unique().tolist() for call in recorder.calls]
    assert weeks == [[week] for week in RANDOM_WEEKS]
    for call in recorder.calls:
        assert len(call) == len(REGION_ROWS)
        assert set(call["iso_year"]) == {2023}
        assert not {"label", "label_looks"} & set(call.columns)


def test_the_oracle_probe_has_no_absolute_or_squared_error_and_skill_1(table):
    results = score_folds(table, Oracle(table))

    for result in results:
        assert result.scores["candidate"]["mae"] == 0.0
        assert result.scores["candidate"]["rmse"] == 0.0
        for baseline in BASELINES:
            assert result.skill[baseline]["mae"] == 1.0
            assert result.skill[baseline]["rmse"] == 1.0
        # Its deviance is the floor's alone: each label below 0.01 is forecast as 0.01.
        oracle = {"oracle": Oracle(table)}
        labels = fit_and_forecast(table, result.fold, oracle).scored["label"]
        assert (labels < 0.01).any()
        assert result.scores["candidate"]["poisson_deviance"] == pytest.approx(
            floored_deviance(labels)
        )


def test_persistence_times_two_loses_to_persistence_on_every_score_in_every_fold(table):
    results = score_folds(table, PersistenceTimesTwo())

    for result in results:
        for score in ("mae", "rmse", "poisson_deviance"):
            assert result.skill["persistence"][score] < 0


@pytest.mark.parametrize("baseline", BASELINES)
def test_a_baseline_run_as_the_candidate_has_skill_exactly_0_against_itself(table, baseline):
    results = score_folds(table, candidates.CANDIDATES[baseline])

    for result in results:
        assert result.skill[baseline] == {"mae": 0.0, "rmse": 0.0, "poisson_deviance": 0.0}


def test_the_metric_is_the_mean_rmse_skill_against_persistence_and_the_gate_every_fold(
    table, tmp_path, monkeypatch
):
    monkeypatch.setitem(candidates.CANDIDATES, "oracle", Oracle(table))
    monkeypatch.setitem(candidates.CANDIDATES, "persistence_times_two", PersistenceTimesTwo())
    monkeypatch.setitem(candidates.CANDIDATES, "oracle_until_2025", OracleUntil2025(table))
    write_table(tmp_path, table)

    runs = {}
    for name in ("oracle", "persistence_times_two", "oracle_until_2025"):
        path = tmp_path / f"{name}.json"
        main(["--candidate", name, "--out", str(tmp_path), "--json", str(path)])
        runs[name] = json.loads(path.read_text())

    for run in runs.values():
        skills = [
            1 - fold["scores"]["candidate"]["rmse"] / fold["scores"]["persistence"]["rmse"]
            for fold in run["folds"]
        ]
        assert run["metric"]["value"] == pytest.approx(np.mean(skills))
        assert run["work"]["folds_scored"] == 3
        assert run["errors"] == 0
    assert runs["oracle"]["metric"]["value"] == 1.0
    assert runs["oracle"]["gate"]["passed"] is True
    assert runs["persistence_times_two"]["gate"]["passed"] is False
    split = runs["oracle_until_2025"]["gate"]
    assert split["by_fold"] == {"2023": True, "2024": True, "2025": False}
    assert split["passed"] is False


def test_a_fold_that_fails_is_counted_and_the_command_exits_non_zero(table, tmp_path, monkeypatch):
    monkeypatch.setitem(candidates.CANDIDATES, "fails_from_2023", FailsFrom(2023))
    write_table(tmp_path, table)
    path = tmp_path / "run.json"

    with pytest.raises(SystemExit) as stopped:
        main(["--candidate", "fails_from_2023", "--out", str(tmp_path), "--json", str(path)])

    assert stopped.value.code not in (0, None)
    run = json.loads(path.read_text())
    # The folds of 2024 and 2025 fit on 2023; the fold of 2023 does not and is scored.
    assert run["errors"] == 2
    assert [fold["error"] is None for fold in run["folds"]] == [True, False, False]
    assert "cannot fit on 2023" in run["folds"][1]["error"]
    assert run["metric"]["value"] is None
    assert run["gate"]["passed"] is None
    assert run["mean_over_folds"] is None


@pytest.mark.parametrize("forecast", [np.nan, -1.0, np.inf])
def test_a_forecast_that_is_not_a_finite_count_fails_the_fold(table, forecast):
    @dataclass(frozen=True)
    class Constant:
        def fit(self, history: History) -> Constant:
            return self

        def predict(self, rows: pd.DataFrame) -> np.ndarray:
            return np.full(len(rows), forecast)

    results = score_folds(table, Constant(), folds=[FOLD_2023])

    assert isinstance(results[0], FoldFailure)
    assert "NaN, infinite or below 0" in results[0].error
    # A fault of the forecaster, told apart from a table the fold cannot use.
    with pytest.raises(ForecastError):
        fit_and_forecast(table, FOLD_2023, {"constant": Constant()})


def test_the_command_run_twice_writes_identical_numbers(table, tmp_path, monkeypatch):
    monkeypatch.setitem(candidates.CANDIDATES, "second_run_small", SecondRun(SMALL_GRID))
    write_table(tmp_path, table)

    texts = []
    for run in ("first", "second"):
        path = tmp_path / f"{run}.json"
        main(
            [
                *("--candidate", "second_run_small", "--against", "climatology"),
                *("--out", str(tmp_path), "--json", str(path)),
            ]
        )
        texts.append(path.read_text())

    assert texts[0] == texts[1]
    run = json.loads(texts[0])
    assert run["errors"] == 0
    assert run["paired"]["paired_sd"] > 0


def test_each_fold_records_the_settings_the_candidate_chose_from_its_fitting_years(
    table, tmp_path, monkeypatch
):
    monkeypatch.setitem(candidates.CANDIDATES, "second_run_small", SecondRun(SMALL_GRID))
    write_table(tmp_path, table)
    path = tmp_path / "run.json"

    main(["--candidate", "second_run_small", "--out", str(tmp_path), "--json", str(path)])

    run = json.loads(path.read_text())
    for fold in run["folds"]:
        # Of the baselines only shrunk persistence chooses anything: its weight and threshold.
        assert set(fold["chosen"]) == {"candidate", "shrunk_persistence"}
        assert set(fold["chosen"]["shrunk_persistence"]) == {"weight", "zero_below"}
        assert fold["chosen"]["candidate"] in [asdict(settings) for settings in SMALL_GRID]


def compare(table, tmp_path, candidate: str, against: str | None) -> dict:
    """The command's run of `candidate`, compared with `against` when given."""
    write_table(tmp_path, table)
    path = tmp_path / f"{candidate}_against_{against}.json"
    compared = [] if against is None else ["--against", against]
    main(["--candidate", candidate, *compared, "--out", str(tmp_path), "--json", str(path)])
    return json.loads(path.read_text())


def test_against_a_method_that_forecasts_the_same_the_difference_and_its_noise_are_0(
    table, tmp_path, monkeypatch
):
    monkeypatch.setitem(candidates.CANDIDATES, "twice", PersistenceTimesTwo())
    monkeypatch.setitem(candidates.CANDIDATES, "twice_again", PersistenceTimesTwo())

    paired = compare(table, tmp_path, "twice", "twice_again")["paired"]

    # Any resample drawn for one method and not the other would leave a difference.
    assert paired["difference"] == 0.0
    assert paired["paired_sd"] == 0.0
    assert paired["folds_higher"] == 0
    for fold in paired["by_fold"].values():
        assert fold["difference"] == 0.0
        assert fold["paired_sd"] == 0.0
        assert fold["candidate"] == fold["against"] < 0


def test_the_method_compared_with_scores_as_it_does_as_the_candidate_and_changes_nothing_else(
    table, tmp_path, monkeypatch
):
    monkeypatch.setitem(candidates.CANDIDATES, "twice", PersistenceTimesTwo())

    alone = compare(table, tmp_path, "twice", None)
    other = compare(table, tmp_path, "climatology", None)
    compared = compare(table, tmp_path, "twice", "climatology")

    assert alone["paired"] is None
    for key in ("metric", "gate", "table_digest", "harness_digest"):
        assert compared[key] == alone[key]
    mean, own_mean = compared["mean_over_folds"], alone["mean_over_folds"]
    assert mean["scores"]["candidate"] == own_mean["scores"]["candidate"]
    assert mean["skill"] == own_mean["skill"]
    paired = compared["paired"]
    assert paired["metric_against"] == other["metric"]["value"]
    assert paired["difference"] == pytest.approx(
        alone["metric"]["value"] - other["metric"]["value"], abs=1e-12
    )
    assert paired["folds_higher"] == sum(
        1
        for year in paired["by_fold"]
        if alone["metric"]["by_fold"][year] > other["metric"]["by_fold"][year]
    )
    for fold, own_fold, other_fold in zip(
        compared["folds"], alone["folds"], other["folds"], strict=True
    ):
        assert fold["scores"]["against"] == other_fold["scores"]["candidate"]
        assert fold["scores"]["candidate"] == own_fold["scores"]["candidate"]
        assert fold["skill"] == own_fold["skill"]
        year = str(fold["scored_year"])
        assert paired["by_fold"][year]["against"] == other["metric"]["by_fold"][year]
        assert paired["by_fold"][year]["candidate"] == alone["metric"]["by_fold"][year]


def test_the_paired_noise_is_the_sd_over_resampled_weeks_of_the_difference_in_rmse_skill(
    table, tmp_path, monkeypatch
):
    monkeypatch.setattr(folds, "RESAMPLES", 25)
    monkeypatch.setitem(candidates.CANDIDATES, "twice", PersistenceTimesTwo())
    monkeypatch.setitem(candidates.CANDIDATES, "half", PersistenceTimesTwo(0.5))

    paired = compare(table, tmp_path, "twice", "half")["paired"]

    # Draw the weeks again, row by row, and score each draw with the plain scores.
    rmse = SCORES["rmse"]
    differences = []
    for fold in FOLDS:
        methods = {"twice": PersistenceTimesTwo(), "half": PersistenceTimesTwo(0.5)}
        scored = fit_and_forecast(table, fold, methods | {"persistence": Persistence()}).scored
        weeks = sorted(scored["iso_week"].unique())
        counts = week_resamples(fold, len(weeks))
        assert counts.shape == (25, len(weeks))
        by_draw = []
        for draw in counts:
            rows = pd.concat(
                [
                    scored[scored["iso_week"] == week]
                    for week, n in zip(weeks, draw, strict=True)
                    for _ in range(n)
                ]
            )
            persistence = rmse(rows["label"], rows["persistence"])
            by_draw.append(
                skill(rmse(rows["label"], rows["twice"]), persistence)
                - skill(rmse(rows["label"], rows["half"]), persistence)
            )
        assert paired["by_fold"][str(fold.scored_year)]["paired_sd"] == pytest.approx(
            np.std(by_draw, ddof=1), rel=1e-9
        )
        differences.append(by_draw)
    assert paired["paired_sd"] == pytest.approx(np.std(np.mean(differences, axis=0), ddof=1))
    assert paired["resamples"] == 25
    assert paired["paired_sd"] > 0


def test_week_resamples_draw_every_scored_week_count_of_a_fold_and_depend_on_the_fold_alone():
    first, again = week_resamples(FOLDS[0], 30), week_resamples(FOLDS[0], 30)
    other = week_resamples(FOLDS[1], 30)

    np.testing.assert_array_equal(first, again)
    assert not np.array_equal(first, other)
    assert first.shape == (folds.RESAMPLES, 30)
    assert (first.sum(axis=1) == 30).all()
    # Drawn with replacement: a week appears 0, 1 or more times in a draw.
    assert (first == 0).any() and (first > 1).any()


def test_the_harness_digest_covers_every_byte_of_the_harness_code_and_every_run_records_it(
    table, tmp_path
):
    assert sorted(path.name for path in HARNESS_FILES) == [
        "features.py",
        "folds.py",
        "scoring.py",
        "table.py",
    ]
    copies = []
    for path in HARNESS_FILES:
        copies.append(tmp_path / path.name)
        shutil.copyfile(path, copies[-1])
    assert harness_digest(copies) == harness_digest()

    for copy in copies:
        original = copy.read_bytes()
        copy.write_bytes(original + b" ")
        assert harness_digest(copies) != harness_digest()
        copy.write_bytes(original)

    assert compare(table, tmp_path, "zero", None)["harness_digest"] == harness_digest()


@pytest.mark.parametrize(
    ("fitting_years", "scored_year"),
    [((), 2023), ((2021, 2020), 2023), ((2020, 2020), 2023), ((2020, 2023), 2023)],
)
def test_a_fold_fits_on_distinct_years_in_order_each_before_the_year_it_scores(
    fitting_years, scored_year
):
    with pytest.raises(ValueError):
        Fold(fitting_years, scored_year)


def test_the_absolute_error_reading_shows_the_candidates_values_below_its_threshold_as_0(
    table, tmp_path
):
    run = compare(table, tmp_path, "shrunk_persistence", None)
    plain = compare(table, tmp_path, "persistence", None)

    for fold in run["folds"]:
        reading = fold["absolute_error_reading"]
        assert reading["zero_below"] == fold["chosen"]["candidate"]["zero_below"] > 0
        scored = fit_and_forecast(
            table,
            Fold(tuple(fold["fitting_years"]), fold["scored_year"]),
            {"shrunk": candidates.ShrunkPersistence()},
        ).scored
        shown = np.where(scored["shrunk"] < reading["zero_below"], 0.0, scored["shrunk"])
        for score, measure in SCORES.items():
            assert reading["scores"][score] == pytest.approx(measure(scored["label"], shown))
        # The plain forecast is what is scored, and the reading moves no skill.
        assert fold["scores"]["candidate"]["mae"] == pytest.approx(
            SCORES["mae"](scored["label"], scored["shrunk"])
        )
    assert run["mean_over_folds"]["absolute_error_reading"]["mae"] == pytest.approx(
        np.mean([fold["absolute_error_reading"]["scores"]["mae"] for fold in run["folds"]])
    )
    assert all(fold["absolute_error_reading"] is None for fold in plain["folds"])
    assert plain["mean_over_folds"]["absolute_error_reading"] is None


@dataclass(frozen=True)
class PersistencePlus:
    """A probe: this week's rate plus a constant."""

    added: float

    def fit(self, history: History) -> PersistencePlus:
        return self

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        return rows["rate"].to_numpy(dtype=float) + self.added


def short_runs_of_bergs(seed: int) -> pd.DataFrame:
    """A table where a cell holds a berg, rate 1, for runs of one or two weeks: an empty cell
    holds one next week with chance 1/4, a cell with one keeps it with chance 1/3."""
    random = np.random.default_rng(seed)
    holds: dict[tuple[int, int, int], bool] = {}

    def rate(year: int, week: int, row: int, col: int) -> float:
        held = holds.get((year, row, col), False)
        holds[(year, row, col)] = random.random() < (1 / 3 if held else 1 / 4)
        return 1.0 if holds[(year, row, col)] else 0.0

    return dense_table({year: RANDOM_WEEKS for year in RANDOM_YEARS if year < 2026}, rate)


def test_the_gate_is_decided_by_deviance_not_by_absolute_or_squared_error():
    # A run of bergs lasts 1.5 weeks on average. Forecasting 0 misses every week of it, 1.5
    # misses a run; persistence misses twice a run, as it comes and as it goes, but it forecasts
    # 0 only as it comes.
    sparse = short_runs_of_bergs(11)

    runs = {
        name: folds.report(name, "sparse", sparse, score_folds(sparse, probe))
        for name, probe in (("zero", Zero()), ("persistence_plus", PersistencePlus(0.3)))
    }

    # Zero misses less than persistence on absolute and squared error, but a forecast of 0
    # where bergs show up has a large deviance, so it fails the gate.
    zero = runs["zero"]
    for fold in zero["folds"]:
        assert fold["skill"]["persistence"]["mae"] > 0
        assert fold["skill"]["persistence"]["rmse"] > 0
        assert fold["skill"]["persistence"]["poisson_deviance"] < 0
    assert zero["gate"]["passed"] is False
    # Adding 0.3 everywhere misses more on absolute and squared error, but it never forecasts
    # near 0 where bergs show up, so it passes.
    plus = runs["persistence_plus"]
    for fold in plus["folds"]:
        assert fold["skill"]["persistence"]["mae"] < 0
        assert fold["skill"]["persistence"]["rmse"] < 0
        assert fold["skill"]["persistence"]["poisson_deviance"] > 0
    assert plus["gate"]["passed"] is True
