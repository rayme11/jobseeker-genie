"""
app/main.py — Streamlit application entry point.

Run with:
    streamlit run app/main.py
"""

import streamlit as st

from app.ui.pages import dashboard, jobs, resume, settings

st.set_page_config(
    page_title="JobSeeker Genie",
    page_icon="🧞",
    layout="wide",
    initial_sidebar_state="expanded",
)


def main() -> None:
    with st.sidebar:
        st.title("🧞 JobSeeker Genie")
        st.caption("Automated job application assistant")
        st.divider()
        page = st.radio(
            "Navigate",
            options=["Dashboard", "Resume", "Job Search", "Settings"],
            label_visibility="collapsed",
        )
        st.divider()
        st.caption("v0.1.0 — Phase 1")

    if page == "Dashboard":
        dashboard.render()
    elif page == "Resume":
        resume.render()
    elif page == "Job Search":
        jobs.render()
    elif page == "Settings":
        settings.render()


if __name__ == "__main__":
    main()
