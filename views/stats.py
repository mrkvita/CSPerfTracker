"""Stats page (wireframe p.2): FACEIT stats + correlation graphs.

1. Stats strip, similar to FACEIT: cards for K/D, K/D/A, HS%, ... plus a date control (top right).
2. "Correlation graphs":
   - dropdown: health metric (left, e.g. sleep duration)
   - date range picker (middle)
   - dropdown: performance metric (right, e.g. K/D)
   - chart below: both metrics over time (line chart, default)
   - switch: line over time <-> scatter (health x, stat y) with OLS trendline + Pearson r, n
3. Day detail, shown below the chart when the user clicks one day in it:
   performance metrics + health metrics for that day, and a small graph.
"""

import streamlit as st

st.title("Stats")
st.info("Not implemented yet (F4/F5).")
