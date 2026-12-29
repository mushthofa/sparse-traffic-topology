"""Publication-quality plotting helpers."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path as DrawPath

MEASURED, EXCLUDED, IMPUTED, CONTEXT, INK = "#257de0", "#f47230", "#a8a8a8", "#dcdcdc", "#191919"


def _compound(lines: Sequence[np.ndarray], **style: object) -> PathPatch:
    """Draw many polylines as one SVG element."""
    vertices = np.concatenate(lines)
    codes = np.full(len(vertices), DrawPath.LINETO)
    codes[np.cumsum([0, *[len(x) for x in lines[:-1]]])] = DrawPath.MOVETO
    return PathPatch(DrawPath(vertices, codes), fill=False, **style)


def save_support_map(
    path: str | Path,
    *,
    context: Sequence[np.ndarray],
    city_midpoints: dict[str, np.ndarray],
    corridor: dict[str, list[np.ndarray]],
    boundary: tuple[float, float, float, float],
    state: str,
    counts: dict[str, int],
) -> None:
    """Map citywide sampled support and corridor provenance in WGS84 degrees."""
    plt.rcParams["svg.hashsalt"] = "traffic-thi-e06-support"
    fig, (city, local) = plt.subplots(1, 2, figsize=(12.4, 6.6), width_ratios=[1.32, 1])
    west, south, east, north = boundary
    aspect = 1 / np.cos(np.radians((south + north) / 2))

    city.add_patch(_compound(context, edgecolor=CONTEXT, linewidth=0.6))
    marks = {"accepted": (MEASURED, "o", 26), "excluded": (EXCLUDED, "X", 34)}
    for status, (color, marker, size) in marks.items():
        xy = city_midpoints[status]
        city.scatter(xy[:, 0], xy[:, 1], s=size, c=color, marker=marker, edgecolors="white",
                     linewidths=0.7, zorder=3)
    city.add_patch(Rectangle((west, south), east - west, north - south, fill=False,
                             edgecolor=INK, linewidth=1.4, zorder=4))
    city.annotate("Corridor", (west, north), xytext=(0, 4), textcoords="offset points",
                  fontsize=9, color=INK)
    city.autoscale_view()
    city.set_title(f"Study area: {counts['accepted']} accepted, {counts['excluded']} excluded "
                   "sampled roads", fontsize=10, loc="left")

    styles = {
        "imputed": {"edgecolor": IMPUTED, "linewidth": 0.8},
        "excluded": {"edgecolor": EXCLUDED, "linewidth": 3.2, "linestyle": (0, (2, 1))},
        "measured": {"edgecolor": MEASURED, "linewidth": 3.6},
    }
    for order, (source, style) in enumerate(styles.items()):
        if corridor[source]:
            local.add_patch(_compound(corridor[source], zorder=2 + order, **style))
    local.add_patch(Rectangle((west, south), east - west, north - south, fill=False,
                              edgecolor=INK, linewidth=1.4, zorder=6))
    pad = 0.03 * (east - west)
    local.set(xlim=(west - pad, east + pad), ylim=(south - pad, north + pad))
    local.set_title(f"Corridor: {len(corridor['measured'])} measured, "
                    f"{len(corridor['imputed'])} imputed, {len(corridor['excluded'])} excluded",
                    fontsize=10, loc="left")
    km = 0.5 / (111.195 * np.cos(np.radians(south)))
    local.plot([west + pad, west + pad + km], [south + pad] * 2, color=INK, linewidth=2.5, zorder=7)
    local.annotate("500 m", (west + pad, south + pad), xytext=(0, 4), textcoords="offset points",
                   fontsize=8, color=INK, zorder=7,
                   bbox={"facecolor": "white", "edgecolor": "none", "pad": 1, "alpha": 0.8})
    for ax in (city, local):
        ax.set_aspect(aspect)
        ax.set(xlabel="Longitude (°E, WGS84)", ylabel="Latitude (°, WGS84)")
        ax.ticklabel_format(useOffset=False)
        ax.locator_params(nbins=5)
        ax.tick_params(labelsize=8, colors="#666666")
        ax.spines[["top", "right"]].set_visible(False)
    handles = [
        Line2D([], [], color=MEASURED, marker="o", linewidth=3, label="Accepted measurement"),
        Line2D([], [], color=EXCLUDED, marker="X", linewidth=3, linestyle=(0, (2, 1)),
               label="Sampled, excluded by QC (no usable value)"),
        Line2D([], [], color=IMPUTED, linewidth=1.5, label="Unsampled, imputed value (right)"),
        Line2D([], [], color=CONTEXT, linewidth=1.5,
               label="Tertiary and larger roads, context only (left)"),
    ]
    fig.suptitle(f"E06 pilot: observation support in Bandung, state {state}", x=0.02, ha="left",
                 fontsize=12)
    fig.legend(handles=handles, loc="lower center", ncols=4, frameon=False, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.05, 1, 0.98))
    fig.savefig(path, metadata={"Date": None})
    plt.close(fig)
    target = Path(path)
    if target.suffix == ".svg":
        lines = target.read_text(encoding="utf-8").splitlines()
        target.write_text("\n".join(x.rstrip() for x in lines) + "\n", encoding="utf-8")
