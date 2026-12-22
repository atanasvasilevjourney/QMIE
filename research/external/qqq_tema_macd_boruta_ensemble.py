
import pandas as pd
import numpy as np
from itertools import product
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance
import matplotlib.pyplot as plt

DATA_URL = "https://raw.githubusercontent.com/AllenAnZifeng/Stock/main/MacroTrends_Data_Download_QQQ.csv"

FASTS   = [5, 8, 10, 12, 15, 20]
SLOWS   = [21, 26, 34, 40, 50, 63, 75, 100]
SIGNALS = [3, 5, 7, 9, 12]
HORIZON = 10

TRAIN_END = "2015-12-31"
VAL_END   = "2020-12-31"

def tema(s, n):
    e1 = s.ewm(span=n, adjust=False, min_periods=n).mean()
    e2 = e1.ewm(span=n, adjust=False, min_periods=n).mean()
    e3 = e2.ewm(span=n, adjust=False, min_periods=n).mean()
    return 3*e1 - 3*e2 + e3

def zscore(s, w=126):
    m = s.rolling(w).mean()
    sd = s.rolling(w).std()
    return (s-m) / sd.replace(0, np.nan)

def sharpe(r):
    r = r.dropna()
    if len(r) < 2 or r.std() == 0:
        return np.nan
    return np.sqrt(252) * r.mean() / r.std()

def max_dd(eq):
    return (eq / eq.cummax() - 1).min()

def cagr(eq):
    if len(eq) < 2:
        return np.nan
    years = (eq.index[-1]-eq.index[0]).days / 365.25
    return eq.iloc[-1]**(1/years)-1 if years > 0 else np.nan

# ---- Load data ----
raw = pd.read_csv(DATA_URL, skiprows=10)
raw.columns = [c.strip().lower() for c in raw.columns]
raw["date"] = pd.to_datetime(raw["date"])
raw = raw.set_index("date").sort_index()
raw = raw[["open","high","low","close","volume"]].apply(pd.to_numeric, errors="coerce").dropna()

close = raw["close"]

# ---- Grid features ----
features = {}
grid_rows = []

for fast, slow, signal in product(FASTS, SLOWS, SIGNALS):
    if fast >= slow:
        continue

    ft = tema(close, fast)
    st = tema(close, slow)
    macd = ft - st
    sig = tema(macd, signal)
    hist = macd - sig

    name = f"TEMA_{fast}_{slow}_{signal}"
    features[f"{name}_hist"] = hist
    features[f"{name}_hist_slope"] = hist.diff()
    features[f"{name}_macd"] = macd
    features[f"{name}_macd_slope"] = macd.diff()
    features[f"{name}_hist_z"] = zscore(hist)
    features[f"{name}_macd_z"] = zscore(macd)
    features[f"{name}_macd_gt_signal"] = (macd > sig).astype(float)
    features[f"{name}_macd_gt_zero"] = (macd > 0).astype(float)
    features[f"{name}_price_gt_slowtema"] = (close > st).astype(float)
    features[f"{name}_slowtema_slope"] = st.pct_change()

X = pd.DataFrame(features, index=close.index)

# Future target: positive 10-session return, shifted so today's features
# can only affect tomorrow onward.
future_ret = close.shift(-HORIZON) / close - 1
y = (future_ret > 0).astype(int)

# ---- Candidate grid scoring ----
# Signal is known at today's close; return is earned from next close onward.
for fast, slow, signal in product(FASTS, SLOWS, SIGNALS):
    if fast >= slow:
        continue
    name = f"TEMA_{fast}_{slow}_{signal}"
    h = X[f"{name}_hist"]
    position = (h > 0).astype(float).shift(1).fillna(0)
    daily_ret = close.pct_change().fillna(0) * position

    val = daily_ret.loc["2016-01-01":"2020-12-31"]
    grid_rows.append({
        "fast": fast, "slow": slow, "signal": signal,
        "validation_sharpe": sharpe(val),
        "validation_return": (1+val).prod()-1,
        "validation_max_dd": max_dd((1+val).cumprod()),
        "trades": int(position.loc["2016-01-01":"2020-12-31"].diff().abs().sum()/2)
    })

grid = pd.DataFrame(grid_rows).sort_values("validation_sharpe", ascending=False)
top = grid.head(20).copy()

# ---- Boruta-style selection on TRAIN only ----
train_mask = (X.index <= pd.Timestamp(TRAIN_END)) & y.notna()
X_train = X.loc[train_mask].replace([np.inf,-np.inf], np.nan)
y_train = y.loc[train_mask]
valid_cols = X_train.columns[X_train.notna().mean() > .95]
X_train = X_train[valid_cols].ffill().bfill()

rf = RandomForestClassifier(
    n_estimators=500,
    max_depth=6,
    min_samples_leaf=20,
    class_weight="balanced_subsample",
    random_state=42,
    n_jobs=-1
)
rf.fit(X_train, y_train)

real_imp = pd.Series(rf.feature_importances_, index=X_train.columns)

rng = np.random.default_rng(42)
shadow_max = []
for _ in range(30):
    shadow = X_train.copy()
    for c in shadow.columns:
        shadow[c] = rng.permutation(shadow[c].to_numpy())
    rf_s = RandomForestClassifier(
        n_estimators=250,
        max_depth=6,
        min_samples_leaf=20,
        class_weight="balanced_subsample",
        random_state=int(rng.integers(1_000_000)),
        n_jobs=-1
    )
    rf_s.fit(shadow, y_train)
    shadow_max.append(rf_s.feature_importances_.max())

shadow_threshold = float(np.quantile(shadow_max, 0.95))
boruta = pd.DataFrame({
    "feature": real_imp.index,
    "importance": real_imp.values
})
boruta["shadow_95_threshold"] = shadow_threshold
boruta["status"] = np.where(
    boruta["importance"] > shadow_threshold, "confirmed", "rejected"
)
boruta = boruta.sort_values("importance", ascending=False)

# Keep only selected MACD/TEMA features, and avoid blindly overweighting
# dozens of near-duplicates by equal weighting after per-feature scaling.
selected = boruta.loc[boruta["status"]=="confirmed", "feature"].tolist()
selected = [c for c in selected if ("hist" in c or "macd" in c)]

# ---- Ensemble ----
scores = []
for c in selected:
    s = zscore(X[c], 126).clip(-3, 3) / 3
    scores.append(s.rename(c))

if not scores:
    raise RuntimeError("Boruta selected no MACD/TEMA features. Relax the selection rule.")

score = pd.concat(scores, axis=1).mean(axis=1)

# Hysteresis: enter only with positive conviction, exit at <= 0.
ENTRY = 0.20
EXIT = 0.00
state = pd.Series(0.0, index=score.index)

for i in range(1, len(score)):
    prev = state.iloc[i-1]
    s = score.iloc[i]
    if np.isnan(s):
        state.iloc[i] = prev
    elif prev == 0 and s >= ENTRY:
        state.iloc[i] = 1.0
    elif prev == 1 and s <= EXIT:
        state.iloc[i] = 0.0
    else:
        state.iloc[i] = prev

position = state.shift(1).fillna(0)
daily_ret = close.pct_change().fillna(0) * position
equity = (1+daily_ret).cumprod()

# ---- Benchmark ----
bh_ret = close.pct_change().fillna(0)
bh_eq = (1+bh_ret).cumprod()

def stats(name, r, eq):
    return {
        "strategy": name,
        "CAGR": cagr(eq),
        "AnnVol": r.std()*np.sqrt(252),
        "Sharpe": sharpe(r),
        "MaxDD": max_dd(eq),
        "TotalReturn": eq.iloc[-1]-1,
        "Exposure": position.mean() if name != "QQQ Buy & Hold" else 1.0
    }

results = pd.DataFrame([
    stats("TEMA-MACD Boruta Ensemble", daily_ret, equity),
    stats("QQQ Buy & Hold", bh_ret, bh_eq)
])

# ---- OOS breakdown ----
oos = daily_ret.loc["2021-01-01":]
oos_eq = (1+oos).cumprod()
oos_bh = bh_ret.loc["2021-01-01":]
oos_bh_eq = (1+oos_bh).cumprod()

oos_results = pd.DataFrame([
    stats("Ensemble OOS 2021+", oos, oos_eq),
    stats("QQQ B&H OOS 2021+", oos_bh, oos_bh_eq)
])

grid.to_csv("qqq_tema_macd_grid_results.csv", index=False)
boruta.to_csv("qqq_tema_macd_boruta_results.csv", index=False)
pd.DataFrame({
    "close": close,
    "ensemble_score": score,
    "position": position,
    "strategy_equity": equity,
    "qqq_equity": bh_eq
}).to_csv("qqq_tema_macd_ensemble_timeseries.csv")

results.to_csv("qqq_tema_macd_summary.csv", index=False)
oos_results.to_csv("qqq_tema_macd_oos_summary.csv", index=False)

print("\nTOP GRID CONFIGS")
print(top.to_string(index=False))
print("\nBORUTA CONFIRMED")
print(boruta[boruta.status=="confirmed"].head(30).to_string(index=False))
print("\nFULL RESULTS")
print(results.to_string(index=False))
print("\nOOS RESULTS")
print(oos_results.to_string(index=False))
print("\nFiles written:")
print("qqq_tema_macd_grid_results.csv")
print("qqq_tema_macd_boruta_results.csv")
print("qqq_tema_macd_ensemble_timeseries.csv")
print("qqq_tema_macd_summary.csv")
print("qqq_tema_macd_oos_summary.csv")
