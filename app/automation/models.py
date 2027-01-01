"""Pydantic v2 data models for the Smart Home Custom Automation Engine V1.0."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

TriggerType = Literal[
    "time",
    "device_state",
    "device_event",
    "device_online",
    "device_offline",
    "sensor_value",
    "schedule",
]

ConditionOperator = Literal[
    "AND",
    "OR",
    "NOT",
    "EQ",
    "NE",
    "GT",
    "GTE",
    "LT",
    "LTE",
    "IN",
    "NOT_IN",
    "BETWEEN",
    "STATE_DURATION",
    "TIME_RANGE",
]

ActionType = Literal[
    "device_on",
    "device_off",
    "device_set_mode",
    "device_set_value",
    "delay",
    "wait_until",
    "condition",
    "action_group",
    "cancel_task",
    "execute_scene",
    "parallel",
    "notify",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TriggerSpec(BaseModel):
    type: TriggerType
    device_id: str | None = None
    property: str | None = None
    operator: ConditionOperator = "EQ"
    value: Any = None
    # Transition guard: only trigger when previous state did NOT satisfy this trigger
    on_enter_only: bool = True
    # Time / schedule triggers
    at_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekdays: list[int] | None = None  # 1=Mon .. 7=Sun
    duration_seconds: int | None = Field(default=None, ge=1, le=86400)
    # Discrete domain event triggers (e.g. smart lock events)
    event_type: str = ""
    event_filters: dict[str, Any] = Field(default_factory=dict)


class TimeWindowSpec(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = Field(default="生效时段", max_length=40)
    enabled: bool = True
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekdays: list[int] | None = None  # 1=Mon .. 7=Sun (None/empty = every day)
    date_start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_end: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ConditionNode(BaseModel):
    operator: ConditionOperator = "AND"
    children: list["ConditionNode"] = Field(default_factory=list)
    # Leaf fields
    device_id: str | None = None
    property: str | None = None
    value: Any = None
    # Time range condition (e.g. 21:00 - 06:00)
    start_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    weekdays: list[int] | None = None
    date_start: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    date_end: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    time_windows: list[TimeWindowSpec] | None = None
    # STATE_DURATION seconds
    duration_seconds: int | None = Field(default=None, ge=1, le=86400)


ConditionNode.model_rebuild()


class ActionSpec(BaseModel, extra="forbid"):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:10])
    type: ActionType
    device_id: str | None = None
    property: str | None = None
    value: Any = None
    params: dict[str, Any] = Field(default_factory=dict)
    # Ownership & safety flags
    skip_if_already_active: bool = False
    claim_ownership: bool = False
    require_ownership: bool = False
    # Delay / wait_until
    delay_seconds: int | None = Field(default=None, ge=1, le=86400)
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    wait_condition: ConditionNode | None = None
    # Delayed follow-up actions (executed by persistent DelayedTaskScheduler)
    then_actions: list["ActionSpec"] = Field(default_factory=list)
    else_actions: list["ActionSpec"] = Field(default_factory=list)
    # Condition branch (IF / THEN / ELSE)
    condition: ConditionNode | None = None
    # Nested action group
    actions: list["ActionSpec"] = Field(default_factory=list)
    # Scene execution
    scene_id: str | None = None
    # Cancel task target
    target_automation_id: str | None = None
    cancel_reason: str | None = None
    # Notification action
    title: str | None = Field(default=None, max_length=80)
    message: str | None = Field(default=None, max_length=300)
    notify_event: Literal["always", "on_success", "on_failure", "on_partial"] = "always"
    notify_channels: list[str] = Field(default_factory=list)
    notify_severity: Literal["info", "warning", "error"] = "info"
    notify_category: str = ""
    target_view: str = ""
    include_preview_link: bool = False


ActionSpec.model_rebuild()


class ExitConditionSpec(BaseModel, extra="forbid"):
    enabled: bool = False
    triggers: list[TriggerSpec] = Field(default_factory=list)
    conditions: ConditionNode | None = None
    # Re-verify real device state before firing exit actions
    verify_real_state: bool = True
    cancel_delayed_tasks: bool = True
    actions: list[ActionSpec] = Field(default_factory=list)


class ExecutionPolicy(BaseModel, extra="forbid"):
    cooldown_seconds: int = Field(default=5, ge=0, le=3600)
    timeout_seconds: int = Field(default=15, ge=3, le=120)
    max_retries: int = Field(default=1, ge=0, le=3)
    overlap_policy: Literal["ignore", "restart"] = "ignore"
    respect_manual_override: bool = True
    ownership_tracking: bool = True


class _RuleInput(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_keys(cls, data: Any) -> Any:
        # The read API exposes both names. Prefer canonical fields on round-trip.
        if not isinstance(data, dict):
            return data
        result = dict(data)
        for alias, field in (("triggerType", "trigger_type"), ("exitConditions", "exit_conditions"),
                             ("executionPolicy", "execution_policy")):
            if alias in data:
                result.setdefault(field, data[alias])
        return result


class AutomationRuleCreate(_RuleInput):
    automation_id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    category: str = Field(default="通用", max_length=24)
    priority: int = Field(default=50, ge=0, le=100)
    enabled: bool = True
    sort_order: int = 0
    trigger_type: TriggerType = "device_state"
    triggers: list[TriggerSpec] = Field(min_length=1)
    conditions: ConditionNode | None = None
    actions: list[ActionSpec] = Field(min_length=1)
    exit_conditions: ExitConditionSpec | None = None
    execution_policy: ExecutionPolicy = Field(default_factory=ExecutionPolicy)

    @model_validator(mode="after")
    def validate_triggers_and_actions(self) -> "AutomationRuleCreate":
        if not self.triggers:
            raise ValueError("至少需要配置一个触发条件")
        if not self.actions:
            raise ValueError("至少需要配置一个执行动作")
        return self


class RuleVersionConflict(RuntimeError):
    """The rule changed after the editor loaded its snapshot."""


class AutomationRuleUpdate(_RuleInput):
    expected_version: int | None = Field(default=None, ge=1, strict=True)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    category: str | None = Field(default=None, max_length=24)
    priority: int | None = Field(default=None, ge=0, le=100)
    enabled: bool | None = None
    sort_order: int | None = None
    trigger_type: TriggerType | None = None
    triggers: list[TriggerSpec] | None = None
    conditions: ConditionNode | None = None
    actions: list[ActionSpec] | None = None
    exit_conditions: ExitConditionSpec | None = None
    execution_policy: ExecutionPolicy | None = None


class AutomationReorderRequest(BaseModel):
    ordered_ids: list[str] = Field(min_length=1)




class AutomationMergeRequest(BaseModel):
    rule_ids: list[str] = Field(min_length=2, max_length=6)
    name: str | None = Field(default=None, max_length=80)


class DelayedTaskExtendRequest(BaseModel):
    extend_seconds: int = Field(ge=10, le=7200)


def build_night_bath_zero_cold_rule() -> AutomationRuleCreate:
    """Reference rule: 夜间浴霸智能热水联动 (21:00-06:00 Aupu heat -> Water Heater zero-cold 300s)."""
    return AutomationRuleCreate(
        automation_id="night_bath_zero_cold",
        name="夜间浴霸智能热水联动",
        description="21:00至次日06:00，奥普浴霸开启强暖或弱暖时自动开启燃气热水器一键零冷水，300秒后自动关闭；提前关闭浴霸加热则立即关闭零冷水并取消延时任务（尊重用户手动操作）。",
        enabled=True,
        sort_order=0,
        trigger_type="device_state",
        triggers=[
            TriggerSpec(
                type="device_state",
                device_id="aupu",
                property="mode",
                operator="IN",
                value=[1, 2],  # 1=弱暖风, 2=强暖风
                on_enter_only=True,
            )
        ],
        conditions=ConditionNode(
            operator="AND",
            children=[
                ConditionNode(
                    operator="TIME_RANGE",
                    start_time="21:00",
                    end_time="06:00",
                ),
                ConditionNode(
                    operator="IN",
                    device_id="aupu",
                    property="mode",
                    value=[1, 2],
                ),
            ],
        ),
        actions=[
            ActionSpec(
                id="check_zero_cold_branch",
                type="condition",
                condition=ConditionNode(
                    operator="EQ",
                    device_id="water-heater",
                    property="preheat",
                    value=False,
                ),
                then_actions=[
                    ActionSpec(
                        id="turn_on_zero_cold",
                        type="device_set_value",
                        device_id="water-heater",
                        property="preheat",
                        value=True,
                        skip_if_already_active=True,
                        claim_ownership=True,
                    ),
                    ActionSpec(
                        id="delay_300s_close_zero_cold",
                        type="delay",
                        device_id="water-heater",
                        property="preheat",
                        delay_seconds=300,
                        then_actions=[
                            ActionSpec(
                                id="auto_off_zero_cold",
                                type="device_set_value",
                                device_id="water-heater",
                                property="preheat",
                                value=False,
                                require_ownership=True,
                            )
                        ],
                    ),
                ],
                else_actions=[],
            )
        ],
        exit_conditions=ExitConditionSpec(
            enabled=True,
            triggers=[
                TriggerSpec(
                    type="device_state",
                    device_id="aupu",
                    property="mode",
                    operator="NOT_IN",
                    value=[1, 2],
                    on_enter_only=True,
                )
            ],
            conditions=ConditionNode(
                operator="NOT_IN",
                device_id="aupu",
                property="mode",
                value=[1, 2],
            ),
            verify_real_state=True,
            cancel_delayed_tasks=True,
            actions=[
                ActionSpec(
                    id="exit_close_zero_cold",
                    type="device_set_value",
                    device_id="water-heater",
                    property="preheat",
                    value=False,
                    require_ownership=True,
                )
            ],
        ),
        execution_policy=ExecutionPolicy(
            cooldown_seconds=5,
            timeout_seconds=15,
            max_retries=1,
            overlap_policy="ignore",
            respect_manual_override=True,
            ownership_tracking=True,
        ),
    )
