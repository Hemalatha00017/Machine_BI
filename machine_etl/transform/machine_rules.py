"""Match machines to configurable business rules."""

from __future__ import annotations

import fnmatch
from typing import Sequence

from machine_etl.config.models import AppConfig, MachineRuleConfig, WorkingTimeConfig


class MachineRuleMatcher:
    """Evaluate machine name/key patterns against configured rules."""

    def __init__(
        self,
        rules: Sequence[MachineRuleConfig],
        working_config: WorkingTimeConfig,
    ) -> None:
        self._rules = tuple(rules)
        self._working_config = working_config

    @classmethod
    def from_config(cls, config: AppConfig) -> MachineRuleMatcher:
        """Factory from root application config."""
        return cls(config.machine_rules, config.working_time)

    def matches(
        self,
        machine_name: str,
        machine_key: str,
        rule: MachineRuleConfig,
    ) -> bool:
        """Return True if machine matches any pattern in the rule."""
        candidates = {
            machine_key.strip().lower(),
            machine_name.strip().lower(),
        }
        patterns = {p.strip().lower() for p in rule.machine_patterns}
        return any(
            fnmatch.fnmatch(candidate, pattern)
            for candidate in candidates
            for pattern in patterns
        )

    def rules_for(self, machine_name: str, machine_key: str) -> tuple[MachineRuleConfig, ...]:
        """Return all rules that apply to the given machine."""
        return tuple(
            r for r in self._rules if self.matches(machine_name, machine_key, r)
        )

    def uses_actual_quality_bonus(self, machine_name: str, machine_key: str) -> bool:
        """True when any matching rule enables Actual Quality bonus."""
        return any(
            r.use_actual_quality_bonus for r in self.rules_for(machine_name, machine_key)
        )

    def quality_rule_for(
        self,
        machine_name: str,
        machine_key: str,
    ) -> MachineRuleConfig | None:
        """Return the first matching Actual Quality bonus rule, if any."""
        for rule in self.rules_for(machine_name, machine_key):
            if rule.use_actual_quality_bonus:
                return rule
        return None

    def actual_quality_target_value(self, machine_name: str, machine_key: str) -> int:
        """Return the Actual Quality value to match for bonus seconds."""
        rule = self.quality_rule_for(machine_name, machine_key)
        return rule.actual_quality_value if rule is not None else 1

    def quality_multiplier_seconds(self, machine_name: str, machine_key: str) -> float:
        """Return configured bonus seconds per matching quality row."""
        rule = self.quality_rule_for(machine_name, machine_key)
        if rule is None:
            return 0.0
        if rule.multiplier_seconds is not None:
            return float(rule.multiplier_seconds)
        return float(self._working_config.actual_quality_seconds_per_count)
