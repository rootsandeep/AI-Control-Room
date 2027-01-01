"""The policy engine: turns rules and facts into a decision.

It has no database access, so the same facts always give the same answer. That is
what makes replaying old actions against new rules possible.
"""

from dataclasses import dataclass
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, model_validator

from control_room.tools import TOOLS

Decision = Literal["allow", "ask_human", "block"]
STRICTNESS = {"allow": 0, "ask_human": 1, "block": 2}


class PolicyError(ValueError):
    """The policy text is not valid."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Condition(Strict):
    fact: str
    test: Literal["above", "below", "equal"] = Field(alias="is")
    value: StrictBool | StrictInt

    def matches(self, facts: dict) -> bool:
        actual = facts[self.fact]
        if self.test == "above":
            return actual > self.value
        if self.test == "below":
            return actual < self.value
        return actual == self.value


class Rule(Strict):
    id: str = Field(min_length=1, max_length=60)
    tool: str
    when: list[Condition] = []
    then: Decision
    because: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def check_facts(self):
        if self.tool not in TOOLS:
            raise ValueError(f"rule '{self.id}': there is no tool called '{self.tool}'")
        known = TOOLS[self.tool].facts
        for condition in self.when:
            kind = known.get(condition.fact)
            if kind is None:
                raise ValueError(f"rule '{self.id}': {self.tool} has no fact called '{condition.fact}'")
            if type(condition.value) is not kind:
                wanted = "true or false" if kind is bool else "a whole number"
                raise ValueError(f"rule '{self.id}': '{condition.fact}' needs {wanted}")
            if kind is bool and condition.test != "equal":
                raise ValueError(f"rule '{self.id}': '{condition.fact}' can only use 'equal'")
        return self


class Policy(Strict):
    rules: list[Rule] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def check_ids(self):
        ids = [rule.id for rule in self.rules]
        if len(ids) != len(set(ids)):
            raise ValueError("two rules have the same id")
        return self


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reasons: list[dict]


def parse_policy(source: str) -> Policy:
    try:
        return Policy.model_validate(yaml.safe_load(source))
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        raise PolicyError("This is not valid YAML" + (f" (line {mark.line + 1})" if mark else "")) from error
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise PolicyError(f"{where}: {first['msg']}" if where else first["msg"]) from error


def evaluate(policy: Policy, tool: str, facts: dict) -> Verdict:
    matched = [r for r in policy.rules if r.tool == tool and all(c.matches(facts) for c in r.when)]
    if not matched:
        return Verdict("block", [{"rule": "default", "because": "No rule allows this"}])
    decision = max((rule.then for rule in matched), key=STRICTNESS.__getitem__)
    return Verdict(decision, [{"rule": r.id, "because": r.because} for r in matched if r.then == decision])
