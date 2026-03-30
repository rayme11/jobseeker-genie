from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from app.automation.linkedin_bot import LinkedInBot


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("debug_easy_apply")


MODAL_SELECTOR = (
    '[data-test-modal-id="easy-apply-modal"], '
    '.jobs-easy-apply-modal, '
    '.artdeco-modal'
)


def modal_visible(bot: LinkedInBot, timeout_ms: int = 5000) -> bool:
    assert bot.page
    try:
        bot.page.wait_for_selector(MODAL_SELECTOR, state="visible", timeout=timeout_ms)
        return True
    except Exception:
        return False


def dump_button_state(bot: LinkedInBot) -> None:
    assert bot.page
    state = bot.page.evaluate(
        """() => {
            const btn =
                document.getElementById('jobs-apply-button-id') ||
                document.querySelector('button.jobs-apply-button') ||
                document.querySelector('button[data-live-test-job-apply-button]') ||
                [...document.querySelectorAll('button')]
                    .find(b => (b.getAttribute('aria-label') || '').includes('Easy Apply'));

            if (!btn) {
                return {
                    found: false,
                    buttons: [...document.querySelectorAll('button')]
                        .map(b => ({
                            text: b.innerText.trim(),
                            ariaLabel: b.getAttribute('aria-label'),
                            id: b.id,
                            className: b.className,
                        }))
                        .filter(b => b.text || b.ariaLabel),
                };
            }

            const rect = btn.getBoundingClientRect();
            const style = window.getComputedStyle(btn);
            return {
                found: true,
                text: btn.innerText,
                ariaLabel: btn.getAttribute('aria-label'),
                id: btn.id,
                className: btn.className,
                disabled: !!btn.disabled,
                ariaDisabled: btn.getAttribute('aria-disabled'),
                pointerEvents: style.pointerEvents,
                display: style.display,
                visibility: style.visibility,
                opacity: style.opacity,
                rect: {
                    x: rect.x,
                    y: rect.y,
                    width: rect.width,
                    height: rect.height,
                },
                centerElementHtml: document.elementFromPoint(
                    rect.x + rect.width / 2,
                    rect.y + rect.height / 2,
                )?.outerHTML || null,
                outerHTML: btn.outerHTML,
            };
        }"""
    )
    logger.info("Button state: %s", state)


def goto_job(bot: LinkedInBot, url: str) -> None:
    assert bot.page
    bot.page.goto(url, wait_until="domcontentloaded")
    try:
        bot.page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    time.sleep(2)
    logger.info("Landed on: %s | title=%r", bot.page.url, bot.page.title())


def try_clicks(bot: LinkedInBot, pause_before: bool) -> None:
    assert bot.page
    Path("logs").mkdir(exist_ok=True)
    bot.page.screenshot(path="logs/debug_easy_apply_before.png")
    dump_button_state(bot)

    if pause_before:
        logger.info("Opening Playwright inspector before click attempt.")
        bot.page.pause()

    apply_btn = bot.page.locator(
        "#jobs-apply-button-id, "
        "button.jobs-apply-button, "
        "button[data-live-test-job-apply-button], "
        "button[aria-label*='Easy Apply']"
    ).first

    strategies = []

    def locator_force_click() -> None:
        apply_btn.scroll_into_view_if_needed()
        apply_btn.click(force=True, timeout=10000)

    strategies.append(("locator_force_click", locator_force_click))

    def mouse_click() -> None:
        box = apply_btn.bounding_box()
        if not box:
            raise RuntimeError("No bounding box for apply button")
        cx = box["x"] + box["width"] / 2
        cy = box["y"] + box["height"] / 2
        bot.page.mouse.move(cx, cy)
        time.sleep(0.2)
        bot.page.mouse.click(cx, cy)

    strategies.append(("mouse_click", mouse_click))

    def dispatch_event_click() -> None:
        apply_btn.dispatch_event("click")

    strategies.append(("dispatch_event_click", dispatch_event_click))

    def js_click() -> None:
        bot.page.evaluate(
            """() => {
                const btn =
                    document.getElementById('jobs-apply-button-id') ||
                    document.querySelector('button.jobs-apply-button') ||
                    document.querySelector('button[data-live-test-job-apply-button]') ||
                    [...document.querySelectorAll('button')]
                        .find(b => (b.getAttribute('aria-label') || '').includes('Easy Apply'));
                if (!btn) {
                    throw new Error('Easy Apply button not found');
                }
                btn.click();
            }"""
        )

    strategies.append(("js_click", js_click))

    for name, strategy in strategies:
        logger.info("Trying strategy: %s", name)
        try:
            strategy()
        except Exception as exc:
            logger.exception("Strategy %s failed: %s", name, exc)
            continue

        if modal_visible(bot, timeout_ms=6000):
            logger.info("Modal opened after %s", name)
            bot.page.screenshot(path=f"logs/debug_easy_apply_{name}_modal.png")
            return

        logger.warning("No modal after %s", name)
        bot.page.screenshot(path=f"logs/debug_easy_apply_{name}_no_modal.png")
        dump_button_state(bot)

    logger.error("All click strategies completed without opening the modal.")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url", help="LinkedIn job URL, ideally /jobs/view/{id}/")
    parser.add_argument(
        "--pause",
        action="store_true",
        help="Open Playwright inspector before click attempts",
    )
    args = parser.parse_args()

    with LinkedInBot() as bot:
        bot.login()
        goto_job(bot, args.url)
        try_clicks(bot, pause_before=args.pause)
        logger.info("Leaving browser open for 60 seconds for manual inspection.")
        time.sleep(60)


if __name__ == "__main__":
    main()