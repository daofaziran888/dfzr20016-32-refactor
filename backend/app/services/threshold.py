"""阈值配置领域服务：管理意图预测置信度阈值、SLA时效限制等动态可调参数，配置变更影响分类精度和流程路由。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.threshold_settings import effective_config, resolve_param


class ThresholdService(BaseModuleService):
    MODULE = "threshold"
    ENTITY = "配置参数"
    OPERATION_TERM = "更新阈值"
    ACTION_HOLD = None
    LIST_FIELDS = ["参数名称", "当前阈值", "生效时间", "调整原因", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["参数名称", "当前阈值", "生效时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"更新阈值": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    VALID_PARAMS = ["min_confidence", "confidence_margin", "sla_first_response", "sla_resolution",
                    "max_batch_size", "quality_sample_rate"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [f for f in self.REQUIRED_FIELDS if not str(values.get(f) or "").strip()]
        if missing:
            return None, missing

        param_name = str(values.get("参数名称", ""))
        if param_name not in self.VALID_PARAMS:
            return None, [f"参数名称需为: {', '.join(self.VALID_PARAMS)}"]

        try:
            float(values.get("当前阈值", 0))
        except (ValueError, TypeError):
            return None, ["当前阈值需为数值"]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["生效时间"] = entry.get("生效时间") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        entry["登记编号"] = entry.get("登记编号") or f"THRE-{entry['id']:04d}"
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不在可执行范围内"

        if action == "更新阈值":
            # 先撤回同参数名的其他已确认配置
            param_name = entry.get("参数名称", "")
            for row in store.rows(self.MODULE):
                if (row.get("id") != entry_id
                        and row.get("参数名称") == param_name
                        and row.get("status") == "已确认"):
                    row["status"] = "已撤回"
                    row["pending"] = False

            entry["生效时间"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
            entry["status"] = "已确认"
            entry["pending"] = False
            return entry, f"{self.ENTITY}「{param_name}」已更新为{entry.get('当前阈值')}"

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def get_effective_threshold(self, param_name: str) -> float | None:
        """获取当前已确认参数的有效阈值值；无有效已确认记录时返回 None。

        与意图预测共用 threshold_settings 的读法：显式确认为 0 仍返回 0，
        只有缺项（无已确认记录或数值无法解析）才返回 None。
        """
        resolved = resolve_param(param_name)
        if resolved.source == "confirmed":
            return resolved.value
        return None

    def get_all_thresholds(self) -> dict[str, Any]:
        """获取所有当前有效的参数阈值（既有配置接口，只展示有效项）。

        保持原行为：只返回已确认且数值有效的参数，默认值不会混进来，
        因此配置页不会把模型缺省值当成管理员确认过的记录。
        """
        return {
            item["name"]: item["value"]
            for item in effective_config(self.VALID_PARAMS)["confirmed"]
        }

    def get_effective_config(self) -> dict[str, Any]:
        """配置页核对用：已确认项、缺省项、未配置项分开返回。

        已确认项带记录出处（登记编号、生效时间、生效版本）；
        缺省项明确标注 source=default，仅用于判停，不冒充确认记录。
        """
        return effective_config(self.VALID_PARAMS)