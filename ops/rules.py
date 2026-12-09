import re

ALLERGEN_VOCABULARY = ["Soy", "Wheat", "Sesame", "Egg", "Fish", "Shellfish", "Milk", "Peanut", "Tree nut"]

WHEAT_FREE = r"(sweet potato|glass|rice)( starch)? noodles?|dangmyeon|당면|(glutinous |sweet )?rice flour|찹쌀가루|쌀가루"
MILK_FREE = r"(coconut|soy|oat|almond|rice) (milk|cream)|peanut butter|cocoa butter|butter lettuce|butternut|cream of tartar"
SOY_SAUCE = r"soy sauce|간장|gochujang|고추장|ssamjang|쌈장"

ALLERGEN_PATTERNS = [
    ("Soy", r"\bsoy|된장|doenjang|gochujang|고추장|ssamjang|쌈장|tofu|두부|miso|edamame|청국장|cheonggukjang|콩나물|natto|유부|두유|tempeh", None),
    ("Wheat", r"flour|밀가루|부침가루|튀김가루|빵가루|panko|bread|noodle|ramen|라면|소면|국수|우동|udon|somen|냉면|수제비|mandu|만두|dumpling wrapper", WHEAT_FREE),
    ("Sesame", r"sesame|tahini|참기름|참깨|통깨|깨소금|(?<![가-힣])깨(?![가-힣])", None),
    ("Egg", r"\beggs?\b|달걀|계란|메추리알|mayo|마요네즈", None),
    ("Fish", r"fish|anchov|멸치|액젓|어묵|tuna|참치|mackerel|고등어|pollock|동태|북어|명태|salmon|연어|\bcod\b|dashi|bonito|생선|갈치|조기", None),
    ("Shellfish", r"shrimp|새우|oyster|(?<![가-힣])굴(?![가-힣])|굴소스|clam|조개|바지락|crab|꽃게|게살|mussel|홍합|squid|오징어|octopus|낙지|abalone|전복|scallop|가리비|lobster|seafood|해물", None),
    ("Milk", r"\b(milk|cheese|butter|cream|yogh?urt|ghee|whey)\b|우유|치즈|버터|크림|요거트", MILK_FREE),
    ("Peanut", r"peanut|땅콩", None),
    ("Tree nut", r"walnut|호두|almond|아몬드|cashew|pistachio|hazelnut|pecan|macadamia|pine nuts?|잣", None),
]

MEAT_RESTS = r"rest[^.;]{0,30}?(3|three)\s*min|(3|three)[- ]min\w*\s+rest"

STRIP_NON_RAW = re.compile(
    r"(\w+ ){0,3}(broth|stock)\b|fish cakes?|fish sauce|salted shrimp|shrimp paste|"
    r"dried (anchov\w+|shrimp|pollock)|anchov\w+|luncheon meat|spam|\bham\b|sausages?|hot dogs?|canned \w+|\btuna\b|"
    r"hard-?boil(ed)? eggs?|cooked \w+|pre-?cooked \w+|leftover \w+|bugeo-chae|(?<![가-힣])북어채",
    re.I,
)
CLASS_PATTERNS = [
    ("ground", re.compile(r"\bground (pork|beef|meat|lamb)|\bminced (pork|beef|meat)|meatballs?|patty|patties|다진 (소|돼지)?고기", re.I)),
    ("poultry", re.compile(r"\b(chicken|hens?|turkey|duck|thighs?|drumsticks?|wings?)\b|닭|영계", re.I)),
    ("whole", re.compile(r"\b(pork|beef|lamb|steak|brisket|bulgogi|ribs?|short ribs?|samgyeopsal)\b|돼지고기|소고기|양고기|갈비|삼겹살", re.I)),
    ("fish", re.compile(r"\b(fish|salmon|mackerel|cod|pollock|snapper|hairtail)\b|생선|동태|고등어|연어", re.I)),
    ("shellfish", re.compile(r"shrimp|prawns?|squid|clams?|oysters?|mussels?|crab|abalone|octopus|scallops?|lobster|새우|오징어|조개|바지락|홍합|꽃게|전복|낙지", re.I)),
    ("egg", re.compile(r"\beggs?\b|달걀|계란", re.I)),
]
FLOOR_KEYS = {"poultry": "poultryF", "ground": "groundF", "whole": "wholeF", "fish": "fishF"}
COOK_VERB = re.compile(r"\b(fry|fried|sear|saut\w*|stir-fry|grill\w*|roast\w*|bake|simmer\w*|boil\w*|braise|cook\w*|steam\w*|broil|poach|scramble|toast|heat|stir)\b", re.I)
WET_COOK = re.compile(r"\b(simmer|boil)", re.I)
VISUAL = re.compile(r"no pink|loses? its pink|turns? white|golden|browned|cooked through|no longer pink|juices run clear|runs? clear|until clear", re.I)
JUICES = re.compile(r"juices? run clear|runs? clear", re.I)
NOTE_VISUAL = re.compile(r"no pink|loses? its pink|no longer pink|juices run clear|runs? clear", re.I)
TEMP_STATED = re.compile(r"\d+\s*°\s*[FC]|internal temperature|food thermometer|meat thermometer", re.I)
FISH_CUE = re.compile(r"opaque|flak(es|y|e)|separates", re.I)
SHELLFISH_CUE = re.compile(r"opaque|pearly|white|open|closed|curl|turn(s)? pink", re.I)
EGG_CUE = re.compile(r"\bset\b|firm|solid|cooked through|hard", re.I)
FAHRENHEIT = re.compile(r"(\d+)\s*°\s*F", re.I)
CELSIUS = re.compile(r"(\d+)\s*°\s*C", re.I)
PAIR = re.compile(r"(\d+)\s*°\s*F\s*\(\s*(\d+)\s*°\s*C\s*\)", re.I)

MR_SPELLINGS = {
    "pulgogi": "bulgogi", "kimchee": "kimchi", "kimchii": "kimchi", "chigae": "jjigae", "jigae": "jjigae", "tukbokki": "tteokbokki",
    "ddukbokki": "tteokbokki", "dukbokki": "tteokbokki", "ddeokbokki": "tteokbokki", "topokki": "tteokbokki", "kimbap": "gimbap",
    "kimbab": "gimbap", "bibimbab": "bibimbap", "pibimpap": "bibimbap", "naengmyun": "naengmyeon", "naengmyon": "naengmyeon",
    "kochujang": "gochujang", "kochujan": "gochujang", "doenjan": "doenjang", "denjang": "doenjang", "dwenjang": "doenjang",
    "chapchae": "japchae", "japchae": None, "mandoo": "mandu", "soondubu": "sundubu", "soonduboo": "sundubu", "samgyupsal": "samgyeopsal",
    "samgyeopsal": None, "kalbi": "galbi", "kalbitang": "galbitang", "makkoli": "makgeolli", "makgeoli": "makgeolli", "hodduk": "hotteok",
    "hotok": "hotteok", "samgaetang": "samgyetang", "kyeran": "gyeran", "miyuk": "miyeok", "kimchi-chigae": "kimchi-jjigae", "bokkumbap": "bokkeumbap",
    "bokumbap": "bokkeumbap", "tteokbokkki": "tteokbokki", "gochugalu": "gochugaru", "kochukaru": "gochugaru",
}
MR_LETTERS = re.compile(r"[ŏŭŎŬ]|[kptc]h?[’'ʼ‘`]|[^\x00-\x7f]|['’ʼ‘`]")
HANGUL = re.compile(r"[가-힣]")
LATIN = re.compile(r"[A-Za-z]")

URL = re.compile(r"https?://|www\.|\b[\w-]+\.(com|net|org|io|kr|co|app|dev)\b|ftp://|javascript:", re.I)
HTML = re.compile(r"<\s*/?\s*[a-zA-Z!][^>]*>|&[a-z]+;|&#\d+;")
TEMPLATE = re.compile(r"\{\{|\}\}|\$\{|\{%|<script|<%|`|\bfunction\s*\(|\beval\s*\(", re.I)
MEDICAL = re.compile(
    r"\b(cures?|treats? (?:a |the )?(?:disease|illness|condition)|heals?|detox\w*|prevents? (?:disease|cancer|illness)|lowers? (?:blood pressure|cholesterol|blood sugar)|"
    r"boosts? (?:the |your )?immun\w+|immune system|anti-?inflammatory|anti-?cancer|cancer|diabetes|diabetic|weight loss|lose weight|burns? fat|clinically|therapeutic|"
    r"medicinal|hangover (?:cure|remedy)|remedy|good for (?:your )?(?:health|heart|digestion)|health benefits?|improves? (?:digestion|circulation)|relieves?)\b",
    re.I,
)
SPEECH_ABBREVIATION = re.compile(r"\b(tbsps?|tsps?|oz|lbs?|ml|kg|mins?|secs?|approx|fl)\b|°|\d\s*(g|ml|kg|l)\b", re.I)
US_UNIT = re.compile(r"\b(cups?|oz|ounces?|lbs?|pounds?|fl oz|pints?|quarts?|gallons?)\b", re.I)
METRIC = re.compile(r"\d\s*(ml|g|kg|l|liters?|litres?)\b", re.I)
CONVERSION = re.compile(r"^\s*(\d+(?:\.\d+)?(?:\s+\d+/\d+)?|\d+/\d+)\s*(cups?|oz|lbs?)\b[^()]*\(\s*(?:about\s+)?(\d+(?:\.\d+)?)\s*(ml|g|kg|l)\b", re.I)
SKIP_TEXT_KEYS = {"sources", "heroIllustration", "media"}

DEFAULTS = {"poultryF": 165, "groundF": 160, "wholeF": 145, "fishF": 145, "restMinutes": 3, "longSimmerSeconds": 300}


def finding(rule, path, message):
    return {"rule": rule, "path": path, "message": message}


def to_number(text):
    total = 0.0
    for part in text.split():
        if "/" in part:
            a, b = part.split("/")
            total += int(a) / int(b)
        else:
            total += float(part)
    return total


def ingredients(recipe):
    for gi, group in enumerate(recipe.get("ingredientGroups") or []):
        for ii, ing in enumerate(group.get("ingredients") or []):
            yield f"ingredientGroups[{gi}].ingredients[{ii}]", ing


def walk_text(value, path=""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from walk_text(v, f"{path}[{i}]")
    elif isinstance(value, dict):
        for k, v in value.items():
            if not path and k in SKIP_TEXT_KEYS:
                continue
            yield from walk_text(v, f"{path}.{k}" if path else k)


def derived_allergens(ing):
    text = f"{ing.get('name') or ''} {ing.get('koreanName') or ''}".lower()
    out = set()
    for allergen, pattern, free in ALLERGEN_PATTERNS:
        scan = re.sub(free, " ", text) if free else text
        if re.search(pattern, scan):
            out.add(allergen)
    if re.search(SOY_SAUCE, text) and not re.search(r"gluten[- ]free|tamari|글루텐", f"{text} {(ing.get('substituteNote') or '').lower()}"):
        out.add("Wheat")
    if re.search(r"\bmilk\b|우유", re.sub(MILK_FREE, " ", text)):
        out.add("Milk")
    return out


def check_allergens(recipe, errors, warnings):
    listed = recipe.get("allergens") or []
    for a in listed:
        if a not in ALLERGEN_VOCABULARY:
            errors.append(finding("allergens.vocabulary", "allergens", f"unknown allergen '{a}', use one of {ALLERGEN_VOCABULARY}"))
    have = set(listed)
    needed = {}
    for path, ing in ingredients(recipe):
        for a in derived_allergens(ing):
            needed.setdefault(a, ing.get("name"))
    for a, source in needed.items():
        if a not in have:
            errors.append(finding("allergens.missing", "allergens", f"'{source}' implies {a}, which is not listed"))
    notes = " ".join(recipe.get("safetyNotes") or []).lower()
    for a in ALLERGEN_VOCABULARY:
        if a not in have and re.search(rf"\b{a.lower()}\b", notes):
            warnings.append(finding("allergens.note-mismatch", "safetyNotes", f"safetyNotes mention {a.lower()} but allergens does not list {a}"))


def check_names(recipe, errors, warnings):
    ko, rr = recipe.get("koreanTitle"), recipe.get("romanizedTitle")
    if not ko or not HANGUL.search(ko) or LATIN.search(ko):
        errors.append(finding("names.korean-title", "koreanTitle", "koreanTitle must be Hangul only"))
    if not rr:
        errors.append(finding("names.romanized-missing", "romanizedTitle", "romanizedTitle is required"))
    else:
        if MR_LETTERS.search(rr):
            errors.append(finding("names.romanization", "romanizedTitle", f"'{rr}' uses apostrophes, breves or non-ASCII letters; use Revised Romanization of Korean"))
        for token in re.split(r"[\s-]+", rr.lower()):
            fix = MR_SPELLINGS.get(token)
            if fix:
                errors.append(finding("names.romanization", "romanizedTitle", f"'{token}' is not Revised Romanization, use '{fix}'"))
    for path, ing in ingredients(recipe):
        name = ing.get("koreanName")
        if not name or not HANGUL.search(name) or LATIN.search(name):
            errors.append(finding("names.ingredient-korean", f"{path}.koreanName", f"ingredient '{ing.get('name')}' needs a Hangul koreanName"))


def check_measurements(recipe, errors, warnings):
    for path, ing in ingredients(recipe):
        display = (ing.get("amount") or {}).get("display") or ""
        if US_UNIT.search(display) and not METRIC.search(display):
            errors.append(finding("measurements.metric", f"{path}.amount.display", f"'{display}' uses US units without a metric equivalent"))
        m = CONVERSION.match(display)
        if m:
            qty, unit, metric, mu = to_number(m.group(1)), m.group(2).lower(), float(m.group(3)), m.group(4).lower()
            grams = {"oz": 28.35, "lb": 453.6, "lbs": 453.6}.get(unit)
            if grams and mu in ("g", "kg"):
                expected = qty * grams
                actual = metric * (1000 if mu == "kg" else 1)
            elif unit.startswith("cup") and mu in ("ml", "l"):
                expected = qty * 240
                actual = metric * (1000 if mu == "l" else 1)
            else:
                continue
            if abs(actual - expected) > 0.15 * expected:
                errors.append(finding("measurements.conversion", f"{path}.amount.display", f"'{display}' is about {round(expected)} in metric, not {round(actual)}"))


def order_ok(steps):
    return [s.get("order") for s in steps] == list(range(1, len(steps) + 1))


def check_steps(recipe, errors, warnings):
    steps = recipe.get("steps") or []
    ids = [i.get("id") for _, i in ingredients(recipe)]
    if len(ids) != len(set(ids)):
        errors.append(finding("steps.ingredient-ids", "ingredientGroups", "ingredient ids must be unique"))
    if not order_ok(steps):
        errors.append(finding("steps.order", "steps", f"step order must be 1..{len(steps)}, got {[s.get('order') for s in steps]}"))
    for i, s in enumerate(steps):
        p = f"steps[{i}]"
        d, sp = s.get("displayText"), s.get("speechText")
        if not d or not sp:
            errors.append(finding("steps.text", p, "displayText and speechText are both required"))
        elif SPEECH_ABBREVIATION.search(sp):
            errors.append(finding("steps.speech-abbreviation", f"{p}.speechText", f"speechText has abbreviations or symbols: '{SPEECH_ABBREVIATION.search(sp).group(0)}'"))
        if s.get("timerRecommended") and not s.get("durationSeconds"):
            errors.append(finding("steps.timer", p, "timerRecommended requires durationSeconds"))
        for j, ref in enumerate(s.get("ingredientIds") or []):
            if ref not in ids:
                errors.append(finding("steps.ingredient-ids", f"{p}.ingredientIds[{j}]", f"ingredient '{ref}' does not exist in the recipe"))
    for key in ("introSpeech", "ingredientSpeech"):
        sp = (recipe.get(key) or {}).get("speechText") or ""
        if SPEECH_ABBREVIATION.search(sp):
            errors.append(finding("steps.speech-abbreviation", f"{key}.speechText", f"speechText has abbreviations or symbols: '{SPEECH_ABBREVIATION.search(sp).group(0)}'"))


WASH_RAW = re.compile(r"\b(rinse|wash)(es|ed|ing)?\b[^.]{0,30}\b(chickens?|hens?|poultry|turkey|duck|pork|beef|lamb|meat)\b", re.I)
PARBOILED = re.compile(r"\b(boil|blanch|parboil)", re.I)


def check_safety_text(recipe, errors, warnings):
    for i, step in enumerate(recipe.get("steps") or []):
        text = step.get("displayText") or ""
        if WASH_RAW.search(text) and not PARBOILED.search(text):
            errors.append(finding("safety.wash-raw-meat", f"steps[{i}]", "do not wash raw poultry or meat before cooking; it spreads bacteria (USDA FSIS)"))
    for path, text in walk_text(recipe):
        if URL.search(text):
            errors.append(finding("text.url", path, "URLs are not allowed in text fields"))
        if HTML.search(text):
            errors.append(finding("text.html", path, "HTML is not allowed in text fields"))
        if TEMPLATE.search(text):
            errors.append(finding("text.code", path, "code or template expressions are not allowed in text fields"))
        m = MEDICAL.search(text)
        if m:
            errors.append(finding("text.medical-claim", path, f"medical or health claim: '{m.group(0)}'"))


def check_audio(recipe, seed, errors, warnings):
    rid = recipe.get("id")
    expected = {"introSpeech.audioId": f"{rid}-intro", "ingredientSpeech.audioId": f"{rid}-ingredients"}
    got = {"introSpeech.audioId": (recipe.get("introSpeech") or {}).get("audioId"), "ingredientSpeech.audioId": (recipe.get("ingredientSpeech") or {}).get("audioId")}
    for i, s in enumerate(recipe.get("steps") or []):
        expected[f"steps[{i}].audioId"] = f"{rid}-step-{s.get('order')}"
        got[f"steps[{i}].audioId"] = s.get("audioId")
    existing = rid in {r.get("id") for r in seed.get("recipes", [])}
    for path, want in expected.items():
        if got[path] != want:
            (warnings if existing else errors).append(finding("audio.id", path, f"audio id must be '{want}', got '{got[path]}'"))
    if len(set(got.values())) != len(got):
        errors.append(finding("audio.id", "steps", "audio ids must be unique within the recipe"))


def check_profile(recipe, profile, seed, errors, warnings):
    if recipe.get("locale") != profile.get("locale"):
        errors.append(finding("profile.locale", "locale", f"locale '{recipe.get('locale')}' differs from profile locale '{profile.get('locale')}'"))
    known = {c.get("id") for c in seed.get("categories", [])}
    for i, c in enumerate(recipe.get("categories") or []):
        if c not in known:
            errors.append(finding("profile.category", f"categories[{i}]", f"category '{c}' does not exist in the seed bundle, use one of {sorted(known)}"))
    exceptions = [e.lower() for e in profile.get("forbiddenExceptions", [])]
    fields = []
    for path, ing in ingredients(recipe):
        for k in ("name", "koreanName", "prep", "substituteNote"):
            fields.append((f"{path}.{k}", ing.get(k)))
    for i, s in enumerate(recipe.get("steps") or []):
        fields.append((f"steps[{i}].displayText", s.get("displayText")))
    seen = set()
    for path, text in fields:
        if not text:
            continue
        low = text.lower()
        for e in exceptions:
            low = low.replace(e, " ")
        for entry in profile.get("forbiddenIngredients", []):
            hit = None
            for term in entry.get("en", []):
                if re.search(rf"(?<![a-z]){re.escape(term.lower())}(?![a-z])", low):
                    hit = term
            for term in entry.get("ko", []):
                if len(term) > 1 and term in low or len(term) == 1 and re.search(rf"(?<![가-힣]){term}(?![가-힣])", low):
                    hit = term
            if hit and (entry.get("id"), path) not in seen:
                seen.add((entry.get("id"), path))
                errors.append(finding("profile.forbidden", path, f"'{text}' contains '{hit}', forbidden for profile '{profile.get('id')}'"))


def classes_in(text, names):
    stripped = STRIP_NON_RAW.sub(" ", f"{text} {names}")
    found = [c for c, pat in CLASS_PATTERNS if pat.search(stripped)]
    return found


def temps_f(text):
    out = [int(f) for f in FAHRENHEIT.findall(text)]
    paired = {int(c) for _, c in PAIR.findall(text)}
    out += [round(int(c) * 9 / 5 + 32) for c in CELSIUS.findall(text) if int(c) not in paired]
    return out


def step_names(step, by_id):
    names = " ".join((by_id.get(r) or {}).get("name", "") for r in step.get("ingredientIds") or [])
    return re.sub(r"\bor (ground|minced) \w+", "", names)


def check_doneness(recipe, profile, errors, warnings):
    cfg = {**DEFAULTS, **(profile.get("doneness") or {})}
    steps = recipe.get("steps") or []
    by_id = {i.get("id"): i for _, i in ingredients(recipe)}
    for i, s in enumerate(steps):
        p = f"steps[{i}]"
        text = s.get("displayText") or ""
        names = step_names(s, by_id)
        for f, c in PAIR.findall(text):
            if abs((int(f) - 32) * 5 / 9 - int(c)) > 1:
                errors.append(finding("doneness.temperature", p, f"{f}°F and {c}°C do not match"))
        found = classes_in(text, names) or (["whole"] if JUICES.search(text) else [])
        if not found:
            continue
        stated = bool(TEMP_STATED.search(text))
        visual = bool(VISUAL.search(text))
        cooking = bool(COOK_VERB.search(text)) or visual
        liquid = any(
            (t.get("durationSeconds") or 0) >= cfg["longSimmerSeconds"]
            and WET_COOK.search(t.get("displayText") or "")
            and (j > i or set(found) & set(classes_in(t.get("displayText") or "", step_names(t, by_id))))
            for j, t in enumerate(steps)
        )
        later_stated = any(
            TEMP_STATED.search(t.get("displayText") or "")
            and set(found) & set(classes_in(t.get("displayText") or "", step_names(t, by_id)))
            for t in steps[i + 1:]
        )
        floor_class = next((c for c in ("ground", "poultry", "whole", "fish") if c in found), None)
        if stated and floor_class:
            floor = cfg[FLOOR_KEYS[floor_class]]
            temps = temps_f(text)
            if temps and min(temps) < floor - 1.5:
                errors.append(finding("doneness.temperature", p, f"{min(temps)}°F is below the safe minimum {floor}°F for {floor_class}"))
            if floor_class == "whole" and any(abs(t - cfg["wholeF"]) <= 1.5 for t in temps) and not re.search(MEAT_RESTS, text, re.I):
                errors.append(finding("doneness.rest", p, f"{cfg['wholeF']}°F for whole cuts needs a {cfg['restMinutes']} minute rest"))
        if not cooking or stated:
            continue
        for cls in found:
            if cls == "egg":
                if not EGG_CUE.search(text):
                    warnings.append(finding("doneness.egg", p, "cooked egg step has no doneness cue (set, firm) or temperature"))
                elif re.search(r"runny", text, re.I):
                    warnings.append(finding("doneness.egg", p, "runny yolk is not a safe-doneness cue for raw egg, use 160°F or firm yolk"))
                continue
            if cls == "fish" and FISH_CUE.search(text):
                continue
            if cls == "shellfish" and SHELLFISH_CUE.search(text):
                continue
            if liquid and not JUICES.search(text):
                continue
            if later_stated and not JUICES.search(text):
                continue
            rule = "doneness.visual-only" if visual else "doneness.missing"
            errors.append(finding(rule, p, f"step cooks {cls} without a temperature or safe-doneness cue" + (" (color or juices alone is not accepted)" if visual else "")))
            break
    for i, note in enumerate(recipe.get("safetyNotes") or []):
        if NOTE_VISUAL.search(note) and classes_in(note, ""):
            errors.append(finding("doneness.visual-note", f"safetyNotes[{i}]", "safetyNotes give a color or juices cue instead of a temperature"))


def check_recipe(recipe, profile, seed):
    errors, warnings = [], []
    for fn in (check_allergens, check_names, check_measurements, check_steps, check_safety_text, check_doneness):
        args = (recipe, profile, errors, warnings) if fn is check_doneness else (recipe, errors, warnings)
        fn(*args)
    check_audio(recipe, seed, errors, warnings)
    check_profile(recipe, profile, seed, errors, warnings)
    existing = next((r for r in seed.get("recipes", []) if r.get("id") == recipe.get("id")), None)
    if existing is not None and existing != recipe:
        warnings.append(finding("id.exists", "id", f"id '{recipe.get('id')}' already exists in the seed bundle"))
    return errors, warnings
