"""Entry point / router only. No page content here.

Run: streamlit run app.py
Will use st.navigation([...]) with st.Page for views/stats.py (default), views/health.py,
views/matches.py,
plus shared setup every page needs (load .env, init DB, sidebar refresh button).
"""
