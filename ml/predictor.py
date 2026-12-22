from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd

MODEL = Path(__file__).with_name("lead_scoring_model.joblib")


def seniority(title: str | None) -> str:
    t = (title or "").lower()
    if any(
        word in t
        for word in ("chief", "ceo", "cto", "cfo", "vp ", "founder", "president")
    ):
        return "Executive"
    if any(word in t for word in ("manager", "director", "head")):
        return "Manager"
    return "Individual"


@lru_cache
def artifact() -> dict:
    return joblib.load(MODEL)


def predict_lead(lead_dict: dict) -> dict:
    row = dict(lead_dict)
    row.setdefault("title_seniority", seniority(row.get("title")))
    probability = float(artifact()["pipeline"].predict_proba(pd.DataFrame([row]))[0, 1])
    score = round(100 * probability)
    return dict(
        conversion_probability=probability,
        score_0_100=score,
        priority_tier="Hot" if score >= 70 else "Warm" if score >= 40 else "Cold",
    )
