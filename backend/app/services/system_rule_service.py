"""系统设置中的实体别名、关系映射和风险规则持久化服务。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from uuid import uuid4

from backend.app.models.financial import (
    EntityAliasRule,
    EntityAliasRuleInput,
    RelationMappingRule,
    RelationMappingRuleInput,
    RiskRule,
    RiskRuleInput,
    SystemRuleConfiguration,
)


class SystemRuleService:
    """使用原子 JSON 文件保存可由前端动态维护的业务规则。"""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "system_rules.json"
        self._lock = threading.RLock()
        data_dir.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write(SystemRuleConfiguration())

    def read(self) -> SystemRuleConfiguration:
        with self._lock:
            return SystemRuleConfiguration.model_validate_json(self.path.read_text(encoding="utf-8"))

    def add_alias(self, value: EntityAliasRuleInput) -> EntityAliasRule:
        config = self.read()
        rule = EntityAliasRule(id=f"alias-{uuid4().hex[:12]}", **value.model_dump())
        self._assert_alias_conflicts(config, rule)
        config.entity_aliases.append(rule)
        self._write(config)
        return rule

    def update_alias(self, rule_id: str, value: EntityAliasRuleInput) -> EntityAliasRule:
        config = self.read()
        rule = EntityAliasRule(id=rule_id, **value.model_dump())
        self._replace(config.entity_aliases, rule_id, rule)
        self._assert_alias_conflicts(config, rule, ignore_id=rule_id)
        self._write(config)
        return rule

    def delete_alias(self, rule_id: str) -> None:
        config = self.read()
        self._delete(config.entity_aliases, rule_id)
        self._write(config)

    def add_relation(self, value: RelationMappingRuleInput) -> RelationMappingRule:
        config = self.read()
        rule = RelationMappingRule(id=f"relation-{uuid4().hex[:12]}", **value.model_dump())
        self._assert_unique(config.relation_mappings, "phrase", rule.phrase)
        config.relation_mappings.append(rule)
        self._write(config)
        return rule

    def update_relation(self, rule_id: str, value: RelationMappingRuleInput) -> RelationMappingRule:
        config = self.read()
        rule = RelationMappingRule(id=rule_id, **value.model_dump())
        self._assert_unique(config.relation_mappings, "phrase", rule.phrase, ignore_id=rule_id)
        self._replace(config.relation_mappings, rule_id, rule)
        self._write(config)
        return rule

    def delete_relation(self, rule_id: str) -> None:
        config = self.read()
        self._delete(config.relation_mappings, rule_id)
        self._write(config)

    def add_risk(self, value: RiskRuleInput) -> RiskRule:
        config = self.read()
        rule = RiskRule(id=f"risk-{uuid4().hex[:12]}", **value.model_dump())
        self._assert_unique(config.risk_rules, "name", rule.name)
        config.risk_rules.append(rule)
        self._write(config)
        return rule

    def update_risk(self, rule_id: str, value: RiskRuleInput) -> RiskRule:
        config = self.read()
        rule = RiskRule(id=rule_id, **value.model_dump())
        self._assert_unique(config.risk_rules, "name", rule.name, ignore_id=rule_id)
        self._replace(config.risk_rules, rule_id, rule)
        self._write(config)
        return rule

    def delete_risk(self, rule_id: str) -> None:
        config = self.read()
        self._delete(config.risk_rules, rule_id)
        self._write(config)

    def resolve_entity_name(self, name: str) -> str:
        normalized = self._normalized(name)
        for rule in self.read().entity_aliases:
            if not rule.enabled:
                continue
            candidates = [rule.canonical_name, *rule.aliases]
            if any(self._normalized(candidate) == normalized for candidate in candidates):
                return rule.canonical_name
        return name.strip()

    def aliases_for(self, canonical_name: str) -> list[str]:
        normalized = self._normalized(canonical_name)
        for rule in self.read().entity_aliases:
            if rule.enabled and self._normalized(rule.canonical_name) == normalized:
                return rule.aliases
        return []

    def _write(self, config: SystemRuleConfiguration) -> None:
        with self._lock:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(config.model_dump_json(indent=2), encoding="utf-8")
            temporary.replace(self.path)

    def _assert_alias_conflicts(self, config: SystemRuleConfiguration, rule: EntityAliasRule, ignore_id: str | None = None) -> None:
        incoming = {self._normalized(item) for item in [rule.canonical_name, *rule.aliases]}
        for existing in config.entity_aliases:
            if existing.id == ignore_id:
                continue
            occupied = {self._normalized(item) for item in [existing.canonical_name, *existing.aliases]}
            if incoming & occupied:
                raise ValueError("规范名称或别名已被其他规则使用")

    def _assert_unique(self, values: list, field: str, value: str, ignore_id: str | None = None) -> None:
        normalized = self._normalized(value)
        if any(item.id != ignore_id and self._normalized(getattr(item, field)) == normalized for item in values):
            raise ValueError(f"{field} 已存在")

    @staticmethod
    def _replace(values: list, rule_id: str, replacement) -> None:
        for index, item in enumerate(values):
            if item.id == rule_id:
                values[index] = replacement
                return
        raise KeyError(rule_id)

    @staticmethod
    def _delete(values: list, rule_id: str) -> None:
        for index, item in enumerate(values):
            if item.id == rule_id:
                values.pop(index)
                return
        raise KeyError(rule_id)

    @staticmethod
    def _normalized(value: str) -> str:
        return "".join(value.lower().replace("(", "（").replace(")", "）").split())
