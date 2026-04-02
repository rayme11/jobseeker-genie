"""
app/main.py — Streamlit application entry point.

Run with:
    streamlit run app/main.py
"""
import logging
import sys
import pathlib

# Ensure the project root is on sys.path when Streamlit runs this file
# directly (e.g. `streamlit run app/main.py` without PYTHONPATH set).
_project_root = str(pathlib.Path(__file__).parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)


def _setup_logging() -> None:
    """Configure a human-readable console handler for the app package.

    Streamlit replaces sys.stderr with an internal pipe during script
    execution, so logging to sys.stderr goes into Streamlit's buffer and
    never reaches the terminal.  sys.__stderr__ is the original file
    descriptor that was open before Streamlit swapped it — writing there
    always reaches the terminal where `streamlit run` was invoked.
    """
    from app.config import settings

    level = getattr(logging, settings.log_level, logging.INFO)

    fmt = logging.Formatter(
        fmt="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
        datefmt="%H:%M:%S",
    )

    # sys.__stderr__ bypasses Streamlit's internal stderr redirection.
    terminal_stderr = sys.__stderr__ or sys.stderr
    handler = logging.StreamHandler(terminal_stderr)
    handler.setFormatter(fmt)
    handler.setLevel(level)

    app_logger = logging.getLogger("app")
    # Guard against duplicate handlers on Streamlit hot-reloads.
    if not app_logger.handlers:
        app_logger.addHandler(handler)
    app_logger.setLevel(level)
    app_logger.propagate = False  # don't double-print via root logger

    # Quieten noisy third-party loggers.
    for noisy in ("httpx", "httpcore", "openai", "urllib3", "playwright"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


_setup_logging()
_log = logging.getLogger("app.main")

import streamlit as st

from app.ui.pages import cover_letter, dashboard, job_review, jobs, learning, resume, settings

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
            options=["Dashboard", "Resume", "Cover Letter", "Job Search", "Job Review", "Learning", "Settings"],
            label_visibility="collapsed",
        )
        st.divider()
        st.caption("v0.2.0 — Learning Phase")
        st.markdown(
            "Author: [R. Maldonado](https://www.linkedin.com/in/rmaldonado)",
            unsafe_allow_html=False,
        )

    _log.debug("Rendering page: %s", page)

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
    elif page == "Learning":
        learning.render()
    elif page == "Settings":
        settings.render()


# Log once when the module is first imported (not on every Streamlit rerun).
if "_app_started" not in st.session_state:
    st.session_state["_app_started"] = True
    _log.info("=" * 60)
    _log.info("JobSeeker Genie v0.2.0 — Learning Phase — starting up")
    _log.info("=" * 60)


if __name__ == "__main__":
    main()
