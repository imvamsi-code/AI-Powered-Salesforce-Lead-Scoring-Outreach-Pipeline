from hashlib import sha256

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ml.predictor import MODEL


def history(n: int = 5000) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    size = rng.lognormal(5, 1.4, n).astype(int).clip(1, 12000)
    visits = rng.negative_binomial(3, 0.25, n)
    opens = rng.poisson(1 + visits * 0.4)
    df = pd.DataFrame(
        dict(
            company_size=size,
            annual_revenue=size * rng.integers(50000, 250000, n),
            website_visits=visits,
            email_opens=opens,
            lead_source=rng.choice(
                ["Web", "Partner Referral", "Trade Show", "Phone Inquiry", "Other"], n
            ),
            industry=rng.choice(
                [
                    "Technology",
                    "Finance",
                    "Healthcare",
                    "Manufacturing",
                    "Retail",
                    "Education",
                    "Energy",
                    "Logistics",
                ],
                n,
            ),
            title_seniority=rng.choice(["Executive", "Manager", "Individual"], n),
        )
    )
    # Sample noisy outcomes so the classifier cannot perfectly recover labels.
    logit = (
        -3.9
        + 0.16 * visits
        + 0.21 * opens
        + 0.9 * (df.lead_source == "Partner Referral")
        + 0.45 * (df.industry == "Technology")
        + 0.4 * (size > 200)
        + df.title_seniority.map({"Executive": 1.25, "Manager": 0.65, "Individual": 0})
    )
    df["converted"] = rng.binomial(1, 1 / (1 + np.exp(-logit)))
    return df


def train() -> None:
    data = history()
    y = data.pop("converted")
    x_train, x_test, y_train, y_test = train_test_split(
        data, y, stratify=y, test_size=0.2, random_state=42
    )
    categorical = ["industry", "lead_source", "title_seniority"]
    transform = ColumnTransformer(
        [
            ("categories", OneHotEncoder(handle_unknown="ignore"), categorical),
            (
                "numbers",
                StandardScaler(),
                ["annual_revenue", "website_visits", "email_opens", "company_size"],
            ),
        ]
    )
    model = Pipeline(
        [("features", transform), ("classifier", LogisticRegression(max_iter=500))]
    )
    model.fit(x_train, y_train)
    pred = model.predict(x_test)
    print("ROC-AUC", roc_auc_score(y_test, model.predict_proba(x_test)[:, 1]))
    for metric in (precision_score, recall_score, f1_score, confusion_matrix):
        print(metric.__name__, metric(y_test, pred))
    version = sha256(joblib.hash(model).encode()).hexdigest()[:12]
    joblib.dump(dict(pipeline=model, version=version), MODEL)


if __name__ == "__main__":
    train()
