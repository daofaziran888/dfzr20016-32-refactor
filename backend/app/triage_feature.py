"""Local TF-IDF nearest-example classifier with abstention and reviewed examples.
Plus feature endpoints exposing cross-module business logic.
"""

from collections import Counter
from contextlib import closing
from math import log, sqrt
import os
from pathlib import Path
import re
import sqlite3

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/triage", tags=["反馈分拣"])

# 示例分类数据
SAMPLES = {
    "播放体验": [
        "视频播放时画面卡顿没有声音",
        "暂停后重新播放音频会断断续续",
        "调整播放速度以后字幕不同步",
        "播放器一直缓冲，进度条无法拖动",
    ],
    "账户登录": [
        "换了手机号以后登录收不到验证码",
        "账户登录提示验证码过期",
        "找回密码后账号无法登录",
        "登录页面验证身份后又跳回登录页",
    ],
    "内容检索": [
        "搜索关键词没有对应结果",
        "搜索结果翻页后重复出现",
        "筛选日期以后找不到文章",
        "检索内容时建议词和标题不匹配",
    ],
    "支付退款": [
        "支付完成但订单显示未付款",
        "申请退款后一直处理中",
        "退款金额与实际支付不一致",
        "信用卡已经扣款但交易失败",
    ],
    "账户安全": [
        "账号疑似被盗异地登录提醒",
        "修改密码后绑定的设备全部掉线",
        "人脸识别认证通过后提示版本过低",
        "短信验证码被拦截仍未登录成功",
    ],
}


class Input(BaseModel):
    text: str = Field(min_length=2, max_length=1500, pattern=r"\S")


class Review(BaseModel):
    label: str


def _connect():
    path = Path(os.environ.get("TRIAGE_DB", "runtime/triage.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        "CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY, text TEXT NOT NULL, suggested TEXT, score REAL, example TEXT, reviewed TEXT)"
    )
    return db


def _tokens(text):
    chunks = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower())
    return Counter(
        token
        for chunk in chunks
        for token in (
            [chunk]
            if chunk.isascii() or len(chunk) == 1
            else [chunk[i : i + 2] for i in range(len(chunk) - 1)]
        )
    )


def _classify(text, examples):
    documents = [_tokens(sample) for _, sample in examples]
    frequency = Counter(term for doc in documents for term in doc)

    def vector(counts):
        return {
            t: (1 + log(n)) * (1 + log((1 + len(documents)) / (1 + frequency[t])))
            for t, n in counts.items()
        }

    query = vector(_tokens(text))
    query_norm = sqrt(sum(v * v for v in query.values()))
    scores = {}
    for (label, sample), doc in zip(examples, documents):
        vec = vector(doc)
        denom = query_norm * sqrt(sum(v * v for v in vec.values()))
        sim = sum(v * vec.get(t, 0) for t, v in query.items()) / denom if denom else 0
        if label not in scores or sim > scores[label][0]:
            scores[label] = (sim, sample)
    ranked = sorted(scores, key=lambda label: scores[label][0], reverse=True)
    best = ranked[0]
    score, sample = scores[best]
    runner_up = scores[ranked[1]][0] if len(ranked) > 1 else 0.0
    certain = score >= 0.18 and score - runner_up >= 0.055
    return (best if certain else None, round(score, 4), sample if score else None)


@router.post("/predict")
def predict(item: Input):
    text = item.text.strip()
    if len(text) < 2:
        raise HTTPException(422, "请至少输入两个字符")
    with closing(_connect()) as db, db:
        base = [(k, s) for k, samples in SAMPLES.items() for s in samples]
        corpus = {sample: label for label, sample in base}
        for row in db.execute(
            "SELECT text,reviewed FROM feedback WHERE reviewed IS NOT NULL ORDER BY id"
        ):
            corpus[row["text"]] = row["reviewed"]
        label, score, source = _classify(text, [(k, s) for s, k in corpus.items()])
        cursor = db.execute(
            "INSERT INTO feedback(text,suggested,score,example) VALUES(?,?,?,?)",
            (text, label, score, source),
        )
        return dict(
            id=cursor.lastrowid,
            text=text,
            suggested=label,
            score=score,
            example=source,
            reviewed=None,
        )


@router.get("/recent")
def recent():
    with closing(_connect()) as db:
        return {
            "labels": list(SAMPLES),
            "items": [
                dict(r)
                for r in db.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT 25")
            ],
        }


@router.post("/{item_id}/review")
def review(item_id: int, item: Review):
    if item.label not in SAMPLES:
        raise HTTPException(422, "未知主题")
    with closing(_connect()) as db, db:
        if not db.execute(
            "UPDATE feedback SET reviewed=? WHERE id=?", (item.label, item_id)
        ).rowcount:
            raise HTTPException(404, "反馈不存在")
        return dict(id=item_id, reviewed=item.label)


# ---- Feature endpoints exposing cross-module business logic ----

router_feature = APIRouter(prefix="/api/feature", tags=["分拣台特性"])


class InquiryWithPredict(BaseModel):
    用户编号: str
    咨询内容: str
    咨询渠道: str
    负责人: str = "系统"


@router_feature.post("/inquiry-with-predict")
def inquiry_with_predict(item: InquiryWithPredict):
    """一站式登记咨询并自动触发意图预测。"""
    from app.services.inquiry import InquiryService
    svc = InquiryService()
    values = {
        "用户编号": item.用户编号,
        "咨询内容": item.咨询内容,
        "咨询渠道": item.咨询渠道,
        "负责人": item.负责人,
        "登记时间": "",
        "登记编号": "",
        "生效版本": "v1.0",
        "备注说明": "",
    }
    entry, missing = svc.create_entry(values)
    if missing:
        raise HTTPException(422, f"缺少字段: {', '.join(missing)}")

    # 获取刚刚自动生成的预测结果
    from app.store import store
    predictions = [r for r in store.rows("intent_predict") if r.get("原始咨询") == item.咨询内容]
    return {
        "inquiry": entry,
        "prediction": predictions[-1] if predictions else None,
    }


@router_feature.get("/model-stats")
def get_model_stats():
    """获取当前模型统计指标。"""
    from app.services.model_stats import ModelStatsService
    svc = ModelStatsService()
    return svc.compute_current_stats()


@router_feature.get("/quality-report")
def quality_report():
    """获取质检统计数据。"""
    from app.services.quality import QualityService
    svc = QualityService()
    return svc.get_quality_stats()


@router_feature.get("/sla-status")
def sla_status():
    """获取SLA超时统计。"""
    from app.services.sla import SlaService
    svc = SlaService()
    return svc.get_overtime_stats()


@router_feature.get("/routing-table")
def routing_table():
    """获取当前路由规则映射表。"""
    from app.services.routing import RoutingService
    svc = RoutingService()
    return svc.get_routing_table()


@router_feature.get("/thresholds")
def get_thresholds():
    """获取当前有效阈值配置（既有接口：只含管理员已确认的有效项）。"""
    from app.services.threshold import ThresholdService
    svc = ThresholdService()
    return svc.get_all_thresholds()


@router_feature.get("/thresholds/effective-config")
def get_threshold_effective_config():
    """配置页核对用：已确认项与模型缺省项分开返回。

    已确认项带记录出处；缺省项标注 source=default，
    不会被当成管理员确认过的记录。
    """
    from app.services.threshold import ThresholdService
    svc = ThresholdService()
    return svc.get_effective_config()


@router_feature.get("/triage-receipt/{prediction_id}")
def get_triage_receipt(prediction_id: int):
    """分流判例回执：打开人工复核时核对该次预测实际用过的参数与默认值来源。

    - basis 来自预测发生时冻结的快照，配置页之后刷新、阈值再发布都不改变它；
    - current_config 独立读取此刻最新的有效配置，便于对照但不回写历史依据；
    - linked_review 给出该预测自动转出的人工复核记录。
    """
    from app.services.threshold import ThresholdService
    from app.store import store
    from app.threshold_settings import ThresholdSnapshot

    prediction = store.find("intent_predict", prediction_id)
    if prediction is None:
        raise HTTPException(404, f"预测结果 {prediction_id} 不存在")

    basis = ThresholdSnapshot.from_dict(prediction.get("阈值依据"))
    linked_reviews = [
        row for row in store.rows("human_review")
        if row.get("关联预测ID") == prediction_id
    ]
    return {
        "prediction": prediction,
        "basis": basis.to_dict() if basis is not None else None,
        "basis_legacy": basis is None,
        "linked_review": linked_reviews[-1] if linked_reviews else None,
        "current_config": ThresholdService().get_effective_config(),
    }


@router_feature.get("/escalation-check")
def escalation_check():
    """检查SLA超时情况并返回待升级列表。"""
    from app.services.escalation import EscalationService
    svc = EscalationService()
    return svc.check_sla_and_escalate()


@router_feature.get("/label-distribution")
def label_distribution():
    """获取标注数据类别分布。"""
    from app.services.label_tool import LabelToolService
    svc = LabelToolService()
    return svc.get_label_distribution()


@router_feature.get("/feedback-stats")
def feedback_stats():
    """获取用户反馈统计。"""
    from app.services.feedback import FeedbackService
    svc = FeedbackService()
    return svc.get_feedback_stats()


@router_feature.get("/agent-workload")
def agent_workload():
    """获取坐席工作负载统计。"""
    from app.services.agent import AgentService
    svc = AgentService()
    return svc.get_agent_workload()