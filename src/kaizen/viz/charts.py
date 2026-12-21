"""Plotly charts for the analytics report and the app. Each returns a ``plotly`` Figure.

Design rules (validated palette, see the dataviz guidance):
- Category colors are fixed per category (color follows the entity, never its rank).
- Scatter-like charts never put 4 category colors on one plot: they use small multiples
  with one hue, and the facet title carries identity.
- Status colors are reserved for states (flagged) and always come with a marker + label.
- Thin marks, recessive gridlines, one axis per chart, hover on every mark.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

INK, INK_2, GRID, SURFACE = "#191919", "#666666", "#e7e7e7", "#ffffff"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]          # validated slots 1-4 (adjacent forms)
ONE_HUE = SERIES[0]
CRITICAL = "#dc3c3d"                                            # status: flagged
CATEGORY_ORDER = ["Headphones & Audio", "Laptops & Accessories", "Smart Home & Wearables", "Tablets & E-readers"]
CATEGORY_COLOR = dict(zip(CATEGORY_ORDER, SERIES))


# Big enough to read details, bounded so nothing overflows its pane: a fixed height per chart
# type, width follows the container (report page now, Streamlit column later).
HEIGHT = {"single": 560, "panels": 760, "3d": 680}


def _style(fig: go.Figure, title: str, subtitle: str = "", size: str = "single") -> go.Figure:
    text = f"{title}<br><sup style='color:{INK_2}'>{subtitle}</sup>" if subtitle else title
    fig.update_layout(
        height=HEIGHT[size], autosize=True,
        title={"text": text, "x": 0, "xanchor": "left", "font": {"color": INK, "size": 18}},
        paper_bgcolor=SURFACE, plot_bgcolor=SURFACE, font={"color": INK_2, "size": 12},
        margin={"l": 60, "r": 30, "t": 80, "b": 50}, hoverlabel={"bgcolor": SURFACE, "font_color": INK},
        legend={"orientation": "h", "y": -0.15, "x": 0},
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    return fig


def _categories(df: pd.DataFrame) -> list[str]:
    present = list(dict.fromkeys(df["category"]))
    return [c for c in CATEGORY_ORDER if c in present] + [c for c in present if c not in CATEGORY_ORDER]


def category_mix_area(mix: pd.DataFrame) -> go.Figure:
    """100% stacked area: each category's share of monthly reviews (adjacent form, 4 slots)."""
    fig = px.area(mix, x="month", y="reviews", color="category", groupnorm="percent",
                  category_orders={"category": _categories(mix)}, color_discrete_map=CATEGORY_COLOR)
    for trace in fig.data:                              # fill keeps the category color; a thin
        color = CATEGORY_COLOR.get(trace.name, ONE_HUE)  # surface-colored line separates the bands
        trace.update(fillcolor=color, line={"width": 2, "color": SURFACE},
                     hovertemplate=f"{trace.name}<br>%{{x|%b %Y}}: %{{y:.1f}}% of reviews<extra></extra>")
    last = mix[mix["month"] == mix["month"].max()].set_index("category")["reviews"]
    share, top = last / last.sum() * 100, 0.0
    for cat in _categories(mix):                       # direct labels at the right edge (4 series)
        if cat in share:
            fig.add_annotation(x=mix["month"].max(), y=top + share[cat] / 2, text=cat, xanchor="left",
                               showarrow=False, font={"color": INK, "size": 11})
            top += share[cat]
    fig.update_yaxes(title="Share of reviews (%)", range=[0, 100], ticksuffix="%")
    fig.update_xaxes(title=None)
    fig = _style(fig, "Category mix of reviews over time", "Each month sums to 100%")
    fig.update_layout(margin={"r": 170}, legend_title_text="")
    return fig


def price_ridgeline(snapshot: pd.DataFrame) -> go.Figure:
    """Ridgeline of log-price distributions, one row per category (position carries identity)."""
    fig = go.Figure()
    for cat in _categories(snapshot):
        prices = snapshot.loc[(snapshot["category"] == cat) & (snapshot["price"] > 0), "price"]
        fig.add_trace(go.Violin(x=prices, name=cat, side="positive", orientation="h", width=1.8,
                                line={"color": CATEGORY_COLOR.get(cat, ONE_HUE), "width": 1.5},
                                fillcolor=CATEGORY_COLOR.get(cat, ONE_HUE), opacity=0.55, points=False,
                                meanline_visible=True, hoverinfo="x+name"))
    fig.update_xaxes(type="log", title="Price (USD, log scale)", tickprefix="$", dtick=1, tickformat=",")
    fig.update_layout(showlegend=False, violingap=0, violinmode="overlay")
    return _style(fig, "Price distribution by category", "Ridgeline; line = mean; log scale so $20 and $2,000 both fit")


def loglog_price_demand(snapshot: pd.DataFrame) -> go.Figure:
    """Log-log price vs demand per category (small multiples, one hue) with the OLS slope."""
    df = snapshot[(snapshot["price"] > 0) & (snapshot["reviews_365"] > 0)].copy()
    cats = _categories(df)
    fig = px.scatter(df, x="price", y="reviews_365", facet_col="category", facet_col_wrap=2,
                     category_orders={"category": cats}, log_x=True, log_y=True, hover_name="product_name",
                     color_discrete_sequence=[ONE_HUE], opacity=0.55)
    fig.update_traces(marker={"size": 8, "line": {"width": 1, "color": SURFACE}},
                      hovertemplate="%{hovertext}<br>$%{x:,.0f} · %{y} reviews in last year")
    for i, cat in enumerate(cats):
        sub = df[df["category"] == cat]
        if len(sub) < 3:
            continue
        b, a = np.polyfit(np.log(sub["price"]), np.log(sub["reviews_365"]), 1)
        xs = np.exp(np.linspace(np.log(sub["price"].min()), np.log(sub["price"].max()), 20))
        row, col = 2 - i // 2, i % 2 + 1
        fig.add_trace(go.Scatter(x=xs, y=np.exp(a + b * np.log(xs)), mode="lines", showlegend=False,
                                 line={"color": INK, "width": 2}, hoverinfo="skip"), row=row, col=col)
        fig.add_annotation(text=f"slope {b:+.2f}", xref="x domain", yref="y domain", x=0.98, y=0.95,
                           showarrow=False, font={"color": INK}, row=row, col=col)
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]) if "=" in a.text else None)
    fig.update_xaxes(title=None, tickprefix="$", dtick=1, tickformat=",")
    fig.update_yaxes(title=None, dtick=1, tickformat=",")
    return _style(fig, "Price vs demand (log-log)",
                  "x = price · y = reviews in the last year · slope = naive elasticity, confounded by quality (INV-14)",
                  size="panels")


def opportunity_quadrants(snapshot: pd.DataFrame, min_reviews: int = 20) -> go.Figure:
    """Quadrant bubble: rating (x) vs demand trend (y), bubble = last-year volume; per category."""
    df = snapshot[snapshot["reviews_365"] >= min_reviews].copy()
    cats = _categories(df)
    fig = px.scatter(df, x="avg_rating", y="trend", size="reviews_365", size_max=26, facet_col="category",
                     facet_col_wrap=2, category_orders={"category": cats}, hover_name="product_name",
                     color_discrete_sequence=[ONE_HUE], opacity=0.5)
    fig.update_traces(marker={"line": {"width": 1, "color": SURFACE}},
                      hovertemplate="%{hovertext}<br>rating %{x:.2f} · trend %{y:+.2f} · %{marker.size} reviews/yr")
    x_mid, y_mid = df["avg_rating"].median(), 0.0
    fig.add_vline(x=x_mid, line={"color": INK_2, "width": 1, "dash": "dot"})
    fig.add_hline(y=y_mid, line={"color": INK_2, "width": 1, "dash": "dot"})
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]) if "=" in a.text else None)
    for i in range(len(cats)):                          # the four quadrant names in every panel
        row, col = 2 - i // 2 if len(cats) > 2 else 1, i % 2 + 1
        for text, x, y in (("Rising stars", 0.98, 0.97), ("Fading favourites", 0.98, 0.03),
                           ("Hidden momentum", 0.02, 0.97), ("Laggards", 0.02, 0.03)):
            fig.add_annotation(text=text, xref="x domain", yref="y domain", x=x, y=y, showarrow=False,
                               xanchor="right" if x > 0.5 else "left", font={"color": INK_2, "size": 10},
                               row=row, col=col)
    fig.update_xaxes(title=None)
    fig.update_yaxes(title=None)
    return _style(fig, "Opportunity map: quality vs momentum",
                  "x = average rating · y = last 90 days vs the 90 before (log) · bubble = reviews in last year",
                  size="panels")


def anomaly_beeswarm(scores: pd.DataFrame) -> go.Figure:
    """Beeswarm of Isolation Forest scores per category; flagged products marked (status color + x)."""
    df = scores.copy()
    df["status"] = np.where(df["is_flagged"], "Flagged", "Passed")
    fig = px.strip(df, x="anomaly_score", y="category", color="status", hover_name="product_name",
                   category_orders={"category": _categories(df), "status": ["Passed", "Flagged"]},
                   color_discrete_map={"Passed": ONE_HUE, "Flagged": CRITICAL}, stripmode="overlay")
    fig.update_traces(jitter=0.9, marker={"size": 8, "opacity": 0.6, "line": {"width": 1, "color": SURFACE}},
                      hovertemplate="%{hovertext}<br>score %{x:.3f}")
    fig.update_traces(selector={"name": "Flagged"}, marker={"symbol": "x", "opacity": 0.95})
    fig.update_xaxes(title="Isolation Forest anomaly score (higher = more unusual)")
    fig.update_yaxes(title=None)
    fig = _style(fig, "Anomaly scores by category", "Each dot is a product; red x = flagged by the gate (rules or forest)")
    fig.update_layout(legend_title_text="")
    return fig


def category_radar(profile: pd.DataFrame) -> go.Figure:
    """Radar of category 'shapes' on 0-1 scaled metrics (lines: adjacent form, 4 slots, legend)."""
    labels = {"avg_rating": "Avg rating", "verified_share": "Verified share", "median_price": "Median price",
              "reviews_per_product": "Reviews / product", "five_star_share": "5-star share"}
    fig = go.Figure()
    for cat in _categories(profile):
        sub = profile[profile["category"] == cat]
        theta = [labels.get(m, m) for m in sub["metric"]]
        fig.add_trace(go.Scatterpolar(r=list(sub["scaled"]) + [sub["scaled"].iloc[0]], theta=theta + [theta[0]],
                                      name=cat, line={"color": CATEGORY_COLOR.get(cat, ONE_HUE), "width": 2},
                                      customdata=list(sub["value"]) + [sub["value"].iloc[0]],
                                      hovertemplate=f"{cat}<br>%{{theta}}: %{{customdata:.3g}}<extra></extra>"))
    fig.update_layout(polar={"radialaxis": {"range": [0, 1], "showticklabels": False, "gridcolor": GRID},
                             "angularaxis": {"gridcolor": GRID}, "bgcolor": SURFACE})
    return _style(fig, "Category profiles", "Each metric scaled 0-1 across the four categories; hover for raw values")


def ablation_circular(drops: pd.DataFrame) -> go.Figure:
    """Circular bars: NDCG lost when each feature group is removed (one series, one hue)."""
    df = drops.sort_values("drop_pct", ascending=False)
    n = len(df)
    fig = go.Figure(go.Barpolar(r=df["drop_pct"].clip(lower=0), theta=df["group"].str.replace("_", " "),
                                width=[0.55] * n,          # categorical theta: width is in category slots
                                marker={"color": ONE_HUE, "line": {"color": SURFACE, "width": 2}},
                                customdata=df[["ndcg_without", "drop_pct"]],
                                hovertemplate="%{theta}<br>NDCG without it %{customdata[0]:.4f}<br>"
                                              "drop %{customdata[1]:.1f}%<extra></extra>"))
    gap = 90 - 180 / max(n, 1)                         # radial labels sit between the first two bars
    fig.update_layout(polar={"radialaxis": {"ticksuffix": "%", "gridcolor": GRID, "angle": gap, "tickangle": gap,
                                            "tickfont": {"size": 10}},
                             "angularaxis": {"gridcolor": GRID, "direction": "clockwise", "rotation": 90},
                             "bgcolor": SURFACE},
                      showlegend=False)
    return _style(fig, "What drives the re-ranker (ablation)", "NDCG@5 lost when a feature group is removed")


def product_space_3d(snapshot: pd.DataFrame) -> go.Figure:
    """3D product space (log price, rating, log demand); one category at a time via a dropdown."""
    df = snapshot[(snapshot["price"] > 0) & (snapshot["reviews_365"] > 0)]
    cats = _categories(df)
    fig = go.Figure()
    for i, cat in enumerate(cats):
        sub = df[df["category"] == cat]
        fig.add_trace(go.Scatter3d(
            x=np.log10(sub["price"]), y=sub["avg_rating"], z=np.log10(sub["reviews_365"]), mode="markers",
            name=cat, visible=i == 0, text=sub["product_name"],
            marker={"size": 4, "color": CATEGORY_COLOR.get(cat, ONE_HUE), "opacity": 0.7},
            hovertemplate="%{text}<br>$%{customdata[0]:,.0f} · rating %{y:.2f} · %{customdata[1]} reviews/yr<extra></extra>",
            customdata=np.c_[sub["price"], sub["reviews_365"]]))
    buttons = [{"label": c, "method": "update", "args": [{"visible": [j == i for j in range(len(cats))]}]}
               for i, c in enumerate(cats)]
    fig = _style(fig, "Product space in 3D", "Pick a category (top right); drag to rotate", size="3d")
    fig.update_layout(updatemenus=[{"buttons": buttons, "x": 1, "y": 1.12, "xanchor": "right", "yanchor": "top"}],
                      scene={"xaxis_title": "log10 price", "yaxis_title": "avg rating", "zaxis_title": "log10 reviews/yr",
                             "aspectmode": "cube", "camera": {"eye": {"x": 1.6, "y": 1.6, "z": 0.9}}},
                      showlegend=False, margin={"t": 90})
    return fig
