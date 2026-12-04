"""离线逐月样本外检验。输入日期、收益口径及比较结果见生成的 backtest.md。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

import core
import gld_shares


ROOT = Path(__file__).resolve().parent
BASELINE = ("value_score", "momentum_12m_pct")
MODELS = {
    "baseline": BASELINE,
    "tips": (*BASELINE, "tips"),
    "official": (*BASELINE, "official_pct"),
    "both": (*BASELINE, "tips", "official_pct"),
}
DOLLAR_MODELS = {
    "baseline": BASELINE,
    "dollar": (*BASELINE, "broad_dollar"),
    "tips": MODELS["tips"],
    "dollar_tips": (*BASELINE, "broad_dollar", "tips"),
}
GLD_MODELS = {
    "baseline": BASELINE,
    "tips": MODELS["tips"],
    "gld": (*BASELINE, "gld_flow_pct"),
    "tips_gld": (*MODELS["tips"], "gld_flow_pct"),
}
REGIME_MODELS = {
    "baseline": BASELINE,
    "tips": MODELS["tips"],
    "both": MODELS["both"],
    "tips_official_interaction": (*MODELS["both"], "tips_x_official"),
}
ALL_MODELS = {**MODELS, **DOLLAR_MODELS, **GLD_MODELS, **REGIME_MODELS}
DOLLAR_CONTRASTS = {
    "dollar_vs_baseline": ("dollar", "baseline"),
    "tips_vs_baseline": ("tips", "baseline"),
    "joint_vs_baseline": ("dollar_tips", "baseline"),
    "dollar_given_tips": ("dollar_tips", "tips"),
    "tips_given_dollar": ("dollar_tips", "dollar"),
}
GLD_CONTRASTS = {"gld_given_tips": ("tips_gld", "tips")}
REGIME_CONTRASTS = {"interaction_given_both": ("tips_official_interaction", "both"),
                    "interaction_model_given_tips": ("tips_official_interaction", "tips")}
NAMES = {
    "mean": "训练期平均超额收益",
    "baseline": "实际金价分位＋12 月金价动量",
    "tips": "基线＋10 年 TIPS 实际收益率",
    "official": "基线＋央行净购金／矿产金",
    "both": "基线＋TIPS 和央行购金强度",
    "dollar": "基线＋广义美元指数",
    "dollar_tips": "基线＋广义美元指数和 TIPS",
    "gld": "基线＋GLD 季度净申赎",
    "tips_gld": "基线＋TIPS 和 GLD 季度净申赎",
    "tips_official_interaction": "基线＋TIPS、央行购金及两者交互项",
}


def load_dollar(path: Path) -> pd.Series:
    """Read exactly one vintage-aware observation per decision month, without filling gaps."""
    dates = ["date", "broad_dollar_observed", "broad_dollar_published"]
    data = pd.read_csv(path, usecols=[*dates, "broad_dollar"])
    for col in dates:
        data[col] = pd.to_datetime(data[col], format="%Y-%m-%d", errors="raise")
    if data["date"].duplicated().any() or not data["date"].dt.is_month_end.all():
        raise ValueError("美元指数决策日期须为唯一的日历月末")
    data["broad_dollar"] = pd.to_numeric(data["broad_dollar"], errors="raise")
    observed = data.loc[data["broad_dollar"].notna()]
    if (not np.isfinite(observed["broad_dollar"]).all() or (observed["broad_dollar"] <= 0).any()
            or observed[dates].isna().any().any()
            or (observed["broad_dollar_observed"] > observed["broad_dollar_published"]).any()
            or (observed["broad_dollar_published"] > observed["date"]).any()):
        raise ValueError("美元指数须为正数，观测日 ≤ 发布日 ≤ 决策日")
    return data.set_index("date")["broad_dollar"].sort_index()


def linked_dollar(legacy: pd.Series, modern: pd.Series) -> pd.Series:
    """Extend the goods-only series forward using the first simultaneous H.10 release."""
    switch = pd.Timestamp("2019-02-05")
    if legacy.empty or (legacy.index >= switch).any() or (modern.dropna().index < switch).any():
        raise ValueError("旧指数应止于 2019 年 1 月，新指数自 2019 年 2 月起使用")
    # Both are February 1 observations published on February 5. Modern input is
    # already expressed in its original (pre-June 2019) units by the data builder.
    return pd.concat([legacy, modern.loc[modern.index >= switch] * (126.1640 / 112.1594)]).sort_index()


def load_inputs(market_path: Path, official_path: Path, dollar_path: Path | None = None,
                gld_path: Path | None = None) -> pd.DataFrame:
    market = pd.read_csv(market_path)
    columns = ["date", "gold", "cpi", "tips", "cash_index"]
    if "tradable_gold" in market:
        columns.append("tradable_gold")
    market = market[columns].copy()
    if market.empty:
        raise ValueError(f"{market_path} 没有月度市场数据")
    dates = pd.DatetimeIndex(pd.to_datetime(market.pop("date"), format="%Y-%m-%d"))
    if not dates.is_month_end.all() or dates.has_duplicates:
        raise ValueError("市场日期须为唯一的日历月末")
    market.index = dates
    market = market.apply(pd.to_numeric, errors="raise").sort_index()
    positive = [key for key in ("gold", "cpi", "cash_index", "tradable_gold") if key in market]
    if np.isinf(market).any().any() or (market[positive] <= 0).any().any():
        raise ValueError("市场序列含无效价格、物价指数或现金指数")
    months = pd.date_range(market.index.min(), market.index.max(), freq="ME")
    market = market.reindex(months)
    factors = core.valuation_frame(market["gold"], market["cpi"])
    market = market.join(factors[list(BASELINE)])
    official = pd.read_csv(official_path, dtype={"period": str}, usecols=[
        "period", "available_date", "cb_tonnes", "mine_tonnes", "source"
    ])
    records = official.to_dict("records")
    market["official_pct"] = [core.official_intensity(records, date) for date in months]
    market["official_pct"] = pd.to_numeric(market["official_pct"])
    market["broad_dollar"] = np.nan if dollar_path is None else load_dollar(dollar_path).reindex(months)
    if gld_path is not None:
        filings = gld_shares.load_filings(gld_path)
        market["gld_flow_pct"] = [
            (gld_shares.reference(filings, month.date()) or {}).get("pct", np.nan) for month in months
        ]
    return market


def targets(market: pd.DataFrame, horizon: int) -> pd.DataFrame:
    # Signal after month t closes. Wait until t+1 close to enter, then hold h months.
    gold = market["tradable_gold"] if "tradable_gold" in market else market["gold"]
    cash = market["cash_index"]
    end = horizon + 1
    relative = (gold.shift(-end) / gold.shift(-1)) / (cash.shift(-end) / cash.shift(-1))
    return pd.DataFrame({
        "target": (relative - 1) * 100,
        "matures": market.index + pd.offsets.MonthEnd(end),
    }, index=market.index)


def walk_forward(panel: pd.DataFrame, features: dict, min_train: int) -> pd.DataFrame:
    """比较组的训练月和预测月完全相同。每次拟合只看到在决策月之前到期的收益。"""
    min_train = max(min_train, 1 + max(map(len, features.values())))
    needed = sorted({name for columns in features.values() for name in columns})
    sample = panel.dropna(subset=[*needed, "target"]).sort_index()
    x = sample[needed].to_numpy(dtype=float)
    y = sample["target"].to_numpy(dtype=float)
    # Rows are ordered by decision date and their maturity dates are monotonic.
    train_ends = sample["matures"].to_numpy().searchsorted(sample.index.to_numpy(), side="left")
    indices = {name: [needed.index(col) for col in cols] for name, cols in features.items()}
    predictions = []
    for row, train_end in enumerate(train_ends):
        if train_end < min_train:
            continue
        training = x[:train_end]
        center, scale = training.mean(axis=0), training.std(axis=0)
        if (scale == 0).any():
            continue
        design = (training - center) / scale
        now = (x[row] - center) / scale
        mean = float(y[:train_end].mean())
        pred = {"date": sample.index[row], "target": y[row], "mean": mean}
        for name, cols in indices.items():
            beta, _, rank, _ = np.linalg.lstsq(design[:, cols], y[:train_end] - mean, rcond=None)
            if rank < len(cols):
                break
            pred[name] = mean + now[cols] @ beta
        else:
            predictions.append(pred)
    columns = ["date", "target", "mean", *features]
    return pd.DataFrame(predictions, columns=columns).set_index("date")


def metrics(y: np.ndarray, pred: np.ndarray) -> dict:
    error = pred - y
    y_rank = pd.Series(y).rank().to_numpy()
    pred_rank = pd.Series(pred).rank().to_numpy()
    ic = np.corrcoef(y_rank, pred_rank)[0, 1] if np.ptp(pred_rank) and np.ptp(y_rank) else None
    return {
        "rmse_pp": float(np.sqrt(np.mean(error ** 2))),
        "mae_pp": float(np.mean(np.abs(error))),
        "ic": None if ic is None else float(ic),
    }


def bootstrap_blocks(index: pd.DatetimeIndex, horizon: int) -> np.ndarray | None:
    # Short samples and gaps do not support this contiguous-month approximation.
    size = len(index)
    if size < 4 * horizon or not (np.diff(index.to_period("M").asi8) == 1).all():
        return None
    rng = np.random.default_rng(4872)
    starts = rng.integers(0, size - horizon + 1, size=(1000, (size + horizon - 1) // horizon))
    return (starts[:, :, None] + np.arange(horizon)).reshape(len(starts), -1)[:, :size]


def compare(panel: pd.DataFrame, names: tuple[str, ...], horizon: int, min_train: int,
            contrasts: dict[str, tuple[str, str]] | None = None) -> dict:
    features = {name: ALL_MODELS[name] for name in names}
    common = sorted({col for cols in features.values() for col in cols})
    complete = panel.dropna(subset=[*common, "target"])
    out = {
        "status": "insufficient_data", "n": 0, "start": None, "end": None,
        "eligible_months_with_outcomes": len(complete), "models": {},
        "nonoverlapping_windows": 0,
    }
    forecast = walk_forward(panel, features, min_train)
    if forecast.empty:
        return out
    dates = forecast.index
    # Include two adjacent intervals when one's exit coincides with the next entry.
    disjoint = []
    for date in dates:
        if not disjoint or date >= disjoint[-1] + pd.offsets.MonthEnd(horizon):
            disjoint.append(date)
    out.update(status="ok", n=len(dates), start=str(dates[0].date()), end=str(dates[-1].date()),
               nonoverlapping_windows=len(disjoint))
    if "official_pct" in common:
        out["distinct_official_values_oos"] = int(panel.loc[dates, "official_pct"].nunique())
    y = forecast["target"].to_numpy()
    base = forecast["baseline"].to_numpy()
    base_stats = metrics(y, base)
    blocks = bootstrap_blocks(dates, horizon)
    base_block_rmse = None if blocks is None else np.sqrt(((base - y) ** 2)[blocks].mean(axis=1))
    for name in ["mean", *names]:
        prediction = forecast[name].to_numpy()
        stats = metrics(y, prediction)
        stats["delta_rmse_pp"] = stats["rmse_pp"] - base_stats["rmse_pp"]
        stats["delta_mae_pp"] = stats["mae_pp"] - base_stats["mae_pp"]
        stats["delta_rmse_95pct_pp"] = None
        if blocks is not None:
            simulated = np.sqrt(((prediction - y) ** 2)[blocks].mean(axis=1)) - base_block_rmse
            stats["delta_rmse_95pct_pp"] = np.quantile(simulated, [0.025, 0.975]).tolist()
        out["models"][name] = stats
    if contrasts is None and "dollar_tips" in names:
        contrasts = DOLLAR_CONTRASTS
    if contrasts:
        # Paired differences use the same observations and the same resampled blocks
        # for each model, including both directions of the nested-model comparison.
        out["contrasts"] = {}
        for key, (augmented, reference) in contrasts.items():
            left = out["models"][augmented]
            right = out["models"][reference]
            pair = {
                "augmented": augmented, "reference": reference,
                "delta_rmse_pp": left["rmse_pp"] - right["rmse_pp"],
                "delta_mae_pp": left["mae_pp"] - right["mae_pp"],
                "delta_ic": None if left["ic"] is None or right["ic"] is None else left["ic"] - right["ic"],
                "delta_rmse_95pct_pp": None, "delta_mae_95pct_pp": None,
            }
            if blocks is not None:
                e1 = (forecast[augmented].to_numpy() - y)[blocks]
                e0 = (forecast[reference].to_numpy() - y)[blocks]
                rmse_change = np.sqrt((e1 ** 2).mean(axis=1)) - np.sqrt((e0 ** 2).mean(axis=1))
                mae_change = (np.abs(e1) - np.abs(e0)).mean(axis=1)
                pair["delta_rmse_95pct_pp"] = np.quantile(rmse_change, [0.025, 0.975]).tolist()
                pair["delta_mae_95pct_pp"] = np.quantile(mae_change, [0.025, 0.975]).tolist()
            out["contrasts"][key] = pair
    return out


def evaluate(market: pd.DataFrame, min_train: int = 60, legacy: pd.Series | None = None) -> dict:
    if "broad_dollar" not in market:
        market = market.assign(broad_dollar=np.nan)
    report = {
        "schema_version": 3, "min_train_months": min_train,
        "return_series": "tradable_gold" if "tradable_gold" in market else "gold",
        "market_start": str(market.index.min().date()), "market_end": str(market.index.max().date()),
        "available_months": {key: int(market[key].count()) for key in (*BASELINE, "tips", "official_pct", "broad_dollar")},
        "horizons": {}, "pairwise": {}, "dollar_tips": {},
        "dollar_tips_features": {name: list(columns) for name, columns in DOLLAR_MODELS.items()},
    }
    report["official_tips_interaction"] = {}
    check_gld = "gld_flow_pct" in market
    if check_gld:
        report["available_months"]["gld_flow_pct"] = int(market["gld_flow_pct"].count())
        report["gld_flow"] = {}
    if legacy is not None:
        extended = linked_dollar(legacy, market["broad_dollar"])
        if market["broad_dollar"].notna().sum() == 0:
            raise ValueError("长样本检验需要现行广义美元指数")
        report["dollar_tips_linked"] = {}
    for horizon in (6, 12):
        key = str(horizon)
        panel = market.join(targets(market, horizon))
        report["horizons"][key] = compare(panel, tuple(MODELS), horizon, min_train)
        interaction_panel = panel.assign(tips_x_official=panel["tips"] * panel["official_pct"])
        report["official_tips_interaction"][key] = compare(
            interaction_panel, tuple(REGIME_MODELS), horizon, min_train, REGIME_CONTRASTS)
        if check_gld:
            report["gld_flow"][key] = compare(panel, tuple(GLD_MODELS), horizon, min_train, GLD_CONTRASTS)
        report["dollar_tips"][key] = compare(panel, tuple(DOLLAR_MODELS), horizon, min_train)
        if legacy is not None:
            long_panel = panel.assign(broad_dollar=extended.reindex(panel.index))
            report["dollar_tips_linked"][key] = compare(long_panel, tuple(DOLLAR_MODELS), horizon, min_train)
        report["pairwise"][key] = {
            candidate: compare(panel, ("baseline", candidate), horizon, min_train)
            for candidate in ("tips", "official")
        }
    return report


def display(value) -> str:
    return "—" if value is None else f"{value:.3f}"


def table(out: dict) -> list[str]:
    if not out["n"]:
        return [f"含已实现收益的共同样本共 {out['eligible_months_with_outcomes']} 个月。"
                "可用于样本外评分的月份为 0，因可用训练数据不足或特征欠缺独立变化。"]
    lines = [
        f"决策日期 {out['start']} 至 {out['end']}，{out['n']} 个月，"
        f"最多可选 {out['nonoverlapping_windows']} 个互不重叠的持有期。", "",
        "| 模型 | 秩相关 IC | RMSE（百分点） | MAE（百分点） | 相对基线 ΔRMSE | 相对基线 ΔMAE | ΔRMSE 95% 区间 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, stats in out["models"].items():
        interval = stats["delta_rmse_95pct_pp"]
        band = "—" if interval is None or key == "baseline" else f"[{display(interval[0])}, {display(interval[1])}]"
        lines.append(f"| {NAMES[key]} | {display(stats['ic'])} | {display(stats['rmse_pp'])} | "
                     f"{display(stats['mae_pp'])} | {display(stats['delta_rmse_pp'])} | "
                     f"{display(stats['delta_mae_pp'])} | {band} |")
    if "distinct_official_values_oos" in out:
        lines += ["", f"样本外期间观察到 {out['distinct_official_values_oos']} 个不同的央行净购金占比。"
                  "同一报告值可用于多个相邻决策月。"]
    if out["nonoverlapping_windows"] < 10:
        lines += ["", "互不重叠的持有区间不足十个，增量效果仍有较大不确定性。"]
    return lines


def paired_table(out: dict, comparisons: dict[str, str]) -> list[str]:
    lines = table(out)
    if not out["n"]:
        return lines
    lines += [
        "", "| 条件增量 | ΔRMSE | ΔRMSE 95% 区间 | ΔMAE | ΔMAE 95% 区间 | ΔIC |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for key, title in comparisons.items():
        pair = out["contrasts"][key]
        intervals = []
        for metric in ("rmse", "mae"):
            bounds = pair[f"delta_{metric}_95pct_pp"]
            intervals.append("—" if bounds is None else f"[{display(bounds[0])}, {display(bounds[1])}]")
        lines.append(f"| {title} | {display(pair['delta_rmse_pp'])} | {intervals[0]} | "
                     f"{display(pair['delta_mae_pp'])} | {intervals[1]} | {display(pair['delta_ic'])} |")
    if next(iter(out["contrasts"].values()))["delta_rmse_95pct_pp"] is None:
        lines += ["", "连续预测月份不足四个完整区块，或中间存在数据缺口，配对区间留空。"]
    return lines


def dollar_table(out: dict) -> list[str]:
    return paired_table(out, {"dollar_given_tips": "已有 TIPS 时再加美元",
                              "tips_given_dollar": "已有美元时再加 TIPS"})


def markdown(report: dict) -> str:
    instrument = ("可交易的 GLD ETF 月末收盘价" if report["return_series"] == "tradable_gold"
                  else "输入文件中的 gold 月度价格代理")
    lines = [
        "# 黄金估值锚的样本外增量检验", "",
        f"月度输入覆盖 {report['market_start']} 至 {report['market_end']}。在每个决策月末观察已发布数据，"
        f"在下一月末建仓，持有 6 或 12 个完整月。持有期价格使用{instrument}。"
        "目标为 (黄金价格终值／初值) ÷ (现金指数终值／初值) − 1，以百分点计。现金指数按上期 13 周期美国国库券"
        "收益率估算累计回报。交易点差与佣金未计入。", "",
        "基线包括用当月已知的费城联储实时 CPI 月版平减的 GC=F 金价相对前 120 个月末的便宜分位，"
        "以及过去 12 个月的 GC=F 涨幅。"
        "候选项使用 10 年 TIPS 实际收益率水平、按发布日期可得的四季央行净购金总量／四季矿产金总量。"
        "本次随项目提供的央行输入逐季保存首发值，数据源及缺期见 [数据说明](datasets/official_gold.md)。", "",
        f"每组使用相同的训练和评估月份。每个预测月重新拟合带截距的线性回归，"
        f"至少需要 {report['min_train_months']} 个月、收益在决策月之前已经到期的训练数据。"
        "秩相关衡量收益排序，RMSE 和 MAE 衡量预测误差，负的 Δ 代表误差下降。", "",
        "95% 区间对同月配对误差进行 1,000 次移动区块重抽样，区块长度等于持有月数。"
        "样本外月份连续且长度达到四个区块时才报告区间。区间跨零时，数据同时容许误差改善和恶化。"
        "本检验衡量未来美元超现金收益的预测增量，黄金公允价和投资仓位需要各自的验证。", "",
    ]
    if "gld_flow" in report:
        lines += ["## GLD 净申赎的增量", "",
                  "以 GLD 季度末流通份额相对上季度末的变化率衡量净申赎。"
                  "份额来自 SEC EDGAR 的 10-Q／10-K 申报记录，取季末起 100 日内最早披露的季度末份额。"
                  "两个季度须连续且均已申报，申报日次日才入模，距最新报告期末超过 183 日则留空。"
                  "该指标覆盖 GLD 单只基金。[SEC 数据说明](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) · "
                  "[逐季首发及原始文件](datasets/gld_shares.csv)", ""]
        for key, out in report["gld_flow"].items():
            lines += [f"### {key} 个月 · GLD 净申赎", "",
                      *paired_table(out, {"gld_given_tips": "已有 TIPS 时再加 GLD 净申赎"}), ""]
    if "official_tips_interaction" in report:
        lines += ["## 央行购金与 TIPS 的交互", "",
                  "比较 TIPS 与央行购金强度的加法模型和相同模型加上两者乘积。"
                  "乘积允许 TIPS 的预测系数随央行购金强度变化。央行首发数据含未披露购金估算。", ""]
        for key, out in report["official_tips_interaction"].items():
            lines += [f"### {key} 个月 · 央行购金与 TIPS 的交互", "", *paired_table(out, {
                "interaction_given_both": "加法模型再加交互项",
                "interaction_model_given_tips": "TIPS 加央行购金与交互项",
            }), ""]
    lines += [
        "## 广义美元与 TIPS 的增量", "",
        "美元特征取美联储名义广义美元指数 DTWEXBGS 的点位，以每个决策月末已经公布的读数为准。"
        "新版于 2019 年 2 月启用，其后公布的 2006 年起回溯序列不计入早期训练。"
        "四组模型均包含相同的估值和价格动量基线。美元和 TIPS 缺测的月份一律从本组训练和评估样本扣除。"
        "每个期限将组合与单项预测在同月配对，直接检验第二个变量带来的误差及排序变化。"
        "[现行指数的发布说明](https://www.federalreserve.gov/econres/notes/feds-notes/revisions-to-the-federal-reserve-dollar-indexes-20190115.html)", "",
    ]
    for key, out in report["dollar_tips"].items():
        lines += [f"### {key} 个月 · 美元与 TIPS 的共同样本", "", *dollar_table(out), ""]
    if "dollar_tips_linked" in report:
        lines += ["## 长样本敏感性检验", "",
                  "2019 年 1 月以前（含当月）使用当时公布的商品贸易广义指数。"
                  "从 2019 年 2 月开始，使用货物与服务贸易指数，在旧指数的刻度上向前续接。"
                  "两者的权重和篮子有所不同。衔接比例来自 2019 年 2 月 5 日同时发布的同日读数，"
                  "等于 126.1640 / 112.1594。六月换基后，先将新指数还原到其最初刻度。"
                  "[美联储桥接日周报](https://www.federalreserve.gov/releases/h10/20190205/) · "
                  "[官方换基说明](https://www.federalreserve.gov/releases/h10/h10_technical_qa.htm)", ""]
        for key, out in report["dollar_tips_linked"].items():
            lines += [f"### {key} 个月 · 旧新广义指数衔接", "", *dollar_table(out), ""]
    for key, out in report["horizons"].items():
        lines += [f"## {key} 个月 · 央行购金与 TIPS 的共同样本", "", *table(out), ""]
    lines += ["## 单项候选的更长历史", "",
              "以下比较各自采用候选项与基线的共同样本。不同表的指标仅适合在各自表内比较。", ""]
    for horizon, pairs in report["pairwise"].items():
        for candidate, out in pairs.items():
            lines += [f"### {horizon} 个月 · {NAMES[candidate]}", "", *table(out), ""]
    if "input_sha256" in report:
        lines += ["## 输入校验", "", "计算 SHA-256 前统一使用 LF 换行。", ""]
        for name, digest in report["input_sha256"].items():
            lines.append(f"- {name} · SHA-256 `{digest}`")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", type=Path, default=ROOT / "datasets" / "market_monthly.csv")
    parser.add_argument("--official", type=Path, default=ROOT / "datasets" / "official_gold.csv")
    parser.add_argument("--dollar", type=Path, help="月末广义美元发布快照，默认与市场文件同目录的 broad_dollar.csv")
    parser.add_argument("--legacy-dollar", type=Path, help="用于长样本敏感性检验的旧版广义美元快照")
    parser.add_argument("--gld-shares", type=Path, help="GLD 季度份额首发记录，默认市场文件同目录的 gld_shares.csv")
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    parser.add_argument("--min-train", type=int, default=60, help="最少已到期训练月数（默认 60）")
    args = parser.parse_args()
    if args.min_train <= len(MODELS["both"]):
        parser.error("训练月数须大于完整模型的特征数")
    dollar = args.dollar
    if dollar is None:
        candidate = args.market.with_name("broad_dollar.csv")
        if candidate.is_file():
            dollar = candidate
    legacy_path = args.legacy_dollar
    if legacy_path is None and dollar is not None:
        candidate = dollar.with_name("broad_dollar_legacy.csv")
        if candidate.is_file():
            legacy_path = candidate
    gld_path = args.gld_shares
    if gld_path is None:
        candidate = args.market.with_name("gld_shares.csv")
        if candidate.is_file():
            gld_path = candidate
    market = load_inputs(args.market, args.official, dollar, gld_path)
    legacy = load_dollar(legacy_path) if legacy_path is not None else None
    report = evaluate(market, args.min_train, legacy=legacy)
    paths = [args.market, args.official]
    if dollar is not None:
        paths.append(dollar)
    if legacy_path is not None:
        paths.append(legacy_path)
    if gld_path is not None:
        paths.append(gld_path)
    report["input_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for path in paths
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "backtest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (args.output_dir / "backtest.md").write_text(markdown(report), encoding="utf-8")
    for key, out in report["horizons"].items():
        print(f"official/TIPS {key}m: {out['status']}, n={out['n']}, {out['start']}..{out['end']}")
    for key, out in report["dollar_tips"].items():
        print(f"dollar/TIPS   {key}m: {out['status']}, n={out['n']}, {out['start']}..{out['end']}")
    for group in ("gld_flow", "official_tips_interaction"):
        for key, out in report.get(group, {}).items():
            print(f"{group} {key}m: {out['status']}, n={out['n']}, {out['start']}..{out['end']}")


if __name__ == "__main__":
    main()
