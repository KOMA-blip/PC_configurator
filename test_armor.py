"""
Автотесты конфигуратора Armor (index.html).

Запуск:
    pip install playwright
    playwright install chromium
    python test_armor.py                 # index.html лежит рядом
    python test_armor.py путь/к/index.html

Тесты используют сам сайт через браузер (клики, поиск, галочки) и данные D,
которые уже есть на странице, поэтому не привязаны к конкретным ценам.
"""
import math
import sys
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE = Path(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].endswith(".html")
            else Path(__file__).with_name("index.html")).resolve()
if len(sys.argv) > 1 and sys.argv[1].endswith(".html"):
    sys.argv.pop(1)


class ArmorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        # новый контекст = чистый localStorage в каждом тесте
        self.ctx = self.browser.new_context()
        # 3D-библиотека с CDN не нужна для проверки логики
        self.ctx.route("**/three.min.js", lambda r: r.abort())
        self.page = self.ctx.new_page()
        self.page.goto(SITE.as_uri())
        self.skip_onboarding()

    def tearDown(self):
        self.ctx.close()

    # ---------- помощники ----------
    def skip_onboarding(self):
        if self.page.is_visible("#onb"):
            self.page.click("#onb [data-skip]:visible")

    def data(self, cat):
        return self.page.evaluate("c => D[c]", cat)

    def find(self, cat, name):
        for k, item in enumerate(self.data(cat)):
            if item["n"] == name:
                return k, item
        raise AssertionError(f"нет {name!r} в категории {cat}")

    def pick(self, cat, name):
        """Выбрать деталь через интерфейс: строка категории -> поиск -> клик."""
        k, item = self.find(cat, name)
        self.page.click(f'.row[data-c="{cat}"]')
        self.page.fill("#pkq", name)
        self.page.click(f'.opt[data-k="{k}"]')
        return item

    def pick_item(self, cat, item):
        return self.pick(cat, item["n"])

    def open_picker(self, cat, compatible_only=True):
        self.page.click(f'.row[data-c="{cat}"]')
        if self.page.is_checked("#hide") != compatible_only:
            self.page.click("#hide")

    # ---------- тест 1 ----------
    def test_1_socket_filter(self):
        """Выбран Ryzen 5 5500 (AM4): платы LGA1200 скрыты, а при выключенном
        фильтре помечены конфликтом и не выбираются."""
        self.pick("cpu", "AMD Ryzen 5 5500")

        self.open_picker("mb", compatible_only=True)
        texts = self.page.locator("#pko .opt").all_inner_texts()
        self.assertGreater(len(texts), 0)
        self.assertTrue(all("AM4" in t for t in texts), "в списке только платы AM4")
        self.assertFalse(any("LGA1200" in t for t in texts))

        self.page.click("#hide")  # показать и несовместимые
        bad = self.page.locator("#pko .opt.x")
        self.assertGreater(bad.count(), 0)
        self.assertIn("не подходит к плате", bad.first.inner_text())

        bad.first.click()  # несовместимую выбрать нельзя
        self.assertTrue(self.page.is_visible("#pk.open"), "окно выбора осталось открытым")
        self.assertIn("Не выбрано", self.page.inner_text('.row[data-c="mb"]'))

    # ---------- тест 2 ----------
    def test_2_ddr_generation(self):
        """Плата DDR4: память DDR5 скрыта; с выключенным фильтром она в списке
        с сообщением о конфликте."""
        mb = self.pick("mb", "ASRock A520M-HDV")
        self.assertEqual(mb["d"], 4)

        self.open_picker("ram", compatible_only=True)
        texts = self.page.locator("#pko .opt").all_inner_texts()
        self.assertGreater(len(texts), 0)
        self.assertFalse(any("DDR5" in t for t in texts))

        self.page.click("#hide")
        self.page.fill("#pkq", "DDR5")
        bad = self.page.locator("#pko .opt.x")
        self.assertGreater(bad.count(), 0, "DDR5-память показана как несовместимая")
        self.assertIn("Плата работает с DDR4, выбрана DDR5", bad.first.inner_text())

    # ---------- тест 3 ----------
    def test_3_psu_power_check(self):
        """Проверка блока питания. Формула сайта: нужно >= ceil((TDP CPU + TDP GPU + 100) * 1.3).
        Слабые блоки скрыты фильтром, при выключенном фильтре помечены
        «слабоват, нужно от N Вт» и не выбираются; подходящий выбирается."""
        cpu = self.pick("cpu", "AMD Ryzen 5 5500")
        gpu = max((g for g in self.data("gpu") if g["t"]), key=lambda g: g["t"])
        self.pick_item("gpu", gpu)
        need = math.ceil((cpu["t"] + gpu["t"] + 100) * 1.3)

        # фильтр включён: в списке только блоки с достаточной мощностью
        self.open_picker("psu", compatible_only=True)
        watts = [int(t.split("Вт")[0].split()[-1]) for t in
                 self.page.locator("#pko .opt small").all_inner_texts()]
        self.assertGreater(len(watts), 0)
        self.assertTrue(all(w >= need for w in watts), f"все блоки >= {need} Вт")

        # фильтр выключен: слабые блоки видны с пояснением и не выбираются
        self.page.click("#hide")
        bad = self.page.locator("#pko .opt.x")
        self.assertGreater(bad.count(), 0)
        self.assertIn(f"нужно от {need} Вт", bad.first.inner_text())
        bad.first.click()
        self.assertIn("Не выбрано", self.page.inner_text('.row[data-c="psu"]'))

        # подходящий блок выбирается, конфликтов нет, мощность отображается
        strong = next(p for p in sorted(self.data("psu"), key=lambda p: p["w"]) if p["w"] >= need)
        self.page.click("#pkx")
        self.pick_item("psu", strong)
        self.assertEqual(self.page.inner_text("#psu"), f'{strong["w"]} Вт')
        self.assertNotIn("конфликт", self.page.inner_text("#status").replace("конфликтов нет", ""))

    # ---------- тест 4 ----------
    def test_4_total_power_and_full_build(self):
        """Полная совместимая сборка: итоговая цена, потребление, счётчик и
        статус «Сборка собрана»; «Сбросить» обнуляет всё."""
        cpu = self.pick("cpu", "AMD Ryzen 5 5500")
        mb = self.pick("mb", "ASRock A520M-HDV")
        ram = next(r for r in self.data("ram") if r["d"] == mb["d"])
        self.pick_item("ram", ram)
        gpu = next(g for g in self.data("gpu") if g["t"] and g["t"] <= 150)
        self.pick_item("gpu", gpu)
        cooler = self.data("cooler")[0]
        self.pick_item("cooler", cooler)
        need = math.ceil((cpu["t"] + gpu["t"] + 100) * 1.3)
        psu = next(p for p in sorted(self.data("psu"), key=lambda p: p["w"]) if p["w"] >= need)
        self.pick_item("psu", psu)
        case = next(c for c in self.data("case") if mb["f"] in c["f"])
        self.pick_item("case", case)

        parts = [cpu, mb, ram, gpu, cooler, psu, case]
        expected_total = "$" + f'{round(sum(p["p"] for p in parts)):,}'.replace(",", "\u00a0")
        total = self.page.inner_text("#total").replace("\u202f", "\u00a0")
        self.assertEqual(total, expected_total)
        self.assertEqual(self.page.inner_text("#power"), f'~{cpu["t"] + gpu["t"] + 100} Вт')
        self.assertEqual(self.page.inner_text("#count"), "Выбрано 7 из 7")
        self.assertIn("Сборка собрана, конфликтов нет", self.page.inner_text("#status"))

        self.page.click("#reset")
        self.assertEqual(self.page.inner_text("#total"), "$0")
        self.assertEqual(self.page.inner_text("#count"), "Выбрано 0 из 7")
        self.assertEqual(self.page.inner_text("#power"), "—")

    # ---------- тест 5 ----------
    def test_5_profiles_and_persistence(self):
        """Сборка переживает перезагрузку (localStorage); новый профиль пустой;
        переключение возвращает сборку; профиль можно удалить."""
        self.pick("cpu", "AMD Ryzen 5 5500")
        self.page.reload()
        self.skip_onboarding()
        self.assertIn("AMD Ryzen 5 5500", self.page.inner_text('.row[data-c="cpu"]'))

        # новый профиль
        self.page.once("dialog", lambda d: d.accept("Профиль 2"))
        self.page.click("#pnew")
        self.skip_onboarding()
        self.assertEqual(self.page.locator("#pset option").count(), 2)
        self.assertEqual(self.page.inner_text("#count"), "Выбрано 0 из 7")

        # вернуться в «Основной» — процессор на месте
        self.page.select_option("#pset", label="Основной")
        self.assertIn("AMD Ryzen 5 5500", self.page.inner_text('.row[data-c="cpu"]'))

        # удалить текущий профиль (остаётся «Профиль 2»)
        self.page.once("dialog", lambda d: d.accept())
        self.page.click("#pdel")
        self.skip_onboarding()
        self.assertEqual(self.page.locator("#pset option").count(), 1)
        self.assertEqual(self.page.inner_text("#pset option:checked"), "Профиль 2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
