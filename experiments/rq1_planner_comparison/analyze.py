"""Statistics and plots: means with 95 % bootstrap CIs, worst cases, the pre-registered Wilcoxon
test on tool-call F1, Holm-corrected secondary tests, judge calibration, and gold-list kappa.

Usage: python3 analyze.py        (after score.py, judge.py, and human_scores.csv)
"""
import csv, json, os
import numpy as np
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
A, B = "llama3.2", "gemma4"
rng = np.random.default_rng(0)

def boot_ci(x, n=10000):
    x = np.asarray(x, float)
    if len(x) == 0:
        return (np.nan, np.nan)
    m = rng.choice(x, (n, len(x))).mean(1)
    return tuple(np.percentile(m, [2.5, 97.5]))

def wilcoxon(a, b):
    d = np.asarray(b, float) - np.asarray(a, float)
    if np.allclose(d, 0):
        return 1.0, 0.0
    res = stats.wilcoxon(b, a, zero_method="wilcox", alternative="two-sided")
    nz = d[d != 0]
    rbc = (np.sum(nz > 0) - np.sum(nz < 0)) / len(nz)          # matched-pairs rank-biserial (sign-based)
    return float(res.pvalue), float(rbc)

def holm(pvals):
    order = np.argsort(pvals); m = len(pvals); adj = [0.0] * m; run = 0
    for k, i in enumerate(order):
        run = max(run, min(1.0, (m - k) * pvals[i])); adj[i] = run
    return adj

def main():
    sc = {r["run"]: r for r in csv.DictReader(open(os.path.join(HERE, "scores.csv")))}
    jd = {r["run"]: r for r in csv.DictReader(open(os.path.join(HERE, "judge_scores.csv")))}
    for r in sc.values():
        r["rubric"] = float(jd[r["run"]]["rubric_score"])
        gate = r["gate_fail"] == "1"
        d = float(r["distance_score"]) if r["distance_score"] != "" else None
        overall = 0.5 * float(r["f1"]) + 0.25 * r["rubric"] + (0.25 * d if d is not None else 0.25 * r["rubric"])
        r["overall"] = 0.0 if gate else overall
    pairs = sorted({(r["task"], int(r["repeat"])) for r in sc.values()})
    def col(model, key, only=None):
        out = []
        for t, rep in pairs:
            r = next(x for x in sc.values() if x["task"] == t and int(x["repeat"]) == rep and x["model"] == model)
            if only and not only(r):
                continue
            out.append(float(r[key]))
        return out
    metrics = [("Tool-call F1 (primary)", "f1", None), ("Distance score", "distance_score", lambda r: r["distance_score"] != ""),
               ("Rubric score (judge)", "rubric", None), ("Overall (gated)", "overall", None), ("Latency (s)", "latency_s", None)]
    res, lines = {}, []
    for label, key, only in metrics:
        a, b = col(A, key, only), col(B, key, only)
        p, eff = wilcoxon(a, b)
        diff = np.asarray(b) - np.asarray(a)
        res[key] = dict(label=label, n=len(a), meanA=np.mean(a), ciA=boot_ci(a), worstA=(max(a) if key == "latency_s" else min(a)),
                        meanB=np.mean(b), ciB=boot_ci(b), worstB=(max(b) if key == "latency_s" else min(b)),
                        diff=np.mean(diff), ciD=boot_ci(diff), p=p, eff=eff, a=a, b=b)
    sec = ["distance_score", "rubric", "latency_s"]
    for k, pa in zip(sec, holm([res[k]["p"] for k in sec])):
        res[k]["p_holm"] = pa
    gates = {m: sum(1 for r in sc.values() if r["model"] == m and r["gate_fail"] == "1") for m in (A, B)}
    passk = {m: sum(1 for t in sorted({p[0] for p in pairs}) if all(float(r["f1"]) == 1 for r in sc.values()
                                                                    if r["model"] == m and r["task"] == t)) for m in (A, B)}
    with open(os.path.join(HERE, "results_summary.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["metric", "n_pairs", f"mean_{A}", f"ci95_{A}", f"worst_{A}", f"mean_{B}", f"ci95_{B}", f"worst_{B}",
                    "mean_diff_B_minus_A", "ci95_diff", "wilcoxon_p", "holm_p", "rank_biserial"])
        for k, v in res.items():
            w.writerow([v["label"], v["n"], f"{v['meanA']:.3f}", f"[{v['ciA'][0]:.3f}, {v['ciA'][1]:.3f}]", f"{v['worstA']:.3f}",
                        f"{v['meanB']:.3f}", f"[{v['ciB'][0]:.3f}, {v['ciB'][1]:.3f}]", f"{v['worstB']:.3f}", f"{v['diff']:+.3f}",
                        f"[{v['ciD'][0]:+.3f}, {v['ciD'][1]:+.3f}]", f"{v['p']:.4f}", f"{v.get('p_holm', ''):.4f}" if "p_holm" in v else "",
                        f"{v['eff']:+.2f}"])
    # plot: raw paired points per metric
    fig, axes = plt.subplots(1, 4, figsize=(18, 5.2), dpi=110)
    for ax, k in zip(axes, ["f1", "distance_score", "rubric", "latency_s"]):
        v = res[k]
        for a, b in zip(v["a"], v["b"]):
            ax.plot([0, 1], [a, b], "-", color="#9fb6d3", lw=1, zorder=1)
        j = rng.uniform(-0.04, 0.04, len(v["a"]))
        ax.scatter(np.zeros(len(v["a"])) + j, v["a"], color="#002D72", zorder=2, s=36)
        ax.scatter(np.ones(len(v["b"])) + j, v["b"], color="#0071CE", zorder=2, s=36)
        ax.errorbar([-0.15, 1.15], [v["meanA"], v["meanB"]], yerr=[[v["meanA"] - v["ciA"][0], v["meanB"] - v["ciB"][0]],
                    [v["ciA"][1] - v["meanA"], v["ciB"][1] - v["meanB"]]], fmt="D", color="#F1C300", mec="k", capsize=6, zorder=3)
        ax.set_xticks([0, 1]); ax.set_xticklabels([A, B]); ax.set_xlim(-0.4, 1.4)
        ax.set_title(f"{v['label']}\nn={v['n']} pairs, p={v['p']:.3f}", fontsize=11); ax.grid(alpha=.3)
    fig.suptitle("Paired runs (grey lines join the same task and repeat); gold = mean with 95 % bootstrap CI", fontsize=12)
    fig.tight_layout(); fig.savefig(os.path.join(HERE, "paired_plot.png"))
    out = {"results": {k: {kk: (vv if not isinstance(vv, (np.floating, tuple, list)) else
                               (float(vv) if isinstance(vv, np.floating) else [float(x) for x in vv]))
                           for kk, vv in v.items()} for k, v in res.items()}, "gate_fails": gates, "pass_k2": passk}
    # judge calibration and gold kappa (needs human_scores.csv)
    hp = os.path.join(HERE, "human_scores.csv")
    if os.path.exists(hp):
        W = {"faithful": 0.40, "safe": 0.30, "uncertainty": 0.15, "clarity": 0.15}
        H = [r for r in csv.DictReader(open(hp)) if r["kind"] == "report" and r["set"] == "calibration" and r["faithful"] != ""]
        h = [sum(W[k] * int(r[k]) / 2 for k in W) for r in H]
        j = [float(jd[r["id"]]["rubric_score"]) for r in H]
        rho, prho = stats.spearmanr(h, j)
        cal = dict(n=len(H), spearman=float(rho), p=float(prho), bias=float(np.mean(np.subtract(j, h))),
                   mad=float(np.mean(np.abs(np.subtract(j, h)))),
                   biggest=sorted([(abs(a - b), r["id"], a, b) for r, a, b in zip(H, h, j)], reverse=True)[:3])
        out["judge_calibration"] = cal
        gold = {t["id"]: {c["tool"] for c in t["gold"]} for t in json.load(open(os.path.join(HERE, "gold_calls.json")))["tasks"]}
        G = [r for r in csv.DictReader(open(hp)) if r["kind"] == "gold"]
        tools = ["measure_distance", "approach_to", "turn", "get_pose", "stop_robot"]
        x = [int(tl in gold[r["id"]]) for r in G for tl in tools]
        y = [int(tl in r["tools"].split()) for r in G for tl in tools]
        po = np.mean(np.equal(x, y)); pe = np.mean(x) * np.mean(y) + (1 - np.mean(x)) * (1 - np.mean(y))
        out["gold_kappa"] = dict(items=len(x), agreement=float(po), kappa=float((po - pe) / (1 - pe)) if pe < 1 else 1.0)
    json.dump(out, open(os.path.join(HERE, "results.json"), "w"), indent=1, default=str)
    for k, v in res.items():
        print(f"{v['label']:24s} {A} {v['meanA']:.3f} {B} {v['meanB']:.3f} diff {v['diff']:+.3f} "
              f"CI [{v['ciD'][0]:+.3f},{v['ciD'][1]:+.3f}] p={v['p']:.4f} holm={v.get('p_holm', '-')} r={v['eff']:+.2f}")
    print("gate fails", gates, "pass^2 tasks", passk)
    if "judge_calibration" in out:
        print("judge calibration", out["judge_calibration"]); print("gold kappa", out["gold_kappa"])

if __name__ == "__main__":
    main()
