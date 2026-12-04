"""意图预测领域服务：TF-IDF 文本分类 + 置信度阈值 + 低置信度转人工复核。"""
from __future__ import annotations

from collections import Counter
from math import log, sqrt
import re
from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.threshold_settings import ThresholdSnapshot, capture_prediction_snapshot


def _tokenize(text: str) -> Counter:
    """中文按 bigram 切词，英文按单词切词。"""
    chunks = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower())
    tokens: Counter = Counter()
    for chunk in chunks:
        if chunk.isascii() or len(chunk) == 1:
            tokens[chunk] += 1
        else:
            for i in range(len(chunk) - 1):
                tokens[chunk[i : i + 2]] += 1
    return tokens


def _tfidf_vector(counts: Counter, doc_count: int, freq: Counter) -> dict[str, float]:
    return {
        t: (1 + log(n)) * (1 + log((1 + doc_count) / (1 + freq[t])))
        for t, n in counts.items()
    }


def _cosine_sim(a: dict[str, float], b: dict[str, float]) -> float:
    dot = sum(v * b.get(t, 0) for t, v in a.items())
    na = sqrt(sum(v * v for v in a.values()))
    nb = sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


class IntentPredictService(BaseModuleService):
    MODULE = "intent_predict"
    ENTITY = "预测结果"
    OPERATION_TERM = "确认预测"
    ACTION_HOLD = None
    LIST_FIELDS = ["原始咨询", "预测分类", "置信度分数", "预测时间", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["原始咨询", "预测分类", "置信度分数"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认预测": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def predict_intent(self, text: str) -> dict[str, Any]:
        """对咨询文本执行 TF-IDF 意图分类，返回预测分类、置信度分数、参考样本。"""
        # 判断开始即抓取只读参数快照：此后阈值再发布、配置页再刷新，
        # 都不改变本次预测实际使用的参数出处。
        snapshot = capture_prediction_snapshot()
        text = text.strip()
        if len(text) < 2:
            return self._with_snapshot(
                {"预测分类": None, "置信度分数": 0.0, "参考样本": None, "需人工复核": True},
                snapshot,
            )

        # 收集所有已确认的意图类别及其关键词
        categories = [
            row for row in store.rows("category")
            if row.get("status") == "已确认" and row.get("启用状态") == "已启用"
        ]
        if not categories:
            return self._with_snapshot(
                {"预测分类": None, "置信度分数": 0.0, "参考样本": None, "需人工复核": True},
                snapshot,
            )

        # 收集已确认关键词库
        keywords = [
            row for row in store.rows("keyword_lib")
            if row.get("status") == "已确认"
        ]

        # 构建类别→关键词映射
        cat_keywords: dict[str, list[str]] = {}
        for cat in categories:
            cat_name = cat.get("类别名称", "")
            if cat_name not in cat_keywords:
                cat_keywords[cat_name] = []
            kw_set_raw = cat.get("关键词集", "")
            if kw_set_raw:
                cat_keywords[cat_name].extend(
                    [kw.strip() for kw in kw_set_raw.split(",") if kw.strip()]
                )
        for kw in keywords:
            cat_name = kw.get("所属类别", "")
            if cat_name in cat_keywords:
                cat_keywords[cat_name].append(kw.get("关键词", ""))

        # 构建训练样本：每个类别的关键词作为文档
        examples: list[tuple[str, str]] = []
        for cat_name, kw_list in cat_keywords.items():
            for kw_text in kw_list:
                if kw_text:
                    examples.append((cat_name, kw_text))

        # 添加已确认的标注数据作为训练样本
        for row in store.rows("label_tool"):
            if row.get("status") == "已确认":
                label = row.get("标注类别")
                raw_text = row.get("原始文本")
                if label and raw_text:
                    examples.append((label, raw_text))

        # 添加 human_review 已确认的修正记录（反馈回流）
        for row in store.rows("human_review"):
            if row.get("status") == "已确认":
                corrected = row.get("人工判定")
                original_pred = row.get("原预测分类")
                reason = row.get("修正原因", "")
                if corrected and original_pred != corrected:
                    examples.append((corrected, reason))

        if not examples:
            return self._with_snapshot(
                {"预测分类": None, "置信度分数": 0.0, "参考样本": None, "需人工复核": True},
                snapshot,
            )

        # TF-IDF 计算
        documents = [_tokenize(sample) for _, sample in examples]
        freq = Counter()
        for doc in documents:
            freq.update(doc)
        doc_count = len(documents)

        query_vec = _tfidf_vector(_tokenize(text), doc_count, freq)
        doc_vecs = [_tfidf_vector(doc, doc_count, freq) for doc in documents]

        scores: dict[str, tuple[float, str]] = {}
        for (label, sample), vec in zip(examples, doc_vecs):
            sim = _cosine_sim(query_vec, vec)
            if label not in scores or sim > scores[label][0]:
                scores[label] = (sim, sample)

        ranked = sorted(scores, key=lambda lbl: scores[lbl][0], reverse=True)
        if not ranked:
            return self._with_snapshot(
                {"预测分类": None, "置信度分数": 0.0, "参考样本": None, "需人工复核": True},
                snapshot,
            )

        best_label = ranked[0]
        best_score, best_sample = scores[best_label]
        runner_up_score = scores[ranked[1]][0] if len(ranked) > 1 else 0.0

        # 判停参数从本次快照读取，与阈值配置页共用同一份读法和缺省处理。
        min_conf = snapshot.value("min_confidence")
        margin = snapshot.value("confidence_margin")
        certain = best_score >= min_conf and best_score - runner_up_score >= margin

        return self._with_snapshot(
            {
                "预测分类": best_label if certain else f"{best_label}(低置信度)",
                "置信度分数": round(best_score, 4),
                "参考样本": best_sample,
                "需人工复核": not certain,
                "备选分类": ranked[1] if len(ranked) > 1 else None,
                "备选分数": round(runner_up_score, 4) if len(ranked) > 1 else 0.0,
            },
            snapshot,
        )

    @staticmethod
    def _with_snapshot(result: dict[str, Any], snapshot: ThresholdSnapshot) -> dict[str, Any]:
        """把本次实际使用的判停参数及出处附到预测结果上，供分流判例回执核对。"""
        result["阈值依据"] = snapshot.to_dict()
        return result

    def compute_model_stats(self) -> dict[str, Any]:
        """基于已确认的预测结果和人工复核计算模型统计数据。"""
        predictions = [
            row for row in store.rows("intent_predict")
            if row.get("status") == "已确认"
        ]
        reviews = [
            row for row in store.rows("human_review")
            if row.get("status") == "已确认"
        ]

        total = len(predictions)
        reviewed = len(reviews)
        correct = sum(
            1 for pred in predictions
            if any(
                rev.get("登记编号") == pred.get("登记编号") and
                rev.get("原预测分类") == rev.get("人工判定")
                for rev in reviews
            )
        )

        return {
            "total_predictions": total,
            "reviewed_count": reviewed,
            "correct_count": correct,
            "accuracy": round(correct / total, 4) if total else 0.0,
            "review_ratio": round(reviewed / total, 4) if total else 0.0,
        }