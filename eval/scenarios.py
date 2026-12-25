"""Loads YAML fault scenario definitions from eval/scenarios/."""

from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import BaseModel

from agent.schemas import ActionType, Alert, RootCauseCategory

SCENARIOS_DIR = Path(__file__).parent / "scenarios"


class ScenarioAlert(BaseModel):
    name: str
    service: str
    namespace: str = "demo"
    severity: str = "warning"
    summary: str
    description: str


class ExpectedOutcome(BaseModel):
    root_cause_category: RootCauseCategory
    affected_service: str
    must_mention: list[str]
    acceptable_actions: list[ActionType]
    change_correlated: bool


class Scenario(BaseModel):
    id: str
    description: str
    inject: str
    reset: str
    requires_git_push: bool = False
    alert: ScenarioAlert
    expected: ExpectedOutcome

    def to_alert(self) -> Alert:
        return Alert(
            name=self.alert.name,
            service=self.alert.service,
            namespace=self.alert.namespace,
            severity=self.alert.severity,
            summary=self.alert.summary,
            description=self.alert.description,
            starts_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            labels={
                "alertname": self.alert.name,
                "service": self.alert.service,
                "namespace": self.alert.namespace,
                "severity": self.alert.severity,
            },
        )


def load_scenarios(
    scenarios_dir: Path = SCENARIOS_DIR,
    only_ids: list[str] | None = None,
    include_git: bool = True,
) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for path in sorted(scenarios_dir.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text())
        scenario = Scenario.model_validate(raw)
        if only_ids and scenario.id not in only_ids:
            continue
        if not include_git and scenario.requires_git_push:
            continue
        scenarios.append(scenario)
    return scenarios
