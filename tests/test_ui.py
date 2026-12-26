"""The user interface in a real browser, against a fake Home Assistant (needs aiohttp, playwright and Chromium; skipped without)."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "home_ghosts", "app")]
import main as app_module  # noqa: E402
from aiohttp.test_utils import TestServer  # noqa: E402
from fake_ha import FakeHA  # noqa: E402
from model import normalize  # noqa: E402
from test_app import PORT, ROOMS, until  # noqa: E402

try:
    from playwright.async_api import async_playwright
except ImportError:
    async_playwright = None
CHROMIUM = next((p for p in (os.environ.get("CHROMIUM"), "/usr/bin/chromium", "/usr/bin/chromium-browser") if p and os.path.exists(p)), None)
WEEK = [0, 1, 2, 3, 4, 5, 6]


@unittest.skipUnless(async_playwright, "playwright is not installed")
class BrowserTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ha = FakeHA()
        self.runner = await self.ha.start(PORT)
        self.app = app_module.App(self.dir.name, f"http://127.0.0.1:{PORT}/api/websocket", "x", dev=True)
        self.tasks = [asyncio.create_task(self.app.ha.run()), asyncio.create_task(self.app.loop())]
        self.server = TestServer(self.app.web_app())
        await self.server.start_server()
        self.url = str(self.server.make_url("/"))
        await until(lambda: self.app.helper)
        self.app.set_config(normalize(self.setup_config()))
        self.playwright = await async_playwright().start()
        # With this switch time fields ask in the language in their attribute "lang": 24 hours, or AM and PM. Without it only the installed language of the browser counts.
        self.browser = await self.playwright.chromium.launch(executable_path=CHROMIUM, args=["--no-sandbox", "--enable-blink-features=LangAttributeAwareFormControlUI"])
        self.errors = []

    async def asyncTearDown(self):
        await self.browser.close()
        await self.playwright.stop()
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        await self.server.close()
        await self.runner.cleanup()
        self.assertEqual(self.errors, [])

    @staticmethod
    def setup_config():
        config = json.loads(json.dumps(ROOMS))
        config["rooms"][0].update(covers=["cover.wohnzimmer"], speaker="media_player.wohnzimmer", music=[{"name": "Jazz", "type": "music", "id": "pl/2"}])
        config["rooms"].append({"id": "d", "type": "door"})
        config["links"].append({"a": "a", "b": "d"})
        config["persons"][0].update(out=True, out_days=WEEK, out_from=["08:00"] * 7, out_to=["17:00"] * 7)
        config["rules"] = {"window": {"days": WEEK, "from": ["16:30"] * 7, "to": ["23:30"] * 7}, "shutter_from": {"from": ["15:00"] * 7}}
        return config

    async def open(self, language="de", edit=True):
        page = await (await self.browser.new_context(viewport={"width": 1400, "height": 950})).new_page()
        await page.add_init_script("""const create = document.createElement.bind(document);
            document.createElement = (tag, ...more) => { const node = create(tag, ...more); if (tag === "input") node.lang = "%s"; return node; };""" % language)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        await page.goto(self.url)
        await self.loaded(page, edit)
        return page

    @staticmethod
    async def loaded(frame, edit=True):
        await frame.wait_for_function("typeof C !== 'undefined' && C && live")
        if edit:
            await frame.locator("#edit").click()

    async def show(self, page, tab):
        await page.evaluate("t => { tab = t; renderPanel(); document.querySelectorAll('details').forEach(d => d.open = true); }", tab)
        await page.wait_for_timeout(100)

    async def type(self, page, field, keys):
        """Like somebody at a keyboard: click on the hours, then type."""
        await field.scroll_into_view_if_needed()
        box = await field.bounding_box()
        await page.mouse.click(box["x"] + 10, box["y"] + box["height"] / 2)
        for key in keys:
            await page.keyboard.press(key, delay=20)
            await page.wait_for_timeout(100)

    async def test_typing_times_into_the_tables(self):
        page = await self.open()
        for tab, table, column, value in (("persons", 0, 0, lambda c: c["persons"][0]["wake"]), ("persons", 0, 1, lambda c: c["persons"][0]["sleep"]),
                                          ("persons", 1, 0, lambda c: c["persons"][0]["out_from"]), ("persons", 1, 1, lambda c: c["persons"][0]["out_to"]),
                                          ("settings", 0, 0, lambda c: c["rules"]["window"]["from"]), ("settings", 0, 1, lambda c: c["rules"]["window"]["to"]),
                                          ("settings", 1, 0, lambda c: c["rules"]["shutter_from"]["from"])):
            for row, keys, result in ((1, "0730", "07:30"), (7, "2215", "22:15"), (0, "1845", "18:45")):
                with self.subTest(tab=tab, table=table, column=column, row=row):
                    await self.show(page, tab)
                    tables = page.locator("table.days")
                    cell = tables.nth(table).locator("tbody tr").nth(row).locator("input[type=time]").nth(column)
                    await self.type(page, cell, keys)
                    self.assertEqual(await cell.input_value(), result)
                    days = WEEK if row == 0 else [row - 1]
                    await until(lambda: all(value(self.app.config)[d] == result for d in days), 4)
                    shown = [await i.input_value() for i in await tables.nth(table).locator("tbody tr").locator("input[type=time]").all()]
                    now, columns = value(self.app.config), len(shown) // 8
                    self.assertEqual([shown[8 * 0 + column], *shown[columns + column::columns]], [now[0] if len(set(now)) == 1 else "", *now])

    async def test_typing_times_with_am_and_pm(self):
        page = await self.open("en")
        await self.show(page, "persons")
        cell = page.locator("table.days").first.locator("tbody tr").nth(1).locator("input[type=time]")
        for i, keys, result in ((0, "0730A", "07:30"), (1, "1015P", "22:15")):
            await self.type(page, cell.nth(i), keys)
            self.assertEqual(await cell.nth(i).input_value(), result)
        await until(lambda: (self.app.config["persons"][0]["wake"][0], self.app.config["persons"][0]["sleep"][0]) == ("07:30", "22:15"), 4)

    async def test_typing_times_into_single_fields(self):
        page = await self.open()
        await self.show(page, "settings")
        field = page.locator("#content input[type=time]:not(table input)").first
        await self.type(page, field, "0730")
        await until(lambda: "07:30" in (self.app.config["settings"]["music_quiet_from"], self.app.config["settings"]["music_quiet_to"]), 4)

    async def test_typing_the_time_of_a_point_of_a_curve(self):
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0]["days"]["curve"] = [[[0, 10], [5, 20], [7, 60], [12, 40], [24, 10]]] * 7
        self.app.set_config(normalize(config))
        page = await self.open()
        await page.evaluate("selected = 'a'; tab = 'room'; renderPanel(); document.querySelectorAll('details').forEach(d => d.open = true)")
        point = page.locator(".chart .handle").nth(2)
        curve = lambda: self.app.config["rooms"][0]["days"]["curve"][0]
        count = await page.locator(".chart .handle").count()
        field = page.locator(".pointbar input[type=time]")
        for keys, leave in (("0730", ["Enter"]), ("0815", ["Tab", "Tab"])):
            await point.focus()
            await page.keyboard.press("Enter")
            await self.type(page, field, keys)
            self.assertEqual(await field.input_value(), f"{keys[:2]}:{keys[2:]}")
            for key in leave:                      # the first Tab goes to the little clock
                await page.keyboard.press(key)
            await until(lambda: [p[0] for p in curve()][2:3] == [int(keys[:2]) + int(keys[2:]) / 60], 4)
        self.assertEqual(len(curve()), count)

    async def test_labels_of_the_charts_fit(self):
        for font in ("system-ui, sans-serif", "monospace", "'DejaVu Sans', Verdana, sans-serif"):
            page = await self.open()
            await page.add_style_tag(content=f"body {{ font-family: {font}; }}")
            for language in ("de", "en", "fr", "es", "it", "nl"):
                with self.subTest(font=font, language=language):
                    await page.evaluate("l => useLanguage(l)", language)
                    await page.evaluate("selected = 'a'; tab = 'room'; renderPanel(); document.querySelectorAll('details').forEach(d => d.open = true)")
                    for i in range(2):                                 # frequency and stay
                        chart = page.locator("svg.chart").first
                        labels = await chart.locator("text").evaluate_all("all => all.map(l => [l.textContent, l.getBBox().x, l.getBBox().x + l.getBBox().width])")
                        self.assertEqual([l for l in labels if l[1] < 0 or l[2] > 340], [])
                        left = [l[2] for l in labels[:5]]
                        curve = await chart.locator("path.curve").evaluate("c => c.getBBox().x")
                        self.assertLess(max(left), curve)
                        await page.evaluate("i => { picked.key = i ? 'curve' : 'stay'; renderPanel(); document.querySelectorAll('details').forEach(d => d.open = true); }", i)
            await page.close()

    async def test_tab_to_a_room_outside_the_visible_part(self):
        config = json.loads(json.dumps(self.app.config))
        config["rooms"][0].update(x=0, y=0)
        config["rooms"][1].update(x=3000, y=2000)
        config["rooms"][2].update(x=100, y=300)
        self.app.set_config(normalize(config))
        page = await self.open()
        await page.evaluate("view = { x: 40, y: 40, k: 1 }; applyView(); roomNode('a').focus()")
        place = lambda: page.evaluate("""() => { const c = $("canvas"), a = c.getBoundingClientRect(), b = document.activeElement.getBoundingClientRect();
            return [document.activeElement.dataset.id, c.scrollLeft, c.scrollTop, Math.round(b.left - a.left - c.clientLeft - document.activeElement.offsetLeft * view.k - view.x),
                    Math.round(b.top - a.top - c.clientTop - document.activeElement.offsetTop * view.k - view.y), b.left > a.left - 1 && b.right < a.right + 1 && b.top > a.top - 1 && b.bottom < a.bottom + 1]; }""")
        self.assertEqual(await place(), ["a", 0, 0, 0, 0, True])
        await page.keyboard.press("Tab")
        await page.wait_for_timeout(200)
        self.assertEqual(await place(), ["b", 0, 0, 0, 0, True])
        await page.evaluate("zoom(1.25)")                              # around the middle, so it stays where it is
        self.assertEqual((await place())[1:5], [0, 0, 0, 0])

    async def test_conditions_show_what_entities_say_now(self):
        await self.ha.set("sensor.lux", "100")
        self.ha.states["sensor.lux"]["attributes"]["unit_of_measurement"] = "lx"
        await self.ha.set("sensor.lux", "100")
        config = json.loads(json.dumps(self.app.config))
        config["follow"] = {"on": False, "rule": {"type": "and", "items": [{"entity": "light.vitrine", "op": "is", "value": "on"}, {"type": "or", "items": [{"entity": "sensor.late", "op": "is", "value": "on"}]}]}}
        config["rules"]["darkness"] = {"entity": "sensor.lux", "op": "below", "value": "50"}
        self.app.set_config(normalize(config))
        page = await self.open()
        await self.show(page, "settings")
        hints = lambda: page.locator(".condition .rule-head .hint").all_text_contents()
        await page.wait_for_function("allEntities")
        await page.wait_for_timeout(300)
        self.assertEqual(sorted(await hints()), ["light.vitrine · jetzt: aus", "sensor.late (nicht verfügbar)", "sensor.lux · jetzt: 100 lx"])
        value = page.locator(".condition select").nth(1)
        await value.focus()
        for entity, state in (("light.vitrine", "on"), ("sensor.lux", "7"), ("sensor.late", "on")):
            await self.ha.set(entity, state)
        await page.wait_for_timeout(1500)
        self.assertEqual(sorted(await hints()), ["light.vitrine · jetzt: an", "sensor.late · jetzt: an", "sensor.lux · jetzt: 7 lx"])
        self.assertTrue(await value.evaluate("s => s === document.activeElement"))       # nothing is drawn again under the fingers

    async def test_new_entities_can_be_chosen(self):
        page = await self.open()
        await self.show(page, "settings")
        await page.wait_for_function("allEntities")
        await self.ha.set("input_boolean.brand_new", "off")
        await page.evaluate("Date.now = (now => () => now() + 11000)(Date.now)")         # some time later
        await page.locator(".follow .chips button").first.click()
        await page.locator("#entity-search").fill("brand")
        await page.locator(".entity-hits button", has_text="input_boolean.brand_new").click(timeout=3000)
        await until(lambda: [i["entity"] for i in self.app.config["follow"]["rule"]["items"]] == ["input_boolean.brand_new"], 4)

    async def test_role_of_a_lamp_that_has_just_been_taken_over(self):
        page = await self.open()
        await page.evaluate("importAreas([{ id: 'x', name: 'Office', lamps: [{ entity_id: 'light.schreibtisch' }] }])")
        lamp = await page.evaluate("selected = C.rooms.at(-1).id; tab = 'room'; renderPanel(); ({ ...C.rooms.at(-1).lamps[0] })")
        await until(lambda: self.app.config["rooms"][-1]["lamps"], 4)
        self.assertEqual(self.app.config["rooms"][-1]["lamps"], [lamp])                     # the server had nothing to add
        role = page.locator("select[aria-label^='Schreibtisch']").first
        await role.select_option("ambient")
        self.assertEqual(await page.locator(".lamp input[type=time]").input_value(), "23:00")

    async def test_range_of_brightness(self):
        self.ha.states["light.stehlampe"]["attributes"]["supported_color_modes"] = ["brightness"]
        await self.ha.set("light.stehlampe", "off")
        page = await self.open()
        await page.evaluate("selected = 'a'; tab = 'room'; renderPanel()")
        rows = page.locator(".lamp .dim")
        self.assertEqual([await r.is_visible() for r in await rows.all()].count(True), 1)               # not for the others
        row = rows.locator("visible=true")
        lamp = lambda: next(l for r in self.app.config["rooms"] for l in r["lamps"] if l["entity_id"] == "light.stehlampe")
        self.assertEqual(await row.locator("input[type=range]").count(), 0)
        await row.locator("input[type=checkbox]").check()
        await until(lambda: lamp()["dim"] == {"from": 40, "to": 70}, 4)
        ends, said, slider = row.locator("input[type=range]"), row.locator("output"), row.locator(".range")

        async def drag(start, end):
            """With the mouse, from one percentage to another."""
            await slider.scroll_into_view_if_needed()
            box = await slider.bounding_box()
            x, y = lambda n: box["x"] + 11 + (box["width"] - 22) * (n - 1) / 99, box["y"] + box["height"] / 2
            await page.mouse.move(x(start), y)
            await page.mouse.down()
            await page.mouse.move(x((start + end) / 2), y, steps=4)
            await page.mouse.move(x(end), y, steps=4)
            await page.mouse.up()
            low, high = (int(n) for n in (await ends.evaluate_all("list => list.map(x => x.value).join()")).split(","))
            await until(lambda: lamp()["dim"] == {"from": low, "to": high}, 4)
            return low, high

        def near(got, wanted):
            self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(got, wanted)), (got, wanted))
        near(await drag(40, 20), (20, 70))
        near(await drag(70, 90), (20, 90))
        near(await drag(20, 95), (90, 95))                                                               # past the other one
        self.assertRegex(await said.text_content(), r"^(8|9)\d–9\d %$")
        for both, to in ((100, 60), (1, 30), (60, 40), (60, 80)):                                        # on top of each other: any way out
            for end in (ends.first, ends.last, ends.first):
                await end.fill(str(both))
            await until(lambda: lamp()["dim"] == {"from": both, "to": both}, 4)
            self.assertEqual(await said.text_content(), f"{both} %")
            near(await drag(both, to), sorted((both, to)))
        near(await drag(10, 10), (10, 80))                                                               # a click next to them
        await ends.first.focus()
        for _ in range(75):                                                                              # with the keyboard, past the other one as well
            await page.keyboard.press("ArrowRight")
        low, high = [int(await e.input_value()) for e in await ends.all()]
        near((low, high), (80, 85))
        self.assertEqual(await ends.last.get_attribute("aria-label"), f"Stehlampe: höchstens {high} %")
        await until(lambda: lamp()["dim"] == {"from": low, "to": high}, 4)
        usual = await row.locator(".hint").text_content()
        await page.locator("select[aria-label^='Stehlampe']").first.select_option("tv")
        self.assertNotEqual(await row.locator(".hint").text_content(), usual)
        await row.locator("input[type=checkbox]").uncheck()
        await until(lambda: lamp()["dim"] is None and lamp()["role"] == "tv", 4)
        self.assertEqual(await row.locator("input[type=range]").count(), 0)

    @mock.patch("brightness.EVERY", 0)
    async def test_learned_ranges_of_brightness(self):
        page = await self.open()
        said = await page.evaluate("""() => {
            const flat = { before: 50, after: 60 };
            learnInfo = { result: { days: 20, from: 1.79e9, to: 1.7917e9, tracked: [], timed: [], always_on: [], never_on: [], unseen: [], skipped: {}, compare: { score: flat, rooms: {} },
                dim_since: "2026-03-05", dim_unknown: ["light.flur"],
                proposal: { persons: {}, forget: {}, lamps: {}, settings: {}, dim: { "light.stehlampe": { from: 35, to: 60 }, "light.kallax": null } } } };
            const box = document.createElement("div"); box.append(...learnResult()); return box.textContent; }""")
        for text in ("Stehlampe 35–60 %, Kallax ungedimmt", "Noch zu wenig über die Helligkeit bekannt: Flur vorne", "Lerne nach zwei bis vier Wochen", "5. März"):
            self.assertIn(text, said.replace("5. Mär ", "5. März ").replace("5. Mär.", "5. März"))
        # What has been written down can be deleted.
        self.ha.states["light.stehlampe"]["attributes"].update(supported_color_modes=["brightness"], brightness=100)
        await self.ha.set("light.stehlampe", "on")
        await until(lambda: self.app.brightness.about(), 5)
        await page.evaluate("openLearn()")
        record = page.locator(".learn-record")
        await record.wait_for()
        self.assertIn("Lampen: 1 · 1 KB", await record.text_content())
        await self.ha.set("light.stehlampe", "off")
        await until(lambda: not self.app.brightness.shining, 5)
        page.once("dialog", lambda d: asyncio.ensure_future(d.dismiss()))
        await record.locator("button").click()
        self.assertTrue(self.app.brightness.about())
        page.once("dialog", lambda d: asyncio.ensure_future(d.accept()))
        await record.locator("button").click()
        await record.wait_for(state="detached")
        self.assertIsNone(self.app.brightness.about())

    async def rename(self, page, name):
        await page.evaluate("name => { C.rooms[0].name = name; changed(); }", name)

    async def test_saves_again_after_a_conflict_that_could_not_be_solved(self):
        """Changed elsewhere, and just then the server is away."""
        page, away = await self.open(), []

        async def bootstrap(route):
            await (route.abort() if away else route.continue_())
        await page.route("**/api/bootstrap", bootstrap)
        away.append(1)
        await page.evaluate("D.rev = -1")                              # what comes from the server counts, not what is here
        await self.rename(page, "Lost")
        await until(lambda: self.app.config["rooms"][0]["name"] != "Lost")
        await page.wait_for_timeout(1500)
        self.assertTrue(await page.evaluate("dirty && !saving"))
        self.assertTrue(await page.evaluate("$('toast').textContent"))
        away.clear()
        await page.wait_for_function("!dirty && D.rev > 0", timeout=9000)
        await self.rename(page, "Kept")
        await until(lambda: self.app.config["rooms"][0]["name"] == "Kept", 4)

    FLIP = "(box => { box.checked = !box.checked; box.dispatchEvent(new Event('change')); })"
    ACTIONS = {"switch": ("$('enabled').checked = true; $('enabled').onchange({ target: $('enabled') })", "$('enabled').checked = false; $('enabled').onchange({ target: $('enabled') })",
                          FLIP + "(moduleSwitches()[3].querySelector('input'))", FLIP + "(zoneCard(C.zones[0]).querySelector('#zone-z'))"),
               "preview": ("preview('start')", "preview('stop')"), "check": ("startCheck(null)",), "lamp_switch": ("""(async () => {
                   const row = enabledRow({}, C.rooms[0].lamps[0], () => {}); row.querySelector('button').click();
                   const pick = row.querySelector('select'); pick.value = '+new'; pick.dispatchEvent(new Event('change')); })()""",),
               "music/test": ("tryMusic(C.rooms[0], C.rooms[0].music[0])",), "notify_test": ("problemSettings()[2].querySelector('button').click()",),
               "automations": ("loadAutomations()",), "learn": ("openLearn()",), "learn/apply": ("learnWrite('learn/apply', {}, 'learn_done')",)}

    async def acts(self, page):
        """Records what the app had stored when a request came that depends on it. The requests themselves do nothing."""
        seen = []

        async def answer(route):
            path = route.request.url.split("/api/")[1]
            if path not in self.ACTIONS:
                return await route.fallback()
            seen.append((path, self.app.config["rooms"][0]["name"], (route.request.post_data_json or {}).get("on")))
            await route.fulfill(status=200, json={"entity": "input_boolean.x", "automations": [], "recommended": 60, "state": "idle"})
        await page.route("**/api/**", answer)
        page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        return seen

    async def test_acts_on_the_last_change(self):
        config = json.loads(json.dumps(self.app.config))
        config["zones"] = [{"id": "z", "name": "Upstairs"}]
        self.app.set_config(normalize(config))
        page, number = await self.open(), 0
        seen = await self.acts(page)

        async def slowly(route):
            await asyncio.sleep(0.7)
            await route.continue_()
        await page.route("**/api/config", slowly)
        for path, codes in self.ACTIONS.items():
            for code in codes:
                with self.subTest(code=code[:60]):
                    number += 1
                    seen.clear()
                    await page.evaluate("n => { C.rooms[0].name = 'Old ' + n; changed(); save(); C.rooms[0].name = 'New ' + n; changed(); }", number)
                    await page.evaluate(f"{code}, null")
                    await until(lambda: [s for s in seen if s[0] == path], 6)
                    stop = "checked = false" in code or "stop" in code
                    if not stop:                                       # that must not wait for anything
                        self.assertEqual(seen[0][1], f"New {number}")
                    await page.wait_for_function("!dirty && !saving")
                    await page.evaluate("$('learn').close()")

    async def test_switching_works_even_if_nothing_can_be_saved(self):
        page, tries = await self.open(), []
        seen = await self.acts(page)

        async def refuse(route):
            tries.append(1)
            await route.fulfill(status=500, body="no space left")
        await page.route("**/api/config", refuse)
        for code, on in ((self.ACTIONS["switch"][0], True), (self.ACTIONS["switch"][1], False), (self.ACTIONS["switch"][2], True), ("preview('stop')", None)):
            await self.rename(page, "Unsaved")
            await page.evaluate(f"{code}, null")
            await until(lambda: seen, 4)
            self.assertIn(seen.pop()[2], (on, None))
        tries.clear()
        await page.evaluate("startCheck(null)")                        # would check lamps that are not meant any more
        await page.wait_for_timeout(500)
        self.assertEqual((seen, len(tries)), ([], 1))
        self.assertTrue(await page.evaluate("$('toast').textContent"))

    async def test_goes_on_editing_while_the_page_loads_again(self):
        page = await self.open()

        async def slowly(route):
            answer = await route.fetch()
            await asyncio.sleep(1)
            await route.fulfill(response=answer)
        await page.route("**/api/bootstrap", slowly)
        for elsewhere in (False, True):
            if elsewhere:                                              # another browser was faster: its change must not be lost
                config = json.loads(json.dumps(self.app.config))
                config["rooms"][1]["name"] = "Elsewhere"
                self.app.set_config(normalize(config))
            else:
                await page.evaluate("load(), null")
            await page.wait_for_function("loading")
            await page.wait_for_timeout(200)
            await self.rename(page, f"Typed {elsewhere}")
            await page.wait_for_function("!loading")
            if elsewhere:
                await page.wait_for_function("C.rooms[1].name === 'Elsewhere' && !dirty && !saving", timeout=9000)
                self.assertTrue(await page.evaluate("$('toast').textContent"))
            else:
                self.assertEqual(await page.evaluate("C.rooms[0].name"), "Typed False")
                await until(lambda: self.app.config["rooms"][0]["name"] == "Typed False", 4)
        self.assertEqual([r["name"] for r in self.app.config["rooms"]][1], "Elsewhere")

    async def test_leaving_the_page_right_after_a_change(self):
        """Home Assistant removes the frame of the app without asking."""
        for busy in (False, True):
            with self.subTest(busy=busy):
                page = await (await self.browser.new_context()).new_page()
                await page.goto(self.url + "health")                   # same origin, like Home Assistant
                await page.evaluate("url => { const f = document.createElement('iframe'); f.src = url; f.id = 'app'; f.width = 1300; f.height = 900; document.body.append(f); }", self.url)
                frame = await (await page.query_selector("#app")).content_frame()
                await self.loaded(frame)
                await frame.wait_for_timeout(300)
                if busy:                                               # a change is just being saved
                    await frame.evaluate("C.rooms[1].name = 'First'; changed(); clearTimeout(saveTimer); save(), null")
                await self.rename(frame, f"Last {busy}")
                await page.evaluate("document.getElementById('app').remove()")
                await until(lambda: self.app.config["rooms"][0]["name"] == f"Last {busy}", 3)
                await page.close()

    async def test_nothing_can_be_changed_without_edit(self):
        config = json.loads(json.dumps(self.app.config))
        for r, x in zip(config["rooms"], (0, 240, 480)):
            r["x"] = x
        config["rooms"] += [{"id": "s0", "type": "stairs", "x": 0, "y": 200, "floor": 0}, {"id": "s1", "type": "stairs", "x": 900, "y": 100, "floor": 1}]
        config["links"].append({"a": "a", "b": "s0"})
        self.app.set_config(normalize(config))
        page = await self.open(edit=False)
        rev, before = self.app.rev, json.dumps(self.app.config)
        shown = lambda selector: page.locator(selector).evaluate_all("all => all.filter(e => e.checkVisibility()).map(e => e.id || e.className || e.tagName)")
        self.assertEqual(await shown("#toolbar button"), ["edit", "meddle", "zoom-out", "zoom-fit", "zoom-in"])
        self.assertEqual(await shown("nav, #preview-bar, .grip, #content input, #content button, #content select, [role=button]"), [])
        self.assertEqual(await page.evaluate("getComputedStyle($('canvas')).backgroundImage"), "none")
        self.assertEqual(await page.locator("#notes").text_content(), "")                  # what is missing in the setup only matters while editing
        for selector in (".room[data-id=a]", ".floor-title >> nth=0"):
            box, view = await page.locator(selector).bounding_box(), await page.evaluate("[view.x, view.y]")
            await page.mouse.click(box["x"] + 30, box["y"] + 10)
            for key in ("Delete", "Backspace", "ArrowRight", "Enter", "Control+z"):
                await page.keyboard.press(key)
            for x, y in ((30, 10), (box["width"] - 4, box["height"] - 4)):                 # in the middle it would move, in the corner it would grow
                await page.mouse.move(box["x"] + x, box["y"] + y)
                await page.mouse.down()
                await page.mouse.move(box["x"] + x + 50, box["y"] + y + 25, steps=4)
                await page.mouse.up()
                box["x"] += 50
                box["y"] += 25
            for now, old, by in zip(await page.evaluate("[view.x, view.y]"), view, (100, 50)):
                self.assertAlmostEqual(now, old + by, 1)
        link = await page.locator(".links line.hit").first.evaluate("l => { const b = l.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }")
        await page.mouse.click(*link)
        self.assertEqual(await page.locator(".links .del, .room.selected").count(), 0)
        await page.wait_for_timeout(700)
        self.assertEqual((self.app.rev, json.dumps(self.app.config)), (rev, before))
        await page.click("#edit")
        self.assertGreater(len(await shown("nav button, .grip, #add-room, #pv-toggle")), 8)
        self.assertNotEqual(await page.evaluate("getComputedStyle($('canvas')).backgroundImage"), "none")
        await page.click("#zoom-fit")
        await page.locator(".room[data-id=a]").click()
        self.assertTrue(await shown("#content input"))
        await page.click("#edit")
        self.assertEqual(await shown("nav, #content input, .room.selected"), [])

    async def test_special_days(self):
        page = await self.open()
        await self.show(page, "settings")
        today = date.fromisoformat(await page.evaluate("dateAt()"))
        day = lambda n: (today + timedelta(days=n)).isoformat()
        rows, other = page.locator(".special-day"), lambda n: ((today + timedelta(days=n)).weekday() + 2) % 7
        self.assertEqual(await rows.count(), 14)
        self.assertTrue((await rows.first.inner_text()).startswith("heute ·"))
        for n in (0, 1, 13):
            self.assertEqual(await rows.nth(n).locator("option").count(), 7)                # as usual, and the six others
            await rows.nth(n).locator("select").select_option(str(other(n)))
        await until(lambda: self.app.config["day_as"] == {day(n): other(n) for n in (0, 1, 13)}, 4)
        await rows.nth(1).locator("select").select_option("")
        length = page.locator(".field", has_text="Tage in der Liste").locator("input")
        await length.fill("3")
        await length.press("Tab")
        self.assertEqual(await rows.count(), 4)                                             # the one that is set stays visible
        await until(lambda: (self.app.config["day_as"], self.app.config["settings"]["days_ahead"]) == ({day(n): other(n) for n in (0, 13)}, 3), 4)
        await page.click("#edit")
        names = "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag".split()
        self.assertEqual(await page.locator("#day-hint").inner_text(), f"Heute wie {names[other(0)]}")
        await page.evaluate("C.day_as = {}; liveDays()")
        self.assertFalse(await page.locator("#day-hint").is_visible())

    async def test_what_is_shown_without_edit(self):
        config = json.loads(json.dumps(self.app.config))                                   # somebody at home with light on, whatever the time
        config["persons"][0]["out"] = False
        config["rules"] = {}
        self.app.set_config(normalize(config))
        page = await self.open(edit=False)
        text = lambda: page.locator("#content").inner_text()
        self.assertIn("Noch ist nichts passiert.", await text())
        self.assertNotIn("Personen", await text())                                         # nobody is there while the simulation is off
        await page.click(".switch:has(#enabled)")                                          # the switch itself is no setting
        await until(lambda: self.app.main.on and self.app.engine)
        self.app.engine.people["p"].until = 0                                              # comes in now instead of at a random time within a minute
        await page.wait_for_function("$('now').innerText.includes('Personen') && live.on.length > 0")
        person, lamps = self.app.config["persons"][0]["name"], await page.evaluate("live.on.map(lampName)")
        self.assertIn(f"{person} geht weiter in", await text())
        said = await text()
        self.assertTrue(any(lamp.split()[0] in said for lamp in lamps), (lamps, said))
        self.assertGreater(await page.locator("#log time").count(), 0)
        await page.click("#edit")
        await page.click("#pv-toggle")
        await page.wait_for_function("live.preview")
        await page.click("#edit")
        self.assertTrue(await page.locator("#pv-toggle").is_visible())                     # a preview is not what is going on, so it says so and can be stopped
        self.assertEqual(await page.locator("#preview-bar label:visible").count(), 0)
        await page.click("#pv-toggle")
        await page.wait_for_function("!live.preview")
        self.assertFalse(await page.locator("#preview-bar").is_visible())

    async def test_teasing_the_ghosts(self):
        config = json.loads(json.dumps(self.app.config))
        config["settings"].update(music_percent=0, music_quiet_from="00:00", music_quiet_to="00:00", forget_minutes=600)
        config["rooms"][0]["music"].append({"name": "Radio", "type": "music", "id": "radio/1"})
        config["rooms"][0]["lamps"].append({"entity_id": "light.vitrine", "chance": 0})
        for r, x in zip(config["rooms"], (0, 240, 480)):
            r["x"] = x
        self.app.set_config(normalize(config))
        page = await self.open(edit=False)
        rev, content = self.app.rev, lambda: page.locator("#content").inner_text()
        await page.click("#meddle")
        self.assertIn("Dafür muss die Simulation", await page.locator("#toast").inner_text())
        self.assertFalse(await page.evaluate("meddling"))
        await page.click(".switch:has(#enabled)")
        await until(lambda: self.app.main.on and self.app.engine)
        for part in ("shutters", "music"):
            await until(lambda: getattr(self.app, part).helper)
            await self.app.shutters.switch(True) if part == "shutters" else await self.app.music.switch(True)
        await page.wait_for_function("live.meddle?.shutters && live.meddle.music")
        await page.click("#meddle")
        self.assertIn("Tippe einen Raum an", await content())
        room = page.locator(".room[data-id=a]")
        box, view = await room.bounding_box(), await page.evaluate("[view.x, C.rooms[0].x]")
        await page.mouse.move(box["x"] + 40, box["y"] + 12)                               # pulling moves the plan, not the room
        await page.mouse.down()
        await page.mouse.move(box["x"] + 90, box["y"] + 12, steps=4)
        await page.mouse.up()
        now = await page.evaluate("[view.x, C.rooms[0].x, selected]")
        self.assertAlmostEqual(now[0], view[0] + 50, 1)
        self.assertEqual(now[1:], [view[1], None])
        await room.click(position={"x": 40, "y": 12})
        await page.wait_for_selector("#meddle-who:text-matches('Schuld|vergessen')")
        lamp = page.locator("[data-lamp='light.vitrine']")
        await page.click(".switch:has([data-lamp='light.vitrine'])")
        await until(lambda: self.ha.states["light.vitrine"]["state"] == "on")
        await page.wait_for_function("live.on.includes('light.vitrine')")
        self.assertTrue(await lamp.is_checked())
        self.assertIn("Vitrine an", await content())                                       # in the log
        await self.ha.set("light.vitrine", "off")                                          # somebody else: the page follows
        await page.wait_for_function("!document.querySelector('[data-lamp=\"light.vitrine\"]').checked")
        cover = page.locator("[data-cover='cover.wohnzimmer']")
        await cover.locator("button", has_text="Zu").click()
        await until(lambda: self.ha.states["cover.wohnzimmer"]["state"] == "closed")
        await page.wait_for_function("document.querySelector('[data-cover] input').value === '100'")
        slider = cover.locator("input[type=range]")
        await slider.focus()
        for _ in range(8):
            await page.keyboard.press("ArrowLeft")
        await until(lambda: self.ha.states["cover.wohnzimmer"]["attributes"]["current_position"] == 40)
        await page.wait_for_function("live.closed['cover.wohnzimmer'] === 60")
        self.assertIn("60 % geschlossen", await cover.inner_text())
        self.assertFalse(await page.locator("#meddle-loud").is_visible())
        await page.click("[data-source=Radio]")
        await until(lambda: self.app.live()["music"]["playing"] == {"a": "Radio"})
        await page.wait_for_function("document.querySelector('[data-source=Radio]').getAttribute('aria-pressed') === 'true' && $('meddle-volume').checkVisibility()")
        await page.locator("#meddle-volume").evaluate("v => { v.value = 55; v.oninput(); v.onchange(); }")
        await until(lambda: self.ha.states["media_player.wohnzimmer"]["attributes"]["volume_level"] == 0.55)
        await page.click("[data-source='']")
        await until(lambda: not self.app.live()["music"]["playing"])
        await page.wait_for_function("document.querySelector('[data-source=\"\"]').disabled")
        self.assertEqual(self.app.rev, rev)                                                # nothing of the setup has changed
        # The simulation ends: nothing is possible any more, and "Edit" ends the mode.
        await page.click(".switch:has(#enabled)")
        await page.wait_for_function("!live.meddle && $('content').innerText.includes('Dafür muss die Simulation')")
        self.assertEqual(await page.locator("[data-lamp]").count(), 0)
        await page.click("#edit")
        self.assertEqual((await page.evaluate("[editing, meddling]"), await page.locator("#meddle").is_visible()), ([True, False], False))
        # In the preview nothing real happens.
        await page.click("#pv-toggle")
        await page.wait_for_function("live.preview && live.meddle")
        await page.click("#edit")
        await page.click("#meddle")
        await page.locator(".room[data-id=a]").focus()
        await page.keyboard.press("Enter")
        await page.wait_for_selector("[data-lamp='light.vitrine']", state="attached")
        self.ha.calls.clear()
        await page.click(".switch:has([data-lamp='light.vitrine'])")
        await page.wait_for_function("live.on.includes('light.vitrine')")
        self.assertEqual(self.ha.calls, [])
        await page.click("#meddle")
        self.assertEqual((await page.evaluate("[meddling, selected]"), await page.locator(".room[role=button]").count()), ([False, None], 0))

    async def test_done_keeps_what_was_just_typed(self):
        page = await self.open()
        await self.show(page, "persons")
        await page.locator("#content input[type=number]").first.fill("44")
        await page.click("#edit")
        self.assertFalse(await page.evaluate("editing"))
        await until(lambda: self.app.config["persons"][0]["out_percent"] == [44] * 7, 3)

    async def test_a_long_name_does_not_widen_the_page(self):
        config = json.loads(json.dumps(self.app.config))
        config["rooms"].append({"id": "x", "type": "other", "name": "Abstellkammer" * 4})          # a hint names it, as nothing leads there
        config["zones"] = [{"id": i, "name": i + "z" * 59} for i in "vw"]
        for item in (*config["rooms"][:3], *config["persons"]):
            item["name"] = "Abstellkammer" * 4
        self.app.set_config(normalize(config))
        await self.ha.set("input_boolean.home_ghosts", "on")                                       # so that names are in the log
        await until(lambda: self.app.engine)
        for p in self.app.engine.people.values():
            p.until = 0
        await until(lambda: self.app.engine.log)
        page = await self.open()
        await page.set_viewport_size({"width": 360, "height": 740})
        self.assertIn("Abstellkammer" * 4, await page.locator("#notes").text_content())
        for tab in ("room", "types", "persons", "settings", "log", None):
            await page.evaluate("t => { selected = 'x'; if (t) { tab = t; renderPanel(); renderLive(); } else setEditing(false); }", tab)
            await page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
            self.assertEqual(await page.evaluate("[document.documentElement.scrollWidth, $('content').scrollWidth - $('content').clientWidth]"), [360, 0], tab)

    async def test_an_empty_plan_starts_with_editing(self):
        self.app.set_config(normalize({}))
        page = await self.open(edit=False)
        self.assertTrue(await page.locator("#add-room").is_visible())
        self.assertEqual(await page.locator("#edit").text_content(), "Fertig")

    async def test_time_fields_stay_in_their_cells_on_an_iphone(self):
        """WebKit on iOS adds padding and border to the width of time and date fields, unless they have no appearance of their own. Chromium has to imitate that."""
        config = json.loads(json.dumps(self.app.config))
        config["persons"][0]["wake"] = ["07:15"] * 5 + ["08:40"] * 2
        self.app.set_config(normalize(config))
        page = await (await self.browser.new_context(viewport={"width": 390, "height": 800}, is_mobile=True, has_touch=True)).new_page()

        async def style(route):
            answer = await route.fetch()
            await route.fulfill(response=answer, body=(await answer.text()).replace("@supports (-webkit-touch-callout: none)", "@supports (display: block)"))
        await page.route("**/style.css", style)
        await page.goto(self.url)
        await self.loaded(page)
        for tab, tables in (("persons", 2), ("settings", 2), ("room", 0)):
            await page.evaluate("selected = 'a'")
            await self.show(page, tab)
            self.assertEqual(await page.locator("table.days").count(), tables)
            outside = await page.evaluate("""() => {
                const fields = [...document.querySelectorAll("#content input[type=time], #content input[type=date]")];
                for (const f of fields) if (getComputedStyle(f).appearance !== "none") f.style.setProperty("box-sizing", "content-box", "important");
                return fields.filter(f => f.getBoundingClientRect().right > f.parentElement.getBoundingClientRect().right + 0.5).map(f => f.getAttribute("aria-label"));
            }""")
            self.assertEqual(outside, [], tab)
        await self.show(page, "persons")
        cells = page.locator("table.days").first.locator("input[type=time]")
        empty = lambda: cells.evaluate_all("all => all.map((c, i) => c.classList.contains('empty') ? i : -1).filter(i => i >= 0)")
        self.assertEqual(await empty(), [0])                           # "all days" says nothing while they differ
        await cells.first.fill("06:30")
        await page.wait_for_timeout(200)
        self.assertEqual(await empty(), [])


if __name__ == "__main__":
    unittest.main()
