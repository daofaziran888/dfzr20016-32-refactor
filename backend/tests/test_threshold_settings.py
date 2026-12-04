"""共享阈值读法、判停快照与分流判例回执的测试。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.helpers import seed_row  # noqa: E402


def _confirmed_threshold(param_name: str, value: str) -> int:
    return seed_row(
        "threshold",
        参数名称=param_name,
        当前阈值=value,
        status="已确认",
        生效时间="2026-11-29 10:00",
        调整原因="测试",
        登记编号=f"TH-{param_name}",
        负责人="t",
        生效版本="v1",
        备注说明="",
    )


class TestSharedThresholdReading:
    def test_defaults_used_when_unconfigured(self):
        from app.threshold_settings import capture_prediction_snapshot

        snapshot = capture_prediction_snapshot()
        assert snapshot.value("min_confidence") == 0.15
        assert snapshot.value("confidence_margin") == 0.05
        assert snapshot.params["min_confidence"].source == "default"
        assert snapshot.params["min_confidence"].default_value == 0.15

    def test_confirmed_value_overrides_default_and_keeps_provenance(self):
        from app.threshold_settings import capture_prediction_snapshot

        row_id = _confirmed_threshold("min_confidence", "0.30")
        snapshot = capture_prediction_snapshot()
        param = snapshot.params["min_confidence"]
        assert param.source == "confirmed"
        assert param.value == 0.30
        assert param.record_id == row_id
        assert param.登记编号 == "TH-min_confidence"

    def test_explicit_zero_is_valid_not_missing(self):
        # 显式确认为 0 的分差仍是有效配置，不能被当成缺项退回默认值。
        from app.services.threshold import ThresholdService
        from app.threshold_settings import capture_prediction_snapshot

        _confirmed_threshold("confidence_margin", "0")
        assert ThresholdService().get_effective_threshold("confidence_margin") == 0.0

        snapshot = capture_prediction_snapshot()
        param = snapshot.params["confidence_margin"]
        assert param.source == "confirmed"
        assert param.value == 0.0
        assert param.default_value == 0.05

        all_thresholds = ThresholdService().get_all_thresholds()
        assert all_thresholds["confidence_margin"] == 0.0

    def test_unparseable_confirmed_value_falls_back_to_default(self):
        from app.threshold_settings import resolve_param

        _confirmed_threshold("min_confidence", "不是数值")
        param = resolve_param("min_confidence", 0.15)
        assert param.source == "default"
        assert param.value == 0.15
        # 出处仍指向那条无法解析的确认记录，回执里能看到原因。
        assert param.登记编号 == "TH-min_confidence"
        assert "无法解析" in param.note

    def test_effective_config_separates_confirmed_defaults_and_missing(self):
        from app.services.threshold import ThresholdService

        _confirmed_threshold("min_confidence", "0.20")
        config = ThresholdService().get_effective_config()
        confirmed_names = {item["name"] for item in config["confirmed"]}
        default_names = {item["name"] for item in config["defaults"]}
        unconfigured_names = {item["name"] for item in config["unconfigured"]}

        assert "min_confidence" in confirmed_names
        # confidence_margin 缺项但模型有默认值，归入 defaults 而非 confirmed。
        assert "confidence_margin" in default_names
        # 没有默认值的参数归入 unconfigured，不与缺省值混在一起。
        assert "sla_first_response" in unconfigured_names
        # 既有配置接口只展示有效确认项，默认值不混入。
        assert ThresholdService().get_all_thresholds() == {"min_confidence": 0.20}

    def test_draft_and_pending_rows_are_not_effective(self):
        from app.services.threshold import ThresholdService

        seed_row(
            "threshold",
            参数名称="min_confidence",
            当前阈值="0.90",
            status="待确认",
            生效时间="2026-11-29 10:00",
            调整原因="测试",
            登记编号="TH-DRAFT",
            负责人="t",
            生效版本="v1",
            备注说明="",
        )
        assert ThresholdService().get_effective_threshold("min_confidence") is None
        assert "min_confidence" not in ThresholdService().get_all_thresholds()


class TestSnapshotFreeze:
    def _predictable_category(self):
        seed_row(
            "category", 类别名称="播放体验", 关键词集="播放,视频,卡顿",
            启用状态="已启用", status="已确认", 优先级="1",
            登记编号="C01", 负责人="t", 生效版本="v1", 备注说明="",
        )
        seed_row(
            "keyword_lib", 关键词="视频播放卡顿", 所属类别="播放体验",
            status="已确认", 匹配权重="1.0", 登记编号="K01",
            添加日期="2026-11-29", 负责人="t", 生效版本="v1", 备注说明="",
        )

    def test_prediction_carries_threshold_basis(self):
        from app.services.intent_predict import IntentPredictService

        self._predictable_category()
        _confirmed_threshold("min_confidence", "0.10")
        result = IntentPredictService().predict_intent("视频播放时画面一直卡顿")
        basis = result["阈值依据"]
        assert basis["params"]["min_confidence"]["source"] == "confirmed"
        assert basis["params"]["min_confidence"]["value"] == 0.10
        assert basis["params"]["confidence_margin"]["source"] == "default"

    def test_snapshot_frozen_against_later_publish(self):
        # 运营发布门槛之后，已读过参数的咨询仍按当时的版本算分：
        # 先预测并落库，再发布新阈值，历史预测记录里的依据不变。
        from app.services.inquiry import InquiryService
        from app.services.threshold import ThresholdService
        from app.store import store

        self._predictable_category()
        _confirmed_threshold("min_confidence", "0.05")
        _confirmed_threshold("confidence_margin", "0.01")

        entry, missing = InquiryService().create_entry({
            "用户编号": "USR-001",
            "咨询内容": "视频播放一直卡顿怎么办",
            "咨询渠道": "在线客服",
            "负责人": "测试员",
        })
        assert not missing and entry is not None

        predictions = [
            row for row in store.rows("intent_predict")
            if row.get("原始咨询") == "视频播放一直卡顿怎么办"
        ]
        assert predictions
        stored = predictions[-1]
        basis = stored["阈值依据"]
        assert basis["params"]["min_confidence"]["value"] == 0.05

        # 运营随后刷新并发布新版本。
        new_entry, _ = ThresholdService().create_entry({
            "参数名称": "min_confidence", "当前阈值": "0.80", "生效时间": "2026-12-01 09:00",
        })
        ThresholdService().run_action(new_entry["id"], "更新阈值")

        # 已办完咨询的分流依据没有被配置页刷新改写。
        stored_after = store.find("intent_predict", stored["id"])
        assert stored_after["阈值依据"]["params"]["min_confidence"]["value"] == 0.05
        # 同时最新有效配置确实已经是新版本，两份读法相互独立。
        assert ThresholdService().get_effective_threshold("min_confidence") == 0.80

    def test_auto_review_links_to_prediction(self):
        from app.services.inquiry import InquiryService
        from app.store import store

        self._predictable_category()
        _confirmed_threshold("min_confidence", "0.99")
        _confirmed_threshold("confidence_margin", "0.99")

        entry, missing = InquiryService().create_entry({
            "用户编号": "USR-002",
            "咨询内容": "视频播放一直卡顿怎么办",
            "咨询渠道": "在线客服",
            "负责人": "测试员",
        })
        assert not missing and entry is not None
        predictions = [
            row for row in store.rows("intent_predict")
            if row.get("原始咨询") == "视频播放一直卡顿怎么办"
        ]
        pred_id = predictions[-1]["id"]
        reviews = [row for row in store.rows("human_review") if row.get("关联预测ID") == pred_id]
        assert len(reviews) == 1


class TestTriageReceipt:
    def _end_to_end_prediction(self, min_conf: str = "0.10", margin: str = "0.01") -> int:
        seed_row(
            "category", 类别名称="播放体验", 关键词集="播放,视频,卡顿",
            启用状态="已启用", status="已确认", 优先级="1",
            登记编号="C02", 负责人="t", 生效版本="v1", 备注说明="",
        )
        seed_row(
            "keyword_lib", 关键词="视频播放卡顿", 所属类别="播放体验",
            status="已确认", 匹配权重="1.0", 登记编号="K02",
            添加日期="2026-11-29", 负责人="t", 生效版本="v1", 备注说明="",
        )
        _confirmed_threshold("min_confidence", min_conf)
        _confirmed_threshold("confidence_margin", margin)
        from app.services.inquiry import InquiryService
        entry, missing = InquiryService().create_entry({
            "用户编号": "USR-003",
            "咨询内容": "视频播放一直卡顿怎么办",
            "咨询渠道": "在线客服",
            "负责人": "测试员",
        })
        assert not missing and entry is not None
        from app.store import store
        return [
            row for row in store.rows("intent_predict")
            if row.get("原始咨询") == "视频播放一直卡顿怎么办"
        ][-1]["id"]

    def test_receipt_returns_frozen_basis_and_current_config(self):
        from app.services.threshold import ThresholdService
        from app.triage_feature import get_triage_receipt

        pred_id = self._end_to_end_prediction()
        receipt = get_triage_receipt(pred_id)

        assert receipt["basis_legacy"] is False
        assert receipt["basis"]["params"]["min_confidence"]["source"] == "confirmed"
        assert receipt["basis"]["params"]["min_confidence"]["value"] == 0.10
        # 同时可以独立查看此刻最新有效的配置。
        assert set(receipt["current_config"]) == {
            "captured_at", "confirmed", "defaults", "unconfigured",
        }

        # 发布新阈值后：回执依据保持旧版本，current_config 反映新版本。
        new_entry, _ = ThresholdService().create_entry({
            "参数名称": "min_confidence", "当前阈值": "0.42", "生效时间": "2026-12-02 09:00",
        })
        ThresholdService().run_action(new_entry["id"], "更新阈值")
        refreshed = get_triage_receipt(pred_id)
        assert refreshed["basis"]["params"]["min_confidence"]["value"] == 0.10
        current_confirmed = {
            item["name"]: item["value"] for item in refreshed["current_config"]["confirmed"]
        }
        assert current_confirmed["min_confidence"] == 0.42

    def test_receipt_includes_linked_review_when_low_confidence(self):
        pred_id = self._end_to_end_prediction(min_conf="0.99", margin="0.99")

        from app.triage_feature import get_triage_receipt
        receipt = get_triage_receipt(pred_id)
        assert receipt["linked_review"] is not None
        assert receipt["linked_review"]["关联预测ID"] == pred_id

    def test_receipt_unknown_prediction_raises_404(self):
        import pytest
        from fastapi import HTTPException
        from app.triage_feature import get_triage_receipt

        with pytest.raises(HTTPException) as exc_info:
            get_triage_receipt(9999)
        assert exc_info.value.status_code == 404
