"""Clicks through the site and checks that every flow ends in the right state.

    python tools/check_flows.py [base URL] [chromium|webkit|firefox] [flow,flow...]

Needs Playwright and the local server (python -m http.server 8765). Statistics and other
outside addresses are blocked, so a run is not counted as a visit.
"""
import json
import sys
from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/").rstrip("/")
ENGINE = sys.argv[2] if len(sys.argv) > 2 else "chromium"
ONLY = sys.argv[3].split(",") if len(sys.argv) > 3 else None
SLUG = "spark-sejong"
FLOWS = []
STATE = """() => ({
  path: location.pathname, title: document.title,
  win: !document.getElementById('win').hidden, lb: !document.getElementById('lightbox').hidden,
  sheet: document.body.classList.contains('sheet-open'), colony: document.body.classList.contains('colony-open'),
  modal: document.body.classList.contains('modal') })"""


def flow(fn):
    if not ONLY or fn.__name__ in ONLY:
        FLOWS.append(fn)
    return fn


class Site:
    def __init__(self, browser, **ctx):
        self.ctx = browser.new_context(**{"viewport": {"width": 1280, "height": 800}, **ctx})
        self.ctx.route(lambda u: not u.startswith(BASE) and u.startswith("http"), lambda r: r.abort())
        self.p = self.ctx.new_page()
        self.errors = []
        # Playwright's WebKit raises this from its own <video controls>, on any page with a video
        self.p.on("pageerror", lambda e: self.errors.append(str(e)) if "Temporal.Duration" not in str(e) else None)
        self.p.on("response", lambda r: self.errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)

    def go(self, path="/"):
        self.p.goto(BASE + path, wait_until="load")
        self.enter()

    def enter(self):
        """Passes the entry screen; a project's own page opens without one."""
        if self.p.evaluate("!!document.body.dataset.project"):
            assert not self.p.is_visible("#gate"), "no entry screen on a project's page"
            return
        self.p.click("#gate-enter")
        self.p.wait_for_selector("#gate", state="hidden")

    def expect(self, what, **want):
        """Waits up to 3 s for the page to reach the wanted state, then checks that it stays."""
        test = "w => { const s = (" + STATE + ")(); return Object.keys(w).every(k => s[k] === w[k]); }"
        try:
            self.p.wait_for_function(test, arg=want, timeout=3000)
            self.p.wait_for_timeout(350)
        except Exception:
            pass
        got = self.p.evaluate(STATE)
        bad = {k: got[k] for k in want if got[k] != want[k]}
        assert not bad, f"{what}: wanted {json.dumps(want)}, got {json.dumps(bad)}"

    def sheet_row(self, slug=SLUG):
        self.p.click("#toggle-view")
        self.expect("index opens the sheet", sheet=True)
        self.p.wait_for_timeout(700)
        self.p.click(f'.rows a[data-slug="{slug}"]')
        self.expect("a row opens its project", win=True, path=f"/projects/{slug}/")


@flow
def colonies_and_projects(s):
    s.go()
    for i in range(3):
        s.p.click(f".colony-item:nth-child({i + 1}) .colony")
        s.expect("colony opens", colony=True)
        s.p.wait_for_timeout(1500)
        s.p.click(".node-item.shown .node")
        s.expect("node opens its project", win=True)
        s.p.keyboard.press("Escape")
        s.expect("Esc closes the project", win=False, modal=False, path="/", colony=True)
        s.p.keyboard.press("Escape")
        s.expect("Esc closes the colony", colony=False)


@flow
def every_project(s):
    s.go()
    slugs = s.p.evaluate("PROJECTS.map(p => p.slug)")
    for slug in slugs:
        s.p.goto(f"{BASE}/projects/{slug}/", wait_until="load")
        s.enter()
        s.expect("project page opens its window", win=True, path=f"/projects/{slug}/")
        broken = s.p.evaluate("""async () => {
          const bad = [];
          for (const i of document.querySelectorAll('#win-body img')) {
            i.loading = 'eager'; try { await i.decode(); } catch (e) { bad.push(i.src); } }
          for (const v of document.querySelectorAll('#win-body video')) for (const u of [v.src, v.poster])
            if (!(await fetch(u, { method: 'HEAD' })).ok) bad.push(u);
          return bad; }""")
        assert not broken, f"{slug}: broken media {broken}"


@flow
def project_page_close(s):
    s.go(f"/projects/{SLUG}/")
    s.p.click(".win-close")
    s.expect("closing goes home", win=False, path="/")


@flow
def step_through_projects(s):
    s.go(f"/projects/{SLUG}/")
    slugs = s.p.evaluate("PROJECTS.map(p => p.slug)")
    at = slugs.index(SLUG)
    s.p.click(".win-steps a:last-child")
    s.expect("next opens the next project", win=True, path=f"/projects/{slugs[at + 1]}/")
    s.p.click(".win-steps a:first-child")
    s.p.wait_for_timeout(700)
    s.p.click(".win-steps a:first-child")
    s.expect("previous wraps around", win=True, path=f"/projects/{slugs[at - 1]}/")
    s.p.click(".win-close")
    s.expect("one click closes", win=False, modal=False, path="/")
    # from an open colony into the next one: the field follows
    s.p.click(".colony-item:nth-child(1) .colony")
    s.p.wait_for_timeout(1500)
    s.p.click(".node-item.shown:last-child .node")
    s.expect("last project of the colony", win=True)
    s.p.wait_for_timeout(700)
    s.p.click(".win-steps a:last-child")
    s.expect("next crosses into the next colony", win=True)
    assert s.p.evaluate("document.querySelector('#group-nav [aria-pressed=true]').textContent").startswith("Research"), "colony follows"
    s.p.wait_for_timeout(700)
    s.p.keyboard.press("Escape")
    s.expect("Esc closes to the colony", win=False, colony=True, path="/")
    assert s.p.evaluate("document.activeElement.className").startswith("node"), "focus is on the project's node"


@flow
def back_after_next(s):
    s.go(f"/projects/{SLUG}/")
    slugs = s.p.evaluate("PROJECTS.map(p => p.slug)")
    s.p.keyboard.press("ArrowRight")
    s.expect("the right arrow opens the next project", win=True, path=f"/projects/{slugs[slugs.index(SLUG) + 1]}/")
    s.p.go_back()
    s.expect("back returns to the first one", win=True, path=f"/projects/{SLUG}/")


@flow
def window_scrolls_from_anywhere(s):
    s.go(f"/projects/{SLUG}/")
    s.p.wait_for_timeout(900)
    top = lambda: s.p.evaluate("document.querySelector('.win-media').scrollTop")
    for key in ("PageDown", "ArrowDown", " "):
        was = top()
        s.p.keyboard.press(key)
        s.p.wait_for_timeout(700)
        assert top() > was, f"{key!r} scrolls the images"
    was = top()
    s.p.mouse.move(400, 70)  # the window's header
    s.p.mouse.wheel(0, 200)
    s.p.wait_for_timeout(400)
    assert top() > was, "the wheel over the header scrolls the images"


@flow
def reduced_motion_stands_still(s):
    s.p.emulate_media(reduced_motion="reduce")
    s.p.goto(BASE + "/?gl=1", wait_until="load")
    s.p.wait_for_timeout(3000)
    if not s.p.evaluate("!!window.physarum"):
        return
    s.p.evaluate("() => { window.draws = 0; const f = physarum.render; physarum.render = b => { draws++; f(b); }; }")
    word = s.p.inner_text("#gate-name")
    s.p.wait_for_timeout(1500)
    assert s.p.evaluate("draws") == 0 and s.p.inner_text("#gate-name") == word, "the entry screen stands still"
    s.enter()
    s.p.click(".colony-item:nth-child(1) .colony")
    s.expect("a colony opens", colony=True)
    s.p.wait_for_function("draws === 1", timeout=8000)


@flow
def sheet_project_and_back(s):
    s.go()
    s.sheet_row()
    s.p.click(".win-close")
    s.expect("closing returns to the sheet", win=False, sheet=True, path="/")
    s.p.go_forward()
    s.expect("forward reopens", win=True)
    s.p.go_back()
    s.expect("back closes", win=False, sheet=True)
    s.p.click(".sheet-close")
    s.expect("sheet closes", sheet=False)


@flow
def reload_on_project_from_sheet(s):
    s.go()
    s.sheet_row()
    s.p.reload()
    s.enter()
    s.expect("reload keeps the project", win=True)
    kept = s.p.evaluate("!!history.state")  # Playwright's Firefox drops it: then closing goes home
    s.p.click(".win-close")
    s.expect("closing returns to the sheet", win=False, sheet=kept, path="/")


@flow
def viewer(s):
    s.go(f"/projects/{SLUG}/")
    s.p.click(".shot")
    s.expect("viewer opens", lb=True)
    a = s.p.inner_text(".lb-count")
    s.p.keyboard.press("ArrowRight")
    assert s.p.inner_text(".lb-count") != a, "arrow key steps"
    s.p.keyboard.press("Escape")
    s.expect("Esc closes only the viewer", lb=False, win=True)
    s.p.keyboard.press("Escape")
    s.expect("second Esc closes the project", win=False, path="/")


@flow
def viewer_forward_then_close(s):
    s.go()
    s.sheet_row()
    s.p.click(".shot")
    s.expect("viewer opens", lb=True)
    s.p.go_back()
    s.expect("back closes the viewer", lb=False, win=True)
    s.p.go_forward()
    s.p.wait_for_timeout(400)
    if s.p.evaluate(STATE)["lb"]:
        s.p.keyboard.press("Escape")
        s.expect("Esc closes the viewer", lb=False)
    s.p.click(".win-close")
    s.expect("one click closes the project", win=False, path="/")


@flow
def viewer_reload_then_close(s):
    s.go()
    s.sheet_row()
    s.p.click(".shot")
    s.expect("viewer opens", lb=True)
    s.p.reload()
    s.enter()
    s.expect("project is back", win=True)
    s.p.click(".win-close")
    s.expect("one click closes the project", win=False, path="/")


@flow
def wheel(s):
    s.go()
    s.p.mouse.move(640, 300)
    s.p.keyboard.down("Control")
    s.p.evaluate("dispatchEvent(new WheelEvent('wheel', { deltaY: 200, ctrlKey: true }))")
    s.p.keyboard.up("Control")
    s.p.wait_for_timeout(300)
    s.expect("pinch or Ctrl + wheel only zooms", sheet=False)
    s.p.mouse.wheel(0, 200)
    s.expect("wheel raises the sheet", sheet=True)
    s.p.wait_for_timeout(800)
    s.p.mouse.wheel(0, -200)
    s.expect("wheel up at the top lowers it", sheet=False)


@flow
def header_and_tabs(s):
    s.go()
    for sel, name in (('[data-panel="about"]', "about"), ("#cv-link", "cv"), ('[data-panel="contact"]', "contact")):
        s.p.click(f".top {sel}")
        s.expect(f"{name} opens the sheet", sheet=True)
        s.p.wait_for_timeout(700)
        cur = s.p.get_attribute('.sheet-tabs [aria-current="true"]', "data-to")
        assert cur == name, f"tab {name}: marked {cur}"
        s.p.click(".sheet-close")
        s.expect("closes", sheet=False)
        s.p.wait_for_timeout(700)


@flow
def filters(s):
    s.go()
    s.p.click("#toggle-view")
    s.expect("sheet", sheet=True)
    s.p.wait_for_timeout(700)
    for g in ("practice", "research", "media", "all"):
        s.p.click(f'[data-filter="{g}"]')
        n = s.p.evaluate("[...document.querySelectorAll('.rows > li')].filter(l => l.offsetHeight).length")
        want = s.p.evaluate("g => PROJECTS.filter(p => g === 'all' || p.group === g).length", g)
        assert n == want, f"filter {g}: {n} rows, wanted {want}"
    s.p.click('[data-sort="year"]')
    years = s.p.evaluate("[...document.querySelectorAll('.rows > li')].map(l => +l.dataset.year)")
    assert years == sorted(years, reverse=True), f"year order {years}"


@flow
def keyboard_only(s):
    s.go()
    s.p.focus(".colony-item:nth-child(2) .colony")
    s.p.keyboard.press("Enter")
    s.expect("Enter opens the colony", colony=True)
    s.p.wait_for_timeout(1500)
    s.p.keyboard.press("Enter")
    s.expect("focus is on the first project", win=True)
    s.p.keyboard.press("Escape")
    s.expect("Esc", win=False)
    assert s.p.evaluate("document.activeElement.className").startswith("node"), "focus returns to the node"


@flow
def resize_and_sound(s):
    s.go()
    s.p.click("#sound")
    assert s.p.inner_text("#sound").lower() == "sound off"
    for w, h in ((390, 844), (844, 390), (1280, 800)):
        s.p.set_viewport_size({"width": w, "height": h})
        s.p.wait_for_timeout(450)
        over = s.p.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert over <= 0, f"{w}x{h}: {over}px sideways overflow"


@flow
def click_grows_veins(s):
    s.go("/?gl=1")
    s.p.wait_for_timeout(800)
    if not s.p.evaluate("!!window.physarum"):
        return
    s.p.evaluate("() => { window.bursts = []; const f = physarum.setBurst; physarum.setBurst = (x, y) => { bursts.push([x, y]); f(x, y); }; }")
    s.p.mouse.click(640, 640)
    assert s.p.evaluate("bursts") == [[0.5, 0.8]], f"a click bursts where it lands: {s.p.evaluate('bursts')}"
    s.p.mouse.move(600, 600); s.p.mouse.down(); s.p.mouse.move(700, 640, steps=4); s.p.mouse.up()
    assert s.p.evaluate("bursts.length") == 1, "a drag only disturbs"
    s.p.click(".colony-item:nth-child(1) .colony")
    s.expect("a colony still opens", colony=True)
    assert s.p.evaluate("bursts.length") == 1, "a colony's click is not the field's"


@flow
def phone_way_back(s):
    s.go()
    s.p.set_viewport_size({"width": 390, "height": 844})
    s.p.wait_for_timeout(450)
    assert not s.p.is_visible("#group-nav button"), "no second menu on phones"
    s.p.click(".colony-item:nth-child(2) .colony")
    s.expect("colony opens", colony=True)
    s.p.click("#group-nav button:first-child")
    s.expect("All work goes back", colony=False)


@flow
def lost_context(s):
    s.go("/?gl=1")
    s.p.wait_for_timeout(500)
    if not s.p.evaluate("!!window.physarum"):
        return
    s.p.evaluate("""() => { const x = document.getElementById('field').getContext('webgl2').getExtension('WEBGL_lose_context');
      x.loseContext(); setTimeout(() => x.restoreContext(), 300); }""")
    s.p.wait_for_function("document.body.classList.contains('poster')", timeout=3000)
    s.p.wait_for_function("!document.body.classList.contains('poster')", timeout=5000)


def main():
    failed = 0
    with sync_playwright() as pw:
        args = ["--use-angle=d3d11", "--enable-gpu"] if ENGINE == "chromium" and sys.platform == "win32" else []
        browser = getattr(pw, ENGINE).launch(args=args)
        for fn in FLOWS:
            s = Site(browser)
            try:
                fn(s)
                assert not s.errors, f"page errors {s.errors[:3]}"
                print("ok  ", fn.__name__, flush=True)
            except Exception as e:
                failed += 1
                print("FAIL", fn.__name__, "-", str(e).split("\n")[0][:300], flush=True)
            s.ctx.close()
        browser.close()
    print(f"{ENGINE}: {len(FLOWS) - failed} of {len(FLOWS)} flows pass")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
