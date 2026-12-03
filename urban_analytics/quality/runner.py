import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import great_expectations as gx
from great_expectations.core.run_identifier import RunIdentifier
from great_expectations.data_context.types.base import ProgressBarsConfig

from urban_analytics.quality.datasets import DATASETS
from urban_analytics.quality.suites import SUITES

os.environ.setdefault("GX_ANALYTICS_ENABLED", "False")

SAMPLE_VALUES = 3


@dataclass(frozen=True)
class Outcome:
    description: str
    expectation: str
    column: str | None
    success: bool
    observed: object = None
    unexpected_count: int | None = None
    unexpected_percent: float | None = None
    sample: list = field(default_factory=list)
    error: str | None = None


@dataclass(frozen=True)
class CheckResult:
    dataset: str
    title: str
    month: str
    rows: int
    outcomes: list[Outcome]
    seconds: float
    docs_url: str | None

    @property
    def success(self) -> bool:
        return all(outcome.success for outcome in self.outcomes)

    @property
    def passed(self) -> int:
        return sum(outcome.success for outcome in self.outcomes)

    @property
    def failures(self) -> list[Outcome]:
        return [outcome for outcome in self.outcomes if not outcome.success]


def file_context(project_root: Path):
    context = gx.get_context(mode="file", project_root_dir=str(project_root))
    context.variables.progress_bars = ProgressBarsConfig(globally=False)
    context.variables.save()
    return context


def batch_definition(context, dataset: str):
    source = context.data_sources.add_or_update_pandas(name="urban_analytics")
    asset = source.get_asset(dataset) if dataset in source.get_asset_names() else source.add_dataframe_asset(dataset)
    if "whole_frame" in [definition.name for definition in asset.batch_definitions]:
        return asset.get_batch_definition("whole_frame")
    return asset.add_batch_definition_whole_dataframe("whole_frame")


def checkpoint(context, dataset: str, month: str):
    suite = gx.ExpectationSuite(name=dataset, expectations=SUITES[dataset](month))
    suite = context.suites.add_or_update(suite)
    validation = context.validation_definitions.add_or_update(
        gx.ValidationDefinition(name=dataset, data=batch_definition(context, dataset), suite=suite)
    )
    return context.checkpoints.add_or_update(
        gx.Checkpoint(
            name=f"{dataset}_checkpoint",
            validation_definitions=[validation],
            actions=[gx.checkpoint.UpdateDataDocsAction(name="update_data_docs")],
            result_format={"result_format": "SUMMARY", "partial_unexpected_count": SAMPLE_VALUES},
        )
    )


def outcome(result) -> Outcome:
    config = result.expectation_config
    details = result.result or {}
    return Outcome(
        description=config.description or config.type,
        expectation=config.type,
        column=config.kwargs.get("column") or config.kwargs.get("column_A"),
        success=bool(result.success),
        observed=details.get("observed_value"),
        unexpected_count=details.get("unexpected_count"),
        unexpected_percent=details.get("unexpected_percent"),
        sample=list(details.get("partial_unexpected_list") or [])[:SAMPLE_VALUES],
        error=(result.exception_info or {}).get("exception_message") if not result.success else None,
    )


def run_checks(dataset: str, month: str, data_dir: Path, project_root: Path) -> CheckResult:
    started = time.monotonic()
    frame = DATASETS[dataset].load(month, data_dir)
    context = file_context(project_root)
    result = checkpoint(context, dataset, month).run(
        batch_parameters={"dataframe": frame}, run_id=RunIdentifier(run_name=f"{dataset}_{month}")
    )
    identifier, validation = next(iter(result.run_results.items()))
    urls = context.get_docs_sites_urls(resource_identifier=identifier)
    return CheckResult(
        dataset=dataset,
        title=DATASETS[dataset].title,
        month=month,
        rows=len(frame),
        outcomes=[outcome(item) for item in validation.results],
        seconds=round(time.monotonic() - started, 1),
        docs_url=urls[0]["site_url"] if urls else None,
    )
