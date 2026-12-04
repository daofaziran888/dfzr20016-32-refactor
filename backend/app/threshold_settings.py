"""阈值参数的统一读法。

阈值配置页与意图预测共用本模块解析「当前确认的有效参数」，
避免两处各写一遍、对缺项和零值的理解不一致。

关键约定：
- 只有状态为「已确认」的阈值记录才算管理员确认过的有效项；
- 显式确认为 0 的阈值仍然有效，零值不会被当成缺项；
- 缺项（没有已确认记录，或已确认记录的数值无法解析）与模型默认值分开表达，
  配置页不会把默认值伪装成管理员确认过的记录；
- 一次判断在开始时抓取一份只读快照，此后配置页刷新、阈值再发布都不改变
  这次判断实际使用的依据。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.store import store

# 阈值模块沿用配置页原字段，参数名清单仍是配置页登记时校验的那一份。
THRESHOLD_MODULE = "threshold"
CONFIRMED_STATUS = "已确认"

# 意图预测判停用的参数与缺省处理：只有预测实际读取的两个参数有模型默认值。
PREDICTION_DEFAULTS: dict[str, float] = {
    "min_confidence": 0.15,
    "confidence_margin": 0.05,
}


def now_minute() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _coerce_number(raw: Any) -> float | None:
    """把登记值解析成数值；无法解析时返回 None（按缺项处理，不猜测内容）。"""
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


@dataclass(frozen=True)
class ResolvedParam:
    """单个参数的一次解析结果，出处和数值同样重要。"""

    name: str
    value: float
    source: str  # confirmed=管理员已确认记录；default=模型缺省
    default_value: float | None = None
    # 来自已确认记录时保留记录出处，供人工复核核对「实际确认参数的读法」。
    record_id: int | None = None
    登记编号: str | None = None
    生效时间: str | None = None
    生效版本: str | None = None
    note: str = ""


@dataclass(frozen=True)
class ThresholdSnapshot:
    """一次判断开始时抓取的只读参数快照。"""

    captured_at: str
    params: dict[str, ResolvedParam] = field(default_factory=dict)

    def value(self, name: str) -> float:
        return self.params[name].value

    def to_dict(self) -> dict[str, Any]:
        return {
            "captured_at": self.captured_at,
            "params": {name: _param_to_dict(param) for name, param in self.params.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ThresholdSnapshot | None":
        if not data or not isinstance(data, dict):
            return None
        params = {
            name: _param_from_dict(item)
            for name, item in (data.get("params") or {}).items()
        }
        return cls(captured_at=str(data.get("captured_at", "")), params=params)


def _param_to_dict(param: ResolvedParam) -> dict[str, Any]:
    return {
        "name": param.name,
        "value": param.value,
        "source": param.source,
        "default_value": param.default_value,
        "record_id": param.record_id,
        "登记编号": param.登记编号,
        "生效时间": param.生效时间,
        "生效版本": param.生效版本,
        "note": param.note,
    }


def _param_from_dict(data: dict[str, Any]) -> ResolvedParam:
    return ResolvedParam(
        name=str(data.get("name", "")),
        value=float(data.get("value", 0.0)),
        source=str(data.get("source", "default")),
        default_value=data.get("default_value"),
        record_id=data.get("record_id"),
        登记编号=data.get("登记编号"),
        生效时间=data.get("生效时间"),
        生效版本=data.get("生效版本"),
        note=str(data.get("note", "")),
    )


def _find_confirmed_row(param_name: str) -> dict[str, Any] | None:
    """返回当前已确认的参数记录。沿用原读法：取第一条已确认记录。"""
    for row in store.rows(THRESHOLD_MODULE):
        if row.get("参数名称") == param_name and row.get("status") == CONFIRMED_STATUS:
            return row
    return None


def resolve_param(param_name: str, default: float | None = None) -> ResolvedParam:
    """解析单个参数：已确认记录优先（含显式零值），缺项时才使用默认值。

    已确认记录的数值无法解析时按缺项处理，而不是把错误文本当成有效阈值。
    """
    row = _find_confirmed_row(param_name)
    if row is not None:
        value = _coerce_number(row.get("当前阈值"))
        if value is not None:
            return ResolvedParam(
                name=param_name,
                value=value,
                source="confirmed",
                default_value=default,
                record_id=row.get("id"),
                登记编号=row.get("登记编号"),
                生效时间=row.get("生效时间"),
                生效版本=row.get("生效版本"),
                note="管理员已确认配置",
            )
        # 记录存在但数值无法解析：保留出处，判定按缺省走，回执里能看出原因。
        if default is not None:
            return ResolvedParam(
                name=param_name,
                value=default,
                source="default",
                default_value=default,
                record_id=row.get("id"),
                登记编号=row.get("登记编号"),
                生效时间=row.get("生效时间"),
                生效版本=row.get("生效版本"),
                note="已确认记录数值无法解析，按模型缺省值处理",
            )
        return ResolvedParam(
            name=param_name,
            value=0.0,
            source="missing",
            default_value=None,
            record_id=row.get("id"),
            登记编号=row.get("登记编号"),
            生效时间=row.get("生效时间"),
            生效版本=row.get("生效版本"),
            note="已确认记录数值无法解析，且无模型缺省值",
        )

    if default is not None:
        return ResolvedParam(
            name=param_name,
            value=default,
            source="default",
            default_value=default,
            note="无已确认配置，按模型缺省值处理",
        )
    return ResolvedParam(
        name=param_name,
        value=0.0,
        source="missing",
        default_value=None,
        note="无已确认配置，且无模型缺省值",
    )


def capture_prediction_snapshot() -> ThresholdSnapshot:
    """意图预测开始时抓取判停参数快照，出处随预测结果一并留痕。"""
    params = {
        name: resolve_param(name, default)
        for name, default in PREDICTION_DEFAULTS.items()
    }
    return ThresholdSnapshot(captured_at=now_minute(), params=params)


def effective_config(param_names: list[str]) -> dict[str, Any]:
    """配置页使用：已确认项与缺省处理分开，缺省值不冒充确认记录。

    - confirmed: 当前已确认且数值有效的参数（显式零值同样在这里）；
    - defaults:  模型对缺项使用的默认值，明确标注并非管理员确认；
    - unconfigured: 既无已确认记录、模型也没有默认值的参数。
    """
    confirmed: list[dict[str, Any]] = []
    defaults: list[dict[str, Any]] = []
    unconfigured: list[dict[str, Any]] = []
    for name in param_names:
        resolved = resolve_param(name, PREDICTION_DEFAULTS.get(name))
        if resolved.source == "confirmed":
            confirmed.append(_param_to_dict(resolved))
        elif resolved.source == "default":
            defaults.append(_param_to_dict(resolved))
        else:
            unconfigured.append(_param_to_dict(resolved))
    return {
        "captured_at": now_minute(),
        "confirmed": confirmed,
        "defaults": defaults,
        "unconfigured": unconfigured,
    }
