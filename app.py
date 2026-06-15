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


def _looks_like_reset_control(text: str | None) -> bool:
    if not text:
        return False
    normalized = " ".join(text.lower().split())
    return any(token in normalized for token in ["reset", "restart"])


def _looks_like_login_submit(text: str | None) -> bool:
    if not text:
        return False
    normalized = " ".join(text.lower().split())
    return any(token in normalized for token in ["login", "log in", "sign in", "continue", "signin", "id_signin"])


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
        'button:has-text("Sign In")',
        'button:has-text("Continue")',
        'button:has-text("ID_SignIn")',
        'button[type="submit"]',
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

    clicked = False
    for selector in submit_selectors:
        try:
            locator = page.locator(selector).first
            count = await locator.count()
            if count == 0:
                continue
            await locator.wait_for(state="visible", timeout=7000)
            text = (await locator.inner_text()).strip()
            if _looks_like_login_submit(text) or selector == 'button[type="submit"]':
                await locator.click(timeout=7000)
                clicked = True
                break
        except Exception:
            continue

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
        'button:has-text("Reset")',
        'a:has-text("Reset")',
        '[role="button"]:has-text("Reset")',
        'button',
        'a',
        '[role="button"]',
    ]
    confirm_selectors = [
        'button:has-text("Confirm")',
        'button:has-text("Yes")',
        'button:has-text("OK")',
        'button:has-text("Reset")',
    ]

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=settings.headless)
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            ignore_https_errors=True,
        )
        page = await context.new_page()
        page.set_default_timeout(settings.browser_timeout_ms)

        try:
            await page.goto(
                settings.app_url,
                wait_until="domcontentloaded",
                timeout=settings.browser_timeout_ms,
            )
            try:
                await page.wait_for_load_state("load", timeout=10000)
            except PlaywrightTimeoutError:
                logger.warning("Halaman belum selesai load sepenuhnya, lanjutkan.")
            await page.wait_for_timeout(5000)
            await _login_if_needed(page)
            await page.goto(
                settings.app_url,
                wait_until="domcontentloaded",
                timeout=settings.browser_timeout_ms,
            )
            try:
                await page.wait_for_load_state("load", timeout=10000)
            except PlaywrightTimeoutError:
                logger.warning("Halaman belum selesai load setelah login, lanjutkan.")
            await page.wait_for_timeout(3000)

            clicked = False
            seen_texts: list[str] = []
            for selector in reset_selectors:
                try:
                    locator = page.locator(selector)
                    count = await locator.count()
                    if count == 0:
                        continue
                    for index in range(min(count, 20)):
                        candidate = locator.nth(index)
                        try:
                            if not await candidate.is_visible():
                                continue
                            text = (await candidate.inner_text()).strip()
                            if text:
                                seen_texts.append(text)
                            if _looks_like_reset_control(text):
                                await candidate.scroll_into_view_if_needed()
                                await candidate.click(timeout=7000)
                                clicked = True
                                break
                        except Exception:
                            continue
                    if clicked:
                        break
                except Exception:
                    continue

            if not clicked:
                raise RuntimeError(
                    "Tombol reset tidak ditemukan. Elemen terlihat: "
                    + ", ".join(seen_texts[:10])
                )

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
