"""
app/main.py — Streamlit application entry point.

Run with:
    streamlit run app/main.py
"""

import streamlit as st

from app.ui.pages import cover_letter, dashboard, job_review, jobs, resume, settings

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
            options=["Dashboard", "Resume", "Cover Letter", "Job Search", "Job Review", "Settings"],
            label_visibility="collapsed",
        )
        st.divider()
        st.caption("v0.2.0 — Learning Phase")

    if page == "Dashboard":
        dashboard.render()
    elif page == "Resume":
        resume.render()
    elif page == "Cover Letter":
        cover_letter.render()
    elif page == "Job Search":
        jobs.render()
    elif page == "Job Review":
        job_review.render()
    elif page == "Settings":
        settings.render()


if __name__ == "__main__":
    main()
