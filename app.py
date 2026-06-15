import asyncio
import contextlib
import logging
import os
from contextlib import asynccontextmanager
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("jrm-reset-bot")


class Settings:
    app_url = os.getenv(
        "JRM_APP_URL",
        "https://justrunmy.app/panel/application/36511/",
    )
    email = os.getenv("JRM_EMAIL", "")
    password = os.getenv("JRM_PASSWORD", "")
    auth_token = os.getenv("RESET_API_TOKEN", "")
    headless = os.getenv("HEADLESS", "true").lower() != "false"
    browser_timeout_ms = int(os.getenv("BROWSER_TIMEOUT_MS", "30000"))
    auto_reset_enabled = os.getenv("AUTO_RESET_ENABLED", "false").lower() == "true"
    auto_reset_interval_hours = float(os.getenv("AUTO_RESET_INTERVAL_HOURS", "12"))


settings = Settings()
state: dict[str, Any] = {"last_result": None}
background_task: asyncio.Task | None = None


async def _try_click(page, selectors: list[str], timeout_ms: int = 5000) -> bool:
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            await locator.wait_for(state="visible", timeout=timeout_ms)
            await locator.click(timeout=timeout_ms)
            return True
        except Exception:
            continue
    return False


async def _login_if_needed(page) -> None:
    email_selectors = [
        'input[type="email"]',
        'input[name="email"]',
        'input[autocomplete="username"]',
        'input[placeholder*="mail" i]',
    ]
    password_selectors = [
        'input[type="password"]',
        'input[name="password"]',
        'input[autocomplete="current-password"]',
    ]
    submit_selectors = [
        'button:has-text("Login")',
        'button:has-text("Log in")',
        'button:has-text("Sign in")',
        'button:has-text("Continue")',
        'input[type="submit"]',
    ]

    visible_email = False
    for selector in email_selectors:
        if await page.locator(selector).count():
            visible_email = True
            await page.locator(selector).first.fill(settings.email)
            break

    if not visible_email:
        return

    for selector in password_selectors:
        if await page.locator(selector).count():
            await page.locator(selector).first.fill(settings.password)
            break
    else:
        raise RuntimeError("Kolom password tidak ditemukan pada halaman login.")

    clicked = await _try_click(page, submit_selectors, timeout_ms=7000)
    if not clicked:
        raise RuntimeError("Tombol login tidak ditemukan.")

    await page.wait_for_load_state("networkidle", timeout=settings.browser_timeout_ms)


async def perform_reset() -> dict[str, Any]:
    if not settings.email or not settings.password:
        raise RuntimeError(
            "JRM_EMAIL dan JRM_PASSWORD wajib diisi lewat environment variable."
        )

    reset_selectors = [
        'button:has-text("Reset Timer")',
        'a:has-text("Reset Timer")',
        'button:has-text("Reset timer")',
        '[role="button"]:has-text("Reset Timer")',
    ]
    confirm_selectors = [
        'button:has-text("Confirm")',
        'button:has-text("Yes")',
        'button:has-text("OK")',
        'button:has-text("Reset")',
    ]

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=settings.headless)
        context = await browser.new_context()
        page = await context.new_page()
        page.set_default_timeout(settings.browser_timeout_ms)

        try:
            await page.goto(settings.app_url, wait_until="domcontentloaded")
            await _login_if_needed(page)
            await page.goto(settings.app_url, wait_until="networkidle")

            clicked = await _try_click(page, reset_selectors, timeout_ms=7000)
            if not clicked:
                raise RuntimeError("Tombol `Reset Timer` tidak ditemukan.")

            await _try_click(page, confirm_selectors, timeout_ms=3000)
            await page.wait_for_timeout(2000)

            result = {
                "ok": True,
                "url": page.url,
                "message": "Reset timer berhasil dipicu.",
                "title": await page.title(),
            }
            state["last_result"] = result
            return result
        except PlaywrightTimeoutError as exc:
            raise RuntimeError(f"Timeout saat mengakses dashboard: {exc}") from exc
        finally:
            await context.close()
            await browser.close()


async def periodic_reset_loop() -> None:
    interval_seconds = max(settings.auto_reset_interval_hours, 1) * 3600
    logger.info(
        "Auto reset aktif. Interval: %.2f jam", settings.auto_reset_interval_hours
    )
    while True:
        try:
            result = await perform_reset()
            logger.info("Auto reset sukses: %s", result["message"])
        except Exception as exc:
            logger.exception("Auto reset gagal: %s", exc)
            state["last_result"] = {"ok": False, "message": str(exc)}
        await asyncio.sleep(interval_seconds)


def verify_token(x_reset_token: str | None) -> None:
    if not settings.auth_token:
        return
    if x_reset_token != settings.auth_token:
        raise HTTPException(status_code=401, detail="Token endpoint tidak valid.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    global background_task
    if settings.auto_reset_enabled:
        background_task = asyncio.create_task(periodic_reset_loop())
    try:
        yield
    finally:
        if background_task:
            background_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await background_task


app = FastAPI(title="JustRunMyApp Reset Bot", version="1.0.0", lifespan=lifespan)


@app.get("/")
async def home() -> dict[str, Any]:
    return {
        "service": "JustRunMyApp Reset Bot",
        "status": "running",
        "target": settings.app_url,
        "auto_reset_enabled": settings.auto_reset_enabled,
        "routes": ["/health", "/reset"],
    }


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "last_result": state["last_result"]}


@app.post("/reset")
async def reset_timer(
    x_reset_token: str | None = Header(default=None),
) -> dict[str, Any]:
    verify_token(x_reset_token)
    try:
        return await perform_reset()
    except Exception as exc:
        logger.exception("Reset manual gagal: %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
