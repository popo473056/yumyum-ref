import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "services" / "release-worker"))

import check
import rules

SEED = json.loads(check.SEED.read_text(encoding="utf-8"))
DEFAULT = json.loads((HERE / "profiles" / "default.json").read_text())
VEGAN = json.loads((HERE / "profiles" / "vegan.json").read_text())

KNOWN_SEED_DEFECTS = {
    ("doenjang-jjigae", "measurements.metric"),
    ("kongnamul-guk", "allergens.missing"),
    ("mandu-guk", "allergens.missing"),
    ("bulgogi", "doneness.missing"),
    ("bulgogi", "doneness.visual-only"),
    ("samgyeopsal-gui", "doneness.missing"),
    ("samgyeopsal-gui", "doneness.visual-only"),
    ("samgyeopsal-gui", "doneness.visual-note"),
    ("galbi-gui", "doneness.visual-only"),
    ("jeyuk-deopbap", "doneness.visual-only"),
    ("jeyuk-deopbap", "doneness.visual-note"),
    ("kare-raiseu", "doneness.visual-note"),
    ("tteokguk", "doneness.visual-note"),
    ("gochujang-jjigae", "doneness.visual-note"),
    ("samgyetang", "doneness.visual-only"),
}


def run(recipe, profile=DEFAULT):
    return rules.check_recipe(recipe, profile, SEED)


def rule_ids(findings):
    return {f["rule"] for f in findings}


def base(allergen=None):
    for r in SEED["recipes"]:
        if not run(r)[0] and (allergen is None or allergen in r["allergens"]):
            return copy.deepcopy(r)


class SeedTest(unittest.TestCase):
    @unittest.skipUnless(len(SEED["recipes"]) == 55, "needs the private 55-recipe seed")
    def test_seed_errors_match_known_defects(self):
        found = {(r["id"], f["rule"]) for r in SEED["recipes"] for f in run(r)[0]}
        self.assertEqual(found, KNOWN_SEED_DEFECTS)

    def test_clean_seed_recipe_passes_cli(self):
        recipe = base()
        path = Path("/tmp") / "yumops_clean_recipe.json"
        path.write_text(json.dumps(recipe, ensure_ascii=False))
        out = subprocess.run([sys.executable, str(HERE / "check.py"), str(path)], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(out.returncode, 0, out.stdout)
        self.assertTrue(json.loads(out.stdout)["ok"])

    def test_schema_error_exits_one(self):
        recipe = base()
        del recipe["steps"]
        path = Path("/tmp") / "yumops_bad_recipe.json"
        path.write_text(json.dumps(recipe))
        out = subprocess.run([sys.executable, str(HERE / "check.py"), str(path)], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(json.loads(out.stdout)["errors"][0]["rule"], "schema")


class FailingFixtureTest(unittest.TestCase):
    def step_text(self, text, speech=None):
        r = base()
        r["steps"][0]["displayText"] = text
        r["steps"][0]["speechText"] = speech or text
        return r

    def test_chicken_juices_run_clear(self):
        errors, _ = run(self.step_text("Fry the chicken thighs until the juices run clear."))
        self.assertIn("doneness.visual-only", rule_ids(errors))

    def test_chicken_with_temperature_passes(self):
        errors, _ = run(self.step_text("Fry the chicken until it reads 165°F (74°C) inside.", "Fry the chicken until it reads one hundred sixty five degrees inside."))
        self.assertFalse({e["rule"] for e in errors if e["rule"].startswith("doneness")})

    def test_chicken_low_temperature_and_pork_rest(self):
        self.assertIn("doneness.temperature", rule_ids(run(self.step_text("Fry the chicken to 150°F (66°C).", "Fry the chicken."))[0]))
        self.assertIn("doneness.rest", rule_ids(run(self.step_text("Grill the pork to 145°F (63°C).", "Grill the pork."))[0]))
        self.assertFalse(rule_ids(run(self.step_text("Grill the pork to 145°F (63°C), then rest 3 minutes.", "Grill the pork, then rest it three minutes."))[0]) & {"doneness.rest", "doneness.temperature"})

    def test_thigh_is_poultry(self):
        self.assertIn("doneness.temperature", rule_ids(run(self.step_text("Simmer until the thigh reads 150°F (66°C).", "Simmer until the thigh is hot."))[0]))

    def test_later_thermometer_step_covers_earlier_cooking(self):
        r = base()
        r["steps"][0]["displayText"] = r["steps"][0]["speechText"] = "Add the chicken to the hot pan and stir-fry for 5 minutes."
        r["steps"][-1]["displayText"] = "Check the thickest piece of chicken. It must reach 165°F (74°C)."
        r["steps"][-1]["speechText"] = "Check the thickest piece of chicken. It must reach one hundred sixty five degrees."
        self.assertFalse({e["rule"] for e in run(r)[0] if e["rule"].startswith("doneness")})
        r["steps"][0]["displayText"] = r["steps"][0]["speechText"] = "Fry the chicken until the juices run clear."
        self.assertIn("doneness.visual-only", rule_ids(run(r)[0]))

    def test_washing_raw_chicken(self):
        self.assertIn("safety.wash-raw-meat", rule_ids(run(self.step_text("Rinse the chickens inside and out under cold water."))[0]))
        self.assertNotIn("safety.wash-raw-meat", rule_ids(run(self.step_text("Boil the ribs for 10 minutes, then drain and rinse the meat."))[0]))

    def test_mismatched_pair(self):
        self.assertIn("doneness.temperature", rule_ids(run(self.step_text("Grill the pork to 145°F (70°C), then rest 3 minutes.", "Grill the pork."))[0]))

    def test_no_false_positive_on_broth_and_precooked(self):
        for text in ("Simmer the anchovies and kelp in 5 cups water for 10 minutes.", "Heat the beef bone broth until hot.", "Add the canned tuna and fish cake and heat through.", "Stir-fry the ham and onion for 3 minutes."):
            self.assertFalse({e["rule"] for e in run(self.step_text(text))[0] if e["rule"].startswith("doneness")}, text)

    def test_romanization(self):
        r = base()
        r["romanizedTitle"] = "Pulgogi"
        self.assertIn("names.romanization", rule_ids(run(r)[0]))
        r["romanizedTitle"] = "Kimch'i Chigae"
        self.assertIn("names.romanization", rule_ids(run(r)[0]))

    def test_korean_names(self):
        r = base()
        r["koreanTitle"] = "Bulgogi"
        r["ingredientGroups"][0]["ingredients"][0]["koreanName"] = "water"
        self.assertEqual({f["rule"] for f in run(r)[0]} & {"names.korean-title", "names.ingredient-korean"}, {"names.korean-title", "names.ingredient-korean"})

    def test_missing_soy_allergen(self):
        r = base("Soy")
        r["allergens"] = [a for a in r["allergens"] if a != "Soy"]
        self.assertIn("allergens.missing", rule_ids(run(r)[0]))

    def test_gluten_free_soy_sauce_has_no_wheat(self):
        ing = {"name": "Gluten-free soy sauce", "koreanName": "간장"}
        self.assertEqual(rules.derived_allergens(ing), {"Soy"})
        self.assertEqual(rules.derived_allergens({"name": "Sweet rice flour", "koreanName": "찹쌀가루"}), set())
        self.assertEqual(rules.derived_allergens({"name": "Eggplant", "koreanName": "가지"}), set())

    def test_missing_metric(self):
        r = base()
        r["ingredientGroups"][0]["ingredients"][0]["amount"]["display"] = "2 cups"
        self.assertIn("measurements.metric", rule_ids(run(r)[0]))

    def test_impossible_conversion(self):
        r = base()
        r["ingredientGroups"][0]["ingredients"][0]["amount"]["display"] = "2 cups (100 ml)"
        self.assertIn("measurements.conversion", rule_ids(run(r)[0]))

    def test_step_rules(self):
        r = base()
        r["steps"][0]["speechText"] = "Add 2 tbsp at 350°F."
        r["steps"][0]["timerRecommended"] = True
        r["steps"][0]["durationSeconds"] = None
        r["steps"][0]["ingredientIds"] = ["ghost"]
        r["steps"][1]["order"] = 5
        ids = rule_ids(run(r)[0])
        self.assertTrue({"steps.speech-abbreviation", "steps.timer", "steps.ingredient-ids", "steps.order"} <= ids)

    def test_url_html_template_medical(self):
        for text, rule in (("See https://example.com/x", "text.url"), ("<b>bold</b>", "text.html"), ("Use {{name}} here", "text.code"), ("This soup cures colds", "text.medical-claim")):
            r = base()
            r["summary"] = text
            self.assertIn(rule, rule_ids(run(r)[0]), text)

    def test_vegan_anchovy(self):
        r = base()
        r["ingredientGroups"][0]["ingredients"][0].update({"name": "Dried anchovies", "koreanName": "멸치"})
        self.assertNotIn("profile.forbidden", rule_ids(run(r)[0]))
        self.assertIn("profile.forbidden", rule_ids(run(r, VEGAN)[0]))

    def test_vegan_hidden_forms(self):
        for name, ko in (("Beef stock powder", "소고기 다시다"), ("Oyster sauce", "굴소스"), ("Salted shrimp", "새우젓"), ("Fish sauce", "까나리액젓")):
            r = base()
            r["ingredientGroups"][0]["ingredients"][0].update({"name": name, "koreanName": ko})
            self.assertIn("profile.forbidden", rule_ids(run(r, VEGAN)[0]), name)
        r = base()
        r["ingredientGroups"][0]["ingredients"][0].update({"name": "Coconut milk", "koreanName": "코코넛 밀크"})
        path = "ingredientGroups[0].ingredients[0].name"
        self.assertNotIn(path, {f["path"] for f in run(r, VEGAN)[0] if f["rule"] == "profile.forbidden"})

    def test_unknown_category_and_locale(self):
        r = base()
        r["categories"] = ["dessert"]
        r["locale"] = "ko-KR"
        ids = rule_ids(run(r)[0])
        self.assertTrue({"profile.category", "profile.locale"} <= ids)

    def test_audio_ids_for_new_recipe(self):
        r = base()
        r["id"] = "brand-new-dish"
        self.assertIn("audio.id", rule_ids(run(r)[0]))
        n = len(r["steps"])
        r["introSpeech"]["audioId"] = "brand-new-dish-intro"
        r["ingredientSpeech"]["audioId"] = "brand-new-dish-ingredients"
        for s in r["steps"]:
            s["audioId"] = f"brand-new-dish-step-{s['order']}"
        self.assertEqual(n, len(r["steps"]))
        self.assertNotIn("audio.id", rule_ids(run(r)[0]))


if __name__ == "__main__":
    unittest.main()
