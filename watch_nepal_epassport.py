import os, asyncio, re, time, random, hashlib, json
from datetime import datetime, timedelta
from playwright.async_api import async_playwright, TimeoutError as PWTimeout
import aiohttp

# ---------- CONFIG (via ENV) ----------
CHECK_SECONDS = int(os.getenv("CHECK_SECONDS", "60"))          # pause between full cycles
PORTAL_HOME = "https://emrtds.nepalpassport.gov.np/appointment"
APPOINTMENT_COUNTRY = os.getenv("APPOINTMENT_COUNTRY", "Other")

# "NE, Canberra|NE, Ottawa" -> ["NE, Canberra", "NE, Ottawa"]
LOCATIONS = [s.strip() for s in os.getenv("LOCATIONS", "NE, Canberra").split("|") if s.strip()]

HEADLESS = os.getenv("HEADLESS", "true").lower() == "true"
SLOW_MO_MS = int(os.getenv("SLOW_MO_MS", "0"))
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")
RESTART_DELAY_SECONDS = int(os.getenv("RESTART_DELAY_SECONDS", "10"))
MAX_MONTHS_AHEAD = int(os.getenv("MAX_MONTHS_AHEAD", "6"))

# Optional reminder behavior (disabled by default)
REPEAT_REMINDER_MINUTES = int(os.getenv("REPEAT_REMINDER_MINUTES", "0"))  # 0 = off

# ---------- Selectors/Patterns ----------
DATE_CELL_SELECTORS = [
    ".ui-datepicker-calendar td:not(.ui-state-disabled) a",
    ".ui-datepicker-calendar td:not(.ui-state-disabled) button",
    "td[role='gridcell']:not([aria-disabled='true']) a",
    "td[role='gridcell']:not([aria-disabled='true']) button",
    ".datepicker-days td.day:not(.disabled)",
    "[role='grid'] [role='gridcell']:not([aria-disabled='true'])",
]
DATE_TEXT = re.compile(r"^(?:[1-9]|[12]\d|3[01])$")
NEGATIVE_HINTS = ("no appointments", "fully booked", "no slot", "not available")

MONTH_ABBR = {
    "january":"Jan","february":"Feb","march":"Mar","april":"Apr","may":"May","june":"Jun",
    "july":"Jul","august":"Aug","september":"Sep","october":"Oct","november":"Nov","december":"Dec"
}

# ---------- Telegram ----------
async def tg_send(session, text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram not configured (TELEGRAM_* envs)"); return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text}
    try:
        async with session.post(url, json=payload, timeout=15) as r:
            body = await r.text()
            if r.status == 200:
                print("✅ Telegram sent")
                return True
            else:
                print(f"❌ Telegram failed: status={r.status} body={body}")
                return False
    except Exception as e:
        print(f"❌ Telegram exception: {e}")
        return False

# ---------- Page actions ----------
async def click_by_text(page, txt, timeout=10000):
    await page.get_by_text(txt, exact=False).first.click(timeout=timeout)

async def select_custom_dropdown_by_label(page, label_text, option_text):
    container = page.locator(f"label:has-text('{label_text}')").first
    if not await container.count():
        container = page.get_by_text(label_text, exact=False).first

    trigger = container.locator(
        "xpath=.."
    ).locator("select, [role='combobox'], [aria-haspopup='listbox'], .ng-select, "
              ".mat-select, .mat-select-trigger, .select2, .select2-selection, "
              "button, [role='button']").first

    await trigger.scroll_into_view_if_needed()
    await trigger.click(timeout=8000)

    try:
        await page.get_by_role("option", name=option_text, exact=False).first.click(timeout=6000)
        return
    except:
        pass
    for sel in [
        f"text={option_text}",
        f"li:has-text('{option_text}')",
        f"[role='listbox'] >> text={option_text}",
        f"[role='menu'] >> text={option_text}",
        f".cdk-overlay-container >> text={option_text}",
        f".ng-dropdown-panel >> text={option_text}",
        f".select2-results__option:has-text('{option_text}')",
    ]:
        try:
            await page.locator(sel).first.click(timeout=6000)
            return
        except:
            continue
    try:
        await page.keyboard.type(option_text)
        await page.keyboard.press("Enter")
    except:
        pass

async def wait_for_calendar(page):
    try:
        await page.wait_for_load_state("networkidle", timeout=10000)
    except:
        pass
    for sel in [".ui-datepicker-calendar", ".datepicker-days", "[role='grid']", ".calendar"]:
        try:
            await page.locator(sel).first.wait_for(timeout=8000)
            return True
        except:
            continue
    return False

async def go_to_flow(page):
    await page.goto(PORTAL_HOME, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(300)
    await click_by_text(page, "Apply for passport")
    await page.wait_for_timeout(300)
    await click_by_text(page, "Renewal")
    await page.wait_for_timeout(300)
    await click_by_text(page, "Ordinary 34")
    await page.wait_for_timeout(300)
    await click_by_text(page, "Proceed")
    await page.wait_for_timeout(300)
    await click_by_text(page, "I Agree")
    await page.wait_for_timeout(500)
    await select_custom_dropdown_by_label(page, "Appointment Country", APPOINTMENT_COUNTRY)
    await page.wait_for_timeout(400)

async def select_location_and_wait_calendar(page, location_text):
    await select_custom_dropdown_by_label(page, "Appointment Location", location_text)
    await page.wait_for_timeout(700)
    return await wait_for_calendar(page)

# ---------- Calendar parsing ----------
async def read_month_label(page):
    candidates = [
        ".ui-datepicker-title",
        ".datepicker .datepicker-switch",
        ".calendar .month",
        "[class*='datepicker'] [class*='title']",
    ]
    text = ""
    for sel in candidates:
        try:
            el = page.locator(sel).first
            if await el.count():
                t = (await el.inner_text()).strip()
                if t:
                    text = t
                    break
        except:
            continue
    m = re.search(r"([A-Za-z]+)\s+(\d{4})", text)
    if not m:
        m2 = re.search(r"([A-Za-z]+)", text)
        if m2:
            month_word = m2.group(1).lower()
            return (MONTH_ABBR.get(month_word, m2.group(1)[:3]), None)
        return ("???", None)
    month_word = m.group(1).lower()
    year = int(m.group(2))
    return (MONTH_ABBR.get(month_word, m.group(1)[:3]), year)

async def find_available_dates_current_month(page):
    body = (await page.content()).lower()
    if any(k in body for k in NEGATIVE_HINTS):
        return []
    dates = set()
    for sel in DATE_CELL_SELECTORS:
        els = page.locator(sel)
        count = await els.count()
        for i in range(count):
            try:
                t = (await els.nth(i).inner_text()).strip()
                if DATE_TEXT.match(t):
                    dates.add(t)
            except:
                pass
    return sorted(dates, key=lambda x: int(x))

async def find_available_dates_multi_month(page, max_months=6):
    result = {}
    for _ in range(max_months):
        mon_abbr, year = await read_month_label(page)
        key = f"{mon_abbr} {year}" if year else mon_abbr
        slots = await find_available_dates_current_month(page)
        if slots:
            result.setdefault(key, [])
            merged = sorted(set(result[key] + slots), key=lambda x: int(x))
            result[key] = merged
        try:
            next_btn = page.locator(".ui-datepicker-next, .next, .datepicker .next").first
            await next_btn.click(timeout=3000)
            await page.wait_for_timeout(600)
        except:
            break
    return result

# ---------- Formatting & hashing ----------
def format_month_slots_for_message(month_slots_dict):
    if not month_slots_dict:
        return ""
    def month_key(k):
        m = re.search(r"(\b\d{4}\b)$", k)
        yr = int(m.group(1)) if m else 9999
        month_order = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]
        mon = k.split()[0][:3]
        try:
            idx = month_order.index(mon)
        except:
            idx = 99
        return (yr, idx)
    lines = []
    for k in sorted(month_slots_dict.keys(), key=month_key):
        days = ", ".join(month_slots_dict[k])
        lines.append(f"{k}: {days}")
    return "\n".join(lines)

def hash_month_slots(month_slots):
    payload = json.dumps(month_slots, sort_keys=True).encode()
    return hashlib.sha1(payload).hexdigest()

# ---------- One cycle ----------
async def run_cycle(session, reminder_state):
    last_hash_by_loc = reminder_state.get("hashes", {})
    last_alert_time = reminder_state.get("last_alert_time", {})  # loc -> datetime ISO string

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=HEADLESS, slow_mo=SLOW_MO_MS if not HEADLESS else 0)
        ctx = await browser.new_context()
        page = await ctx.new_page()

        print("✅ Watcher cycle started")
        await tg_send(session, "✅ Passport Watcher Started — multi-month, multi-location.")

        try:
            while True:
                await go_to_flow(page)

                for loc in LOCATIONS:
                    print(f"\n🔍 Checking: {loc}")
                    ok = await select_location_and_wait_calendar(page, loc)
                    if not ok:
                        print("  Calendar not loaded yet.")
                        continue

                    month_slots = await find_available_dates_multi_month(page, max_months=MAX_MONTHS_AHEAD)
                    now = datetime.utcnow()

                    if month_slots:
                        msg_body = format_month_slots_for_message(month_slots)
                        new_hash = hash_month_slots({ "loc": loc, "slots": month_slots })

                        if last_hash_by_loc.get(loc) != new_hash:
                            msg = f"🎉 Slots for {loc}:\n{msg_body}"
                            print(msg)
                            await tg_send(session, msg)
                            last_hash_by_loc[loc] = new_hash
                            last_alert_time[loc] = now.isoformat()

                        elif REPEAT_REMINDER_MINUTES > 0:
                            last_iso = last_alert_time.get(loc)
                            last_dt = datetime.fromisoformat(last_iso) if last_iso else datetime.min
                            if now - last_dt > timedelta(minutes=REPEAT_REMINDER_MINUTES):
                                msg = f"⏳ Reminder — Slots still available for {loc}:\n{msg_body}"
                                print(msg)
                                await tg_send(session, msg)
                                last_alert_time[loc] = now.isoformat()

                    else:
                        print(f"  [{now.strftime('%H:%M:%S')}] none for {loc}")

                time.sleep(CHECK_SECONDS + random.uniform(-2, 2))

        finally:
            await browser.close()

    reminder_state["hashes"] = last_hash_by_loc
    reminder_state["last_alert_time"] = last_alert_time
    return reminder_state

# ---------- Persistence wrapper ----------
async def main():
    state = {"hashes": {}, "last_alert_time": {}}
    async with aiohttp.ClientSession() as session:
        ok = await tg_send(session, "🟢 Watcher booting (persistence enabled).")
        print("Telegram startup:", "OK" if ok else "FAILED")

        while True:
            try:
                state = await run_cycle(session, state)
            except Exception as e:
                err = f"⚠️ Watcher error: {type(e).__name__}: {e}"
                print(err)
                await tg_send(session, err)
                print(f"Restarting in {RESTART_DELAY_SECONDS}s…")
                await asyncio.sleep(RESTART_DELAY_SECONDS)

if __name__ == "__main__":
    asyncio.run(main())
