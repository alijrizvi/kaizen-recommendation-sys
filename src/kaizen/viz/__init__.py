"""Charts for the analytics report and, later, the Streamlit app (build once, reuse).

Data prep (``kaizen.viz.data``) is plain pandas/DuckDB and needs no plotting library.
Charts (``kaizen.viz.charts``) use Plotly and live in the optional ``analysis`` group:
``uv sync --group analysis``.
"""
