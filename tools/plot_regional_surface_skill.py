#!/usr/bin/env python3
"""Regional surface CLASS4 skill versus forecast lead time."""
import argparse
import re
from pathlib import Path
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator
import numpy as np
import xarray as xr

ALIASES = {"GLOENS": ("glo4-ens50", "GLOENS"),
           "GLONET": ("glonet", "GLONET"),
           "GLOW": ("glow", "GLOW"), "GLO12": ("GLO12",)}
VARIABLES = {"profile_TS_DB": ("thetao",),
             "DRIFTER_filtr": ("uo", "vo"), "DRIFTER": ("uo", "vo")}
UNITS = {"thetao": "deg C", "so": "PSU", "uo": "m/s", "vo": "m/s"}


def find_file(args, system, variable):
    aliases = ALIASES.get(system.upper(), (system,))
    prefixes = {"auto": ("optim_", ""), "optim": ("optim_",),
                "original": ("",)}[args.source]
    variables = ("tos", "thetao") if args.data == "profile_TS_DB" and system.lower() in ("gloens", "glo4-ens50") else ("thetao", "tos") if args.data == "profile_TS_DB" else (variable,)
    for prefix in prefixes:
        for alias in aliases:
            for file_variable in variables:
                path = args.input_dir / (
                    f"results_regional_scores_class4_{prefix}{args.data}_{alias}_"
                    f"{file_variable}_forecast_{args.date1}_{args.date2}.nc")
                if path.is_file():
                    return path
    return None


def skill(ds, name):
    if "stats_skill" not in ds or "skill_metric_names" not in ds:
        return None
    names = [v.decode() if isinstance(v, bytes) else str(v)
             for v in ds.skill_metric_names.values]
    if name not in names:
        return None
    return ds.stats_skill.isel(skill_metrics=names.index(name))


def line(ax, da, region, label, color, style="-"):
    if da is None:
        return
    a = da.sel(regions=region).transpose("leadtime")
    ax.plot(np.arange(1, a.sizes["leadtime"] + 1), a.values, style, color=color,
            marker="o", markersize=3, label=label)


def plot_region(data, region, variable, args):
    drifter = args.data.startswith("DRIFTER")
    common = drifter and any("current_common_scores" in ds for ds in data.values())
    n = 3 + int(common) + int(drifter and args.acc)
    fig, axes = plt.subplots(n, 1, figsize=(10, 3*n), sharex=True,
                             constrained_layout=True)
    titles = [f"Period RMSD ({UNITS[variable]})",
              f"Mean daily RMSD ({UNITS[variable]})", "Pearson correlation"]
    if common:
        titles.append("Common-sample model / climatology RMSD and Pearson")
        # Separate axes for dimensional RMSD and dimensionless correlation.
        twin = axes[3].twinx()
        twin.set_ylabel("Pearson correlation")
        twin.set_ylim(-1, 1.05)
    if drifter and args.acc:
        titles.append("Anomaly correlation")
    for i, (system, ds) in enumerate(data.items()):
        if region not in ds.regions.values:
            continue
        color = {"GLO12": "tab:orange", "GLOENS": "tab:blue", "GLONET": "tab:green", "GLOW": "tab:red"}.get(system.upper(), f"C{i % 10}")
        sq = next((ds[k] for k in ("cumul_sq_diff", "cumul_squared_diff") if k in ds), None)
        rmsd = np.sqrt(sq / ds.n_obs.where(ds.n_obs > 0)) if sq is not None else ds.rmsd
        daily = ds.rmsd_daily
        if "n_obs_daily" in ds:
            daily = daily.where(ds.n_obs_daily > 0)
        line(axes[0], rmsd, region, system, color)
        line(axes[1], daily.mean("day", skipna=True), region, system, color)
        line(axes[2], skill(ds, "pearson correlation"), region, system, color)
        if common and "current_common_scores" in ds:
            scores = ds.current_common_scores
            for product, style in (("model", "-"), ("climatology", "--")):
                a = scores.sel(current_product=product)
                label = f"{system} {product}"
                line(axes[3], a.sel(current_metric="rmsd"), region, label, color, style)
                line(twin, a.sel(current_metric="pearson"), region, label, color,
                     ":" if product == "model" else "-.")
        if drifter and args.acc:
            line(axes[-1], skill(ds, "anomaly correlation"), region, system, color)
    axes[2].set_ylim(-1, 1.05)
    if drifter and args.acc:
        axes[-1].set_ylim(-1, 1.05)
    for ax, title in zip(axes, titles):
        ax.set_title(title)
        ax.grid(alpha=.25)
        handles, labels = ax.get_legend_handles_labels()
        if handles:
            ax.legend(fontsize=8, ncol=2)
        else:
            ax.text(.5, .5, "Statistic unavailable", transform=ax.transAxes,
                    ha="center", va="center")
    if common:
        axes[3].set_ylabel(f"RMSD ({UNITS[variable]})")
        handles, labels = twin.get_legend_handles_labels()
        if handles:
            twin.legend(handles, labels, fontsize=8, loc="lower right", title="Pearson")
    axes[-1].xaxis.set_major_locator(MultipleLocator(1))
    axes[-1].set_xlim(.5, max(ds.sizes["leadtime"] for ds in data.values()) + .5)
    axes[-1].set_xlabel("Forecast lead time (days)")
    fig.suptitle(f"{args.data} | {variable} | {region} | {args.date1}-{args.date2}")
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(region)).strip("_")
    path = args.output_dir / f"{args.data}_{variable}_{safe}_{args.date1}_{args.date2}_surface_skill.png"
    fig.savefig(path, dpi=args.dpi)
    plt.close(fig)
    print(f"Saved {path}")


def plot_correlation(data, region, variable, args, metric):
    fig, ax = plt.subplots(figsize=(12.5, 8))
    colors = {"GLOENS": "tab:blue", "glo4-ens50": "tab:blue",
              "GLONET": "tab:green", "GLOW": "tab:red", "GLO12": "tab:orange"}
    plotted = False
    for system, ds in data.items():
        if region not in ds.regions.values:
            continue
        a = skill(ds, metric)
        if a is None or not np.isfinite(a.sel(regions=region).values).any():
            warnings.warn(f"{system} {region} {variable}: no finite {metric}")
            continue
        a = a.sel(regions=region).transpose("leadtime")
        x = np.arange(1, a.sizes["leadtime"] + 1)
        ax.plot(x, a.values, color=colors.get(system, colors.get(system.upper())),
                marker="o", linewidth=2, label=system)
        plotted = True
    if plotted:
        ax.set_xlabel("Forecast lead time (days)", fontsize=17)
        ax.set_ylabel(metric.capitalize(), fontsize=17)
        ax.tick_params(axis="both", labelsize=15)
        ax.xaxis.set_major_locator(MultipleLocator(1))
        ax.set_xlim(.5, max(ds.sizes["leadtime"] for ds in data.values()) + .5)
        ax.grid(True, linestyle="--", alpha=.3)
        ax.legend(loc="upper center", bbox_to_anchor=(.5, -.12), ncol=4,
                  fontsize=13, title="Models")
        ax.set_title(f"{args.data} {variable} - {region} - {metric}\n"
                     f"Date: {args.date1}_{args.date2}", fontsize=17)
        safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(region)).strip("_")
        path = args.output_dir / (f"{args.data}_{variable}_{safe}_{args.date1}_"
                                  f"{args.date2}_{metric.replace(' ', '_')}.png")
        fig.savefig(path, dpi=args.dpi, bbox_inches="tight")
        print(f"Saved {path}")
    plt.close(fig)


def plot_combined(data, region, variable, args):
    """RMSD, signed mean bias and ACC on a shared forecast-day axis."""
    from matplotlib.lines import Line2D
    fig, ax = plt.subplots(figsize=(15, 9))
    right = ax.twinx()
    colors = {"GLOENS": "tab:blue", "GLONET": "tab:green",
              "GLOW": "tab:red", "GLO12": "tab:orange"}
    handles = []
    has_acc = False
    maxlead = 0
    for i, (system, ds) in enumerate(data.items()):
        if region not in ds.regions.values:
            continue
        color = colors.get(system.upper(), f"C{i % 10}")
        count = ds.n_obs.sel(regions=region)
        count = count.where(count > 0)
        sq = next((ds[k] for k in ("cumul_sq_diff", "cumul_squared_diff") if k in ds), None)
        rmsd = np.sqrt(sq.sel(regions=region) / count) if sq is not None else ds.rmsd.sel(regions=region)
        bias = ds.cumul_bias.sel(regions=region) / count if "cumul_bias" in ds else ds.bias.sel(regions=region)
        x = np.arange(1, count.sizes["leadtime"] + 1)
        maxlead = max(maxlead, len(x))
        ax.plot(x, rmsd.transpose("leadtime"), "-o", color=color, lw=2, ms=4)
        ax.plot(x, bias.transpose("leadtime"), ":s", color=color, lw=2, ms=4)
        acc = skill(ds, "anomaly correlation")
        if acc is not None:
            acc = acc.sel(regions=region).transpose("leadtime")
            if np.isfinite(acc.values).any():
                right.plot(x, acc.values, "--^", color=color, lw=2, ms=4)
                has_acc = True
        handles.append(Line2D([0], [0], color=color, lw=3,
                              label="GLONET3" if system.upper() == "GLOW" else system))
    if not handles:
        plt.close(fig)
        return
    ax.set_xlabel("Forecast lead time (days)", fontsize=20)
    ax.set_ylabel(UNITS[variable], fontsize=20)
    right.set_ylabel("Anomaly correlation", fontsize=20)
    right.set_ylim(-1, 1)
    ax.set_xlim(.5, maxlead + .5)
    ax.xaxis.set_major_locator(MultipleLocator(1))
    for a in (ax, right):
        a.tick_params(axis="both", labelsize=17)
    ax.grid(True, linestyle="--", alpha=.3)
    ax.axhline(0, color="gray", linestyle="--")
    stats = [Line2D([0], [0], color="black", marker="o", label="RMSD"),
             Line2D([0], [0], color="black", ls=":", marker="s", label="Mean bias"),
             Line2D([0], [0], color="black", ls="--", marker="^", label="ACC")]
    fig.legend(handles=stats, title="Statistics", loc="lower left",
               bbox_to_anchor=(.08, .015), ncol=3, fontsize=13)
    fig.legend(handles=handles, title="Models", loc="lower right",
               bbox_to_anchor=(.94, .015), ncol=len(handles), fontsize=13)
    fig.suptitle(f"{args.data} {variable} - {region} - Forecast scores intercomparison\n"
                 f"Date: {args.date1}_{args.date2}", fontsize=20)
    if not has_acc:
        ax.text(.5, .97, "ACC unavailable: no finite anomaly correlations",
                transform=ax.transAxes, ha="center", va="top", fontsize=13)
        warnings.warn(f"{region} {variable}: no finite ACC; plotting RMSD and bias only")
    fig.subplots_adjust(bottom=.20, top=.88, left=.09, right=.90)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(region)).strip("_")
    path = args.output_dir / (f"{args.data}_{variable}_{safe}_{args.date1}_"
                              f"{args.date2}_rmsd_bias_acc.png")
    fig.savefig(path, dpi=args.dpi, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {path}")


def plot_climatology_skill(data, region, variable, args):
    """MSE skill relative to climatology on each model's common sample."""
    fig, ax = plt.subplots(figsize=(12.5, 8))
    colors = {"GLOENS": "tab:blue", "GLONET": "tab:green",
              "GLOW": "tab:red", "GLO12": "tab:orange"}
    plotted = False
    for system, ds in data.items():
        if region not in ds.regions.values or "current_common_scores" not in ds:
            continue
        scores = ds.current_common_scores.sel(regions=region, current_metric="rmsd", drop=True)
        m = scores.sel(current_product="model", drop=True)
        c = scores.sel(current_product="climatology", drop=True)
        ss = (1 - (m / c.where(c > 0))**2).where(np.isfinite(m) & np.isfinite(c))
        if "current_common_count" in ds:
            ss = ss.where(ds.current_common_count.sel(regions=region) > 0)
        ss = ss.transpose("leadtime")
        if not np.isfinite(ss.values).any():
            continue
        ax.plot(np.arange(1, ss.sizes["leadtime"] + 1), ss.values, "-o", lw=2,
                color=colors.get(system.upper()),
                label="GLONET3" if system.upper() == "GLOW" else system)
        plotted = True
    if plotted:
        ax.axhline(0, color="black", ls="--", label="Climatology reference")
        ax.set_xlabel("Forecast lead time (days)", fontsize=17)
        ax.set_ylabel("MSE skill score relative to climatology", fontsize=17)
        ax.tick_params(axis="both", labelsize=15)
        ax.xaxis.set_major_locator(MultipleLocator(1))
        ax.set_xlim(.5, max(ds.sizes["leadtime"] for ds in data.values()) + .5)
        ax.grid(True, linestyle="--", alpha=.3)
        ax.legend(fontsize=13)
        ax.set_title(f"{args.data} {variable} - {region}\\n{args.date1}_{args.date2}", fontsize=17)
        safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(region)).strip("_")
        path = args.output_dir / (f"{args.data}_{variable}_{safe}_{args.date1}_"
                                  f"{args.date2}_climatology_skill.png")
        fig.savefig(path, dpi=args.dpi, bbox_inches="tight")
        print(f"Saved {path}")
    plt.close(fig)


def plot_combined_climatology(data, region, variable, args):
    """Common-sample RMSD, mean bias and MSE skill on one figure."""
    from matplotlib.lines import Line2D
    fig, (ax, right, bias_ax) = plt.subplots(3, 1, figsize=(15, 12), sharex=True)
    colors = {"GLOENS": "tab:blue", "GLO12": "tab:orange",
              "GLONET": "tab:green", "GLOW": "tab:red"}
    handles = []
    maxlead = 0
    for i, (system, ds) in enumerate(data.items()):
        prefix = "surface" if args.data == "profile_TS_DB" else "current"
        if region not in ds.regions.values or f"{prefix}_common_scores" not in ds:
            continue
        scores = ds[f"{prefix}_common_scores"].sel(regions=region, drop=True)
        if prefix == "surface":
            scores = scores.rename(surface_product="current_product", surface_metric="current_metric")
        model = scores.sel(current_product="model", drop=True)
        rmsd = model.sel(current_metric="rmsd", drop=True)
        bias = model.sel(current_metric="bias", drop=True)
        clim = scores.sel(current_product="climatology", current_metric="rmsd", drop=True)
        ss = (1 - (rmsd / clim.where(clim > 0))**2).where(
            np.isfinite(rmsd) & np.isfinite(clim))
        if f"{prefix}_common_count" in ds:
            valid = ds[f"{prefix}_common_count"].sel(regions=region) > 0
            rmsd, bias, clim, ss = (a.where(valid) for a in (rmsd, bias, clim, ss))
        if not np.isfinite(ss.values).any():
            continue
        x = np.arange(1, rmsd.sizes["leadtime"] + 1)
        maxlead = max(maxlead, int(np.max(x)))
        color = colors.get(system.upper(), f"C{i % 10}")
        ax.plot(x, rmsd.transpose("leadtime"), "-o", color=color, lw=2, ms=4)
        ax.plot(x, clim.transpose("leadtime"), "--", color=color, lw=2, alpha=.85)
        bias_ax.plot(x, bias.transpose("leadtime"), ":s", color=color, lw=2, ms=4)
        right.plot(x, ss.transpose("leadtime"), "--^", color=color, lw=2, ms=4)
        # Mark the first observed non-positive skill, interpolating only adjacent valid days.
        values = ss.transpose("leadtime").values
        hits = np.flatnonzero(np.isfinite(values) & (values <= 0))
        if hits.size:
            k = hits[0]
            horizon = float(x[k])
            if k > 0 and np.isfinite(values[k-1]) and values[k-1] > 0:
                horizon = x[k-1] + values[k-1] / (values[k-1] - values[k])
            for panel in (ax, right, bias_ax):
                panel.axvline(horizon, color=color, ls=":", lw=1.5, alpha=.7)
        handles.append(Line2D([0], [0], color=color, lw=3,
                              label="GLONET3" if system.upper() == "GLOW" else system))
    if not handles:
        plt.close(fig)
        return
    bias_ax.set_xlabel("Forecast lead time (days)", fontsize=20)
    ax.set_ylabel(f"RMSD ({UNITS[variable]})", fontsize=18)
    bias_ax.set_ylabel(f"Mean bias ({UNITS[variable]})", fontsize=18)
    right.set_ylabel("Climatology skill score", fontsize=18)
    right.set_xlim(.5, maxlead + .5)
    right.xaxis.set_major_locator(MultipleLocator(1))
    for panel, title in zip((ax, right, bias_ax), ("(a) Forecast and climatology RMSD", "(b) MSE skill against climatology", "(c) Mean bias")):
        panel.set_title(title, loc="left", fontsize=17)
        panel.tick_params(axis="both", labelsize=15)
        panel.grid(True, linestyle="--", alpha=.3)
    bias_ax.axhline(0, color="gray", ls="--", lw=1)
    right.axhline(0, color="gray", ls="--", lw=1)
    ax.legend(handles=[Line2D([0], [0], color="black", marker="o", label="Forecast RMSD"),
                       Line2D([0], [0], color="black", ls="--", label="Climatology RMSD")],
              loc="best", fontsize=13, ncol=2)
    fig.legend(handles=handles, loc="lower center",
               bbox_to_anchor=(.5, .015), ncol=len(handles), fontsize=16)
    fig.suptitle(f"{args.data} {variable} - {region} - Common-sample forecast scores\n"
                 f"Date: {args.date1}_{args.date2}", fontsize=20)
    fig.subplots_adjust(bottom=.11, top=.90, left=.12, right=.97, hspace=.30)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(region)).strip("_")
    path = args.output_dir / (f"{args.data}_{variable}_{safe}_{args.date1}_"
                              f"{args.date2}_rmsd_bias_climatology_skill.png")
    fig.savefig(path, dpi=args.dpi, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {path}")


def plot_persistence_comparison(data, region, variable, args):
    """Two plots and RMSD reductions relative to GLO12 and reference fields."""
    from matplotlib.lines import Line2D
    colors = {"GLOENS": "tab:blue", "GLO12": "tab:orange",
              "GLONET": "tab:green", "GLOW": "tab:red"}
    if not any(system.upper() == "GLO12" and "persistence_common_scores" in ds
               for system, ds in data.items()):
        return
    fig = plt.figure(figsize=(18, 13))
    gs = fig.add_gridspec(3, 1, height_ratios=[1, 1, .80])
    ax = fig.add_subplot(gs[0])
    bias_ax = fig.add_subplot(gs[1], sharex=ax)
    table_ax = fig.add_subplot(gs[2])
    table_ax.axis("off")
    prefix = "surface" if args.data == "profile_TS_DB" else "current"
    maxlead = 0
    handles = []
    summary = {}
    persistence = np.array([])
    persistence_model = np.array([])
    for i, (system, ds) in enumerate(data.items()):
        if region not in ds.regions.values:
            continue
        color = colors.get(system.upper(), f"C{i % 10}")
        label = "GLONET3" if system.upper() == "GLOW" else system
        for key, reference in ((prefix, "climatology"), ("persistence", "persistence")):
            if key == "persistence" and system.upper() != "GLO12":
                continue
            if f"{key}_common_scores" not in ds:
                continue
            scores = ds[f"{key}_common_scores"].sel(regions=region, drop=True)
            model = scores.sel({f"{key}_product": "model"}, drop=True)
            rmsd = model.sel({f"{key}_metric": "rmsd"}, drop=True)
            bias = model.sel({f"{key}_metric": "bias"}, drop=True)
            ref = scores.sel({f"{key}_product": reference, f"{key}_metric": "rmsd"}, drop=True)
            valid = np.isfinite(rmsd) & np.isfinite(ref)
            if f"{key}_common_count" in ds:
                valid = valid & (ds[f"{key}_common_count"].sel(regions=region, drop=True) > 0)
            rmsd, ref, bias = rmsd.where(valid), ref.where(valid), bias.where(valid)
            if not np.isfinite(rmsd.values).any():
                continue
            x = np.arange(1, rmsd.sizes["leadtime"] + 1)
            maxlead = max(maxlead, len(x))
            if key == prefix:
                summary[label] = {"color": color, "rmsd": rmsd.transpose("leadtime").values,
                                  "climatology": ref.transpose("leadtime").values}
                ax.plot(x, rmsd.transpose("leadtime"), "-o", color=color, lw=2, ms=4)
                ax.plot(x, ref.transpose("leadtime"), ":", color=color, lw=2)
                bias_ax.plot(x, bias.transpose("leadtime"), "-o", color=color, lw=2, ms=4)
                handles.append(Line2D([0], [0], color=color, lw=3, label=label))
            else:
                persistence = ref.transpose("leadtime").values
                persistence_model = rmsd.transpose("leadtime").values
                ax.plot(x, persistence, "--", color=color, lw=2)
    if not handles:
        plt.close(fig)
        return
    ax.set_ylabel(f"RMSD ({UNITS[variable]})", fontsize=18)
    bias_ax.set_ylabel(f"Mean difference ({UNITS[variable]})", fontsize=18)
    bias_ax.set_xlabel("Forecast lead time (days)", fontsize=18)
    for panel, title in zip((ax, bias_ax),
                            ("(a) Forecast, climatology and GLO12 persistence RMSD",
                             "(b) Mean difference (forecast minus observation)")):
        panel.set_title(title, loc="left", fontsize=17)
        panel.set_xlim(.5, maxlead + .5)
        panel.xaxis.set_major_locator(MultipleLocator(1))
        panel.tick_params(labelsize=14)
        panel.grid(True, ls="--", alpha=.3)
    ax.tick_params(labelbottom=False)
    bias_ax.axhline(0, color="gray", ls="--", lw=1)
    ax.legend(handles=[
        Line2D([0], [0], color="black", marker="o", label="Forecast"),
        Line2D([0], [0], color="black", ls=":", label="Climatology"),
        Line2D([0], [0], color=colors["GLO12"], ls="--", label="GLO12 persistence")],
        loc="best", fontsize=12)
    days = (1, 3, 9)
    baseline = summary.get("GLO12", {}).get("rmsd", [])
    def at(values, day):
        return float(values[day-1]) if len(values) >= day else np.nan
    def reduction(model, ref, day):
        m, r = at(model, day), at(ref, day)
        return 100*(1-m/r) if np.isfinite(m) and np.isfinite(r) and r > 0 else np.nan
    rows, values = [], []
    for label, row in summary.items():
        m = row["rmsd"]
        v = [reduction(m, baseline, d) if label != "GLO12" else np.nan for d in days]
        v += [reduction(m, row["climatology"], d) for d in days]
        v += [reduction(persistence_model if label == "GLO12" else m, persistence, d)
              if label.upper() in ("GLO12", "GLONET", "GLONET3") else np.nan for d in days]
        values.append(v)
        rows.append([label] + [f"{x:+.1f}" if np.isfinite(x) else "—" for x in v])
    table_ax.set_title("(c) RMSD reduction (%)", loc="left", fontsize=22, pad=8)
    widths = [.15] + [.85/9]*9
    tab = table_ax.table(cellText=rows, colLabels=["System"] + [f"D{d}" for d in days]*3,
                         colWidths=widths, cellLoc="center", bbox=[0, .14, 1, .69])
    tab.auto_set_font_size(False)
    tab.set_fontsize(19)
    for k, (label, row) in enumerate(summary.items(), 1):
        tab[k, 0].get_text().set_color(row["color"])
        tab[k, 0].get_text().set_weight("bold")
        for col, value in enumerate(values[k-1], 1):
            if np.isfinite(value):
                tab[k, col].get_text().set_color("darkgreen" if value > 0 else "firebrick" if value < 0 else "black")
    for k in range(10):
        tab[0, k].get_text().set_weight("bold")
    for g, label in enumerate(("vs GLO12", "vs climatology", "vs GLO12 persistence")):
        table_ax.text(.15 + (g+.5)*.85/3, .90, label, ha="center", va="center",
                      fontsize=19, fontweight="bold", transform=table_ax.transAxes)
    table_ax.text(0, .04, r"$\bf{Positive\ =\ improvement}$; — = reference or unavailable",
                  fontsize=16, transform=table_ax.transAxes)
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(.5, .015),
               ncol=len(handles), fontsize=22)
    variable_title = {"uo": "Zonal current", "vo": "Meridional current"}.get(variable, variable)
    fig.suptitle(f"{args.data} {variable_title} - {region} - {args.date1}_{args.date2}", fontsize=18)
    fig.subplots_adjust(bottom=.08, top=.93, left=.10, right=.97, hspace=.40)
    safe = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(region)).strip("_")
    path = args.output_dir / (f"{args.data}_{variable}_{safe}_{args.date1}_"
                              f"{args.date2}_rmsd_climatology_persistence_skill.png")
    fig.savefig(path, dpi=args.dpi, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {path}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-dir", type=Path, default=Path("/sortref/calval/CLASS4_scores"))
    p.add_argument("--output-dir", type=Path, default=Path("imgs/regional_surface_skill"))
    p.add_argument("--data", choices=VARIABLES, required=True)
    p.add_argument("--date1", required=True)
    p.add_argument("--date2", required=True)
    p.add_argument("--systems", nargs="+", default=list(ALIASES))
    p.add_argument("--variables", nargs="+")
    p.add_argument("--regions", nargs="+")
    p.add_argument("--source", choices=["auto", "optim", "original"], default="auto")
    p.add_argument("--acc", action="store_true")
    p.add_argument("--dpi", type=int, default=200)
    args = p.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for variable in args.variables or VARIABLES[args.data]:
        if variable not in VARIABLES[args.data]:
            p.error(f"Unsupported variable {variable} for {args.data}")
        data = {}
        for system in args.systems:
            path = find_file(args, system, variable)
            if path is None:
                warnings.warn(f"No input for {system} {variable}")
                continue
            print(f"Reading {path}")
            with xr.open_dataset(path) as ds:
                data[system] = ds.load()
        if not data:
            p.error(f"No input files for {variable}")
        regions = list(dict.fromkeys(r for ds in data.values() for r in ds.regions.values))
        for region in args.regions or regions:
            if region not in regions:
                warnings.warn(f"Unknown region {region}")
                continue
            plot_region(data, region, variable, args)
            plot_combined(data, region, variable, args)
            if args.data.startswith("DRIFTER"):
                plot_climatology_skill(data, region, variable, args)
            plot_combined_climatology(data, region, variable, args)
            plot_persistence_comparison(data, region, variable, args)
            plot_correlation(data, region, variable, args, "pearson correlation")
            if args.acc:
                plot_correlation(data, region, variable, args, "anomaly correlation")


if __name__ == "__main__":
    main()
