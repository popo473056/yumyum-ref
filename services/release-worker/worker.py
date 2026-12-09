import json
import logging
import os
import types
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

import hashlib

import audio
import audit
import canonical_json
import validate

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

SANITY_API_VERSION = "v2024-01-01"
MAX_TTS_RESPONSE_BYTES = 32 * 1024 * 1024
DEFAULT_MINIMUM_APP_VERSION = "1.0.0"

CATEGORY_PROJECTION = (
    "{id, title, shortDescription, illustration, order, visible,"
    ' "recipeIds": coalesce(recipeIds[]->id, [])}'
)

RECIPE_PROJECTION = (
    "{id, revision, status, title, summary,"
    ' "categories": coalesce(categories[]->id, []), tags, servings,'
    " prepMinutes, cookMinutes, totalMinutes, difficulty,"
    " heroIllustration{assetId, alt},"
    " ingredientGroups[]{id, order, title,"
    "  ingredients[]{id, name, amount{value, unit, display}, prep, optional, substituteNote}},"
    " steps[]{id, order, displayText, speechText, ingredientIds, durationSeconds,"
    "  timerRecommended, temperature, safetyNote, media},"
    " introSpeech{displayText, speechText}, ingredientSpeech{displayText, speechText},"
    " voiceVersion, allergens, safetyNotes,"
    " sources[]{type, url, videoId, titleAtReview, creatorAtReview, watchedAt, usage,"
    "  rightsStatus, attributionText, reviewNote},"
    " editor, cookTestedAt, rightsStatus, publishedAt, audioReviewedAt,"
    ' "createdAt": _createdAt, "updatedAt": _updatedAt}'
)

CONTENT_QUERY = (
    "{"
    '"categories": *[_type == "category" && !(_id in path("drafts.**"))] | order(order asc)'
    + CATEGORY_PROJECTION
    + ','
    '"recipes": *[_type == "recipe" && !(_id in path("drafts.**")) && status in $statuses]'
    + RECIPE_PROJECTION
    + "}"
)

TIMESTAMP_FIELDS = ("createdAt", "updatedAt", "publishedAt", "cookTestedAt", "audioReviewedAt")


class ReleaseBlocked(Exception):
    def __init__(self, reasons):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def generate_release_id(now):
    return now.strftime("%Y-%m-%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def to_seconds(value):
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] if value.endswith("Z") else value
    if "." in text:
        text = text.split(".", 1)[0]
    if "+" in text[10:]:
        text = text[: text.index("+", 10)]
    return text + "Z"


def audio_id_prefix(recipe_id):
    digest = hashlib.sha256(str(recipe_id).encode("utf-8")).hexdigest()[:8]
    return f"{str(recipe_id)[:24]}-{digest}"


def to_contract(content, *, schema_version, locale):
    categories = []
    for raw in content.get("categories") or []:
        category = dict(raw)
        category["locale"] = locale
        category.setdefault("recipeIds", [])
        categories.append(category)

    recipes = []
    for raw in content.get("recipes") or []:
        recipe = dict(raw)
        recipe["schemaVersion"] = schema_version
        recipe["locale"] = locale
        for field in TIMESTAMP_FIELDS:
            recipe[field] = to_seconds(recipe.get(field))
        prefix = audio_id_prefix(recipe.get("id"))
        if isinstance(recipe.get("introSpeech"), dict):
            recipe["introSpeech"] = {**recipe["introSpeech"], "audioId": f"{prefix}-intro"}
        if isinstance(recipe.get("ingredientSpeech"), dict):
            recipe["ingredientSpeech"] = {
                **recipe["ingredientSpeech"],
                "audioId": f"{prefix}-ingr",
            }
        steps = []
        for step in recipe.get("steps") or []:
            if isinstance(step, dict):
                step = {**step, "audioId": f"{prefix}-s{step.get('order')}"}
            steps.append(step)
        recipe["steps"] = steps
        recipes.append(recipe)

    return {"categories": categories, "recipes": recipes}


def _speech_units(recipe):
    units = [
        (recipe["introSpeech"]["audioId"], recipe["introSpeech"]["speechText"]),
        (recipe["ingredientSpeech"]["audioId"], recipe["ingredientSpeech"]["speechText"]),
    ]
    for step in recipe["steps"]:
        units.append((step["audioId"], step["speechText"]))
    return units


def step1_snapshot_content(ctx, channel):
    return ctx.query_content(channel)


def step2_validate_content(content):
    errors = validate.content_errors(content)
    if errors:
        raise ReleaseBlocked(errors)


def step3_validate_gates(recipes):
    errors = validate.gate_errors(recipes)
    if errors:
        raise ReleaseBlocked(errors)


def step4_synthesize_audio(recipes, ctx):
    wav_by_id = {}
    for recipe in recipes:
        for audio_id, speech_text in _speech_units(recipe):
            normalized = audio.normalize_speech_text(speech_text)
            key = audio.cache_key(ctx.voice_version, ctx.model_revision, normalized)
            cached = ctx.cache_get(key)
            if cached is None:
                raw = ctx.synthesize(speech_text)
                problems = audio.verify(raw)
                if problems:
                    raise ReleaseBlocked([f"TTS 결과 {audio_id}: {p}" for p in problems])
                processed = audio.process(raw)
                ctx.cache_put(key, processed)
                cached = processed
            wav_by_id[audio_id] = cached
    return wav_by_id


def step5_verify_and_encode_audio(wav_by_id):
    errors = []
    for audio_id, wav_data in wav_by_id.items():
        errors.extend(f"오디오 {audio_id}: {msg}" for msg in audio.verify(wav_data))
    if errors:
        raise ReleaseBlocked(errors)

    encoded_by_id = {}
    for audio_id, wav_data in wav_by_id.items():
        encoded = audio.encode_to_mp4(wav_data)
        encoded_by_id[audio_id] = {
            "data": encoded,
            "sha256": canonical_json.sha256_hex(encoded),
            "bytes": len(encoded),
            "mimeType": "audio/mp4",
            "seconds": round(audio.probe_wav(wav_data)["duration_seconds"], 1),
        }
    return encoded_by_id


def step7_upload_audio(encoded_by_id, ctx):
    audio_manifest = {}
    for audio_id, entry in encoded_by_id.items():
        url = ctx.upload_asset(entry["data"], entry["mimeType"])
        audio_manifest[audio_id] = {
            "id": audio_id,
            "url": url,
            "sha256": entry["sha256"],
            "bytes": entry["bytes"],
            "mimeType": entry["mimeType"],
            "seconds": entry["seconds"],
        }
    return audio_manifest


def step6_serialize_bundle(content, audio_manifest, ctx, release_id):
    bundle = {
        "schemaVersion": ctx.schema_version,
        "releaseId": release_id,
        "locale": ctx.locale,
        "publishedAt": ctx.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "voiceVersion": ctx.voice_version,
        "categories": content["categories"],
        "recipes": content["recipes"],
        "audio": [audio_manifest[audio_id] for audio_id in sorted(audio_manifest)],
    }
    data = canonical_json.canonical_bytes(bundle)
    sha256 = canonical_json.sha256_hex(data)
    return bundle, data, sha256


def step7_upload_bundle(bundle_bytes, ctx):
    return ctx.upload_asset(bundle_bytes, "application/json")


def _served_errors(label, fetched, expected_bytes, expected_mime, expected_sha256):
    body, content_type = fetched
    errors = []
    if len(body) != expected_bytes:
        errors.append(f"{label}: 크기 {len(body)}바이트, 기록은 {expected_bytes}바이트")
    served_mime = (content_type or "").split(";")[0].strip().lower()
    if served_mime != expected_mime:
        errors.append(f"{label}: CDN이 {content_type!r}로 응답, 기록은 {expected_mime}")
    actual_sha256 = canonical_json.sha256_hex(body)
    if actual_sha256 != expected_sha256:
        errors.append(f"{label}: 해시 불일치 (기대 {expected_sha256}, 실제 {actual_sha256})")
    return errors


def step8_smoke_test(manifest, expected_bundle_sha256, ctx):
    manifest_errors = validate.manifest_schema_errors(manifest)
    if manifest_errors:
        raise ReleaseBlocked(manifest_errors)

    fetched = ctx.fetch(manifest["bundle"]["url"])
    errors = _served_errors(
        "bundle", fetched, manifest["bundle"]["bytes"], "application/json", expected_bundle_sha256
    )
    if errors:
        raise ReleaseBlocked([f"staging smoke test 실패: {err}" for err in errors])

    body, _ = fetched
    bundle_json = json.loads(body)
    bundle_errors = validate.validate_bundle(bundle_json)
    if bundle_errors:
        raise ReleaseBlocked([f"staging smoke test 실패: {err}" for err in bundle_errors])

    for asset in bundle_json.get("audio", []):
        errors = _served_errors(
            f"audio {asset['id']}", ctx.fetch(asset["url"]), asset["bytes"], asset["mimeType"], asset["sha256"]
        )
        if errors:
            raise ReleaseBlocked([f"staging smoke test 실패: {err}" for err in errors])


def step9_swap_pointer(channel, manifest, previous_active, ctx, actor):
    new_pointer = {"active": manifest, "previous": previous_active}
    ctx.audit({
        "actor": actor,
        "at": ctx.now(),
        "action": "publish",
        "channel": channel,
        "releaseId": manifest["releaseId"],
        "previousReleaseId": previous_active["releaseId"] if previous_active else None,
    })
    ctx.put_pointer(channel, new_pointer)
    return new_pointer


def publish(channel, job, ctx):
    pointer = ctx.get_pointer(channel) or {"active": None, "previous": None}
    active = pointer.get("active")
    if active is not None and active.get("sourceRevision") == job.get("revision"):
        logger.info("METRICS | action=skip_duplicate | channel=%s | revision=%s", channel, job.get("revision"))
        return pointer

    content = to_contract(
        step1_snapshot_content(ctx, channel),
        schema_version=ctx.schema_version,
        locale=ctx.locale,
    )
    if channel == "production":
        stamp = ctx.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        for recipe in content["recipes"]:
            recipe["publishedAt"] = recipe.get("publishedAt") or stamp
    step2_validate_content(content)
    if channel == "production":
        step3_validate_gates(content["recipes"])

    wav_by_id = step4_synthesize_audio(content["recipes"], ctx)
    encoded_by_id = step5_verify_and_encode_audio(wav_by_id)
    audio_manifest = step7_upload_audio(encoded_by_id, ctx)

    release_id = generate_release_id(ctx.now())
    bundle, bundle_bytes, bundle_sha256 = step6_serialize_bundle(content, audio_manifest, ctx, release_id)

    bundle_errors = validate.validate_bundle(bundle)
    if bundle_errors:
        raise ReleaseBlocked(bundle_errors)

    bundle_url = step7_upload_bundle(bundle_bytes, ctx)

    manifest = {
        "channel": channel,
        "releaseId": release_id,
        "publishedAt": bundle["publishedAt"],
        "schemaVersion": ctx.schema_version,
        "minimumAppVersion": ctx.minimum_app_version,
        "bundle": {"url": bundle_url, "sha256": bundle_sha256, "bytes": len(bundle_bytes)},
        "previousReleaseId": active["releaseId"] if active else None,
        "sourceRevision": job.get("revision"),
    }

    step8_smoke_test(manifest, bundle_sha256, ctx)

    new_pointer = step9_swap_pointer(channel, manifest, active, ctx, job.get("actor", "release-worker"))
    logger.info("METRICS | action=publish | channel=%s | releaseId=%s", channel, release_id)
    return new_pointer


def sanity_query(project_id, dataset, token, groq, params=None):
    query = {"query": groq}
    for key, value in (params or {}).items():
        query[f"${key}"] = json.dumps(value)
    url = f"https://{project_id}.api.sanity.io/{SANITY_API_VERSION}/data/query/{dataset}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())["result"]


def sanity_mutate(project_id, dataset, token, mutations):
    url = f"https://{project_id}.api.sanity.io/{SANITY_API_VERSION}/data/mutate/{dataset}"
    payload = json.dumps({"mutations": mutations}).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def sanity_upload_asset(project_id, dataset, token, data, content_type):
    url = f"https://{project_id}.api.sanity.io/{SANITY_API_VERSION}/assets/files/{dataset}"
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())["document"]["url"]


def sanity_cache_get(project_id, dataset, token, key):
    pointer = sanity_query(project_id, dataset, token, "*[_id == $id][0]", {"id": f"ttsCache.{key}"})
    if pointer is None:
        return None
    body, content_type = http_get(pointer["url"])
    if (content_type or "").split(";", 1)[0].strip().lower() != "audio/wav":
        raise ReleaseBlocked([f"TTS 캐시 {key}: WAV가 아닌 응답 {content_type!r}"])
    return body


def sanity_cache_put(project_id, dataset, token, key, data):
    url = sanity_upload_asset(project_id, dataset, token, data, "audio/wav")
    sanity_mutate(project_id, dataset, token, [{
        "createOrReplace": {"_id": f"ttsCache.{key}", "_type": "ttsCache", "url": url}
    }])


def sanity_preview_cache_get(project_id, dataset, token, key):
    return sanity_query(
        project_id,
        dataset,
        token,
        "*[_id == $id][0]",
        {"id": f"ttsCache.preview.{key}"},
    )


def sanity_preview_cache_put(project_id, dataset, token, key, entry):
    sanity_mutate(project_id, dataset, token, [{
        "createOrReplace": {
            "_id": f"ttsCache.preview.{key}",
            "_type": "ttsCache",
            **entry,
        }
    }])


def sanity_get_pointer(project_id, dataset, token, channel):
    doc = sanity_query(project_id, dataset, token, "*[_id == $id][0]", {"id": f"channelPointer.{channel}"})
    if doc is None:
        return {"active": None, "previous": None}
    return {"active": doc.get("active"), "previous": doc.get("previous")}


def sanity_put_pointer(project_id, dataset, token, channel, pointer):
    doc = {
        "_id": f"channelPointer.{channel}",
        "_type": "channelPointer",
        "channel": channel,
        "active": pointer["active"],
        "previous": pointer["previous"],
    }
    sanity_mutate(project_id, dataset, token, [{"createOrReplace": doc}])


# Must stay in step with apps/mobile/tool/build_seed_audio.py. The seed audio in
# the app and the audio this worker generates are the same voice, and a reader
# switching between them hears any difference immediately.
TTS_SPEAKER = "Sohee"
TTS_LANGUAGE = "Korean"
TTS_INSTRUCT = (
    "부엌에서 옆에 서서 요리를 알려 주는 사람처럼 따뜻하고 차분하게 읽어 주세요. "
    "재료 이름과 분량은 또박또박 발음하고, 쉼표에서 한 박자 쉬며, "
    "문장 끝은 부드럽게 내려 주세요. 뉴스나 안내 방송처럼 딱딱하게 읽지 마세요."
)
TTS_SAMPLING = {
    "temperature": 0.7,
    "top_p": 0.9,
    "subtalker_temperature": 0.7,
    "subtalker_top_p": 0.9,
}


def hf_synthesize(endpoint_url, token, speech_text):
    parameters = {
        "speaker": TTS_SPEAKER,
        "language": TTS_LANGUAGE,
        "instruct": TTS_INSTRUCT,
    }
    parameters.update(TTS_SAMPLING)
    payload = json.dumps(
        {"inputs": speech_text, "parameters": parameters}
    ).encode("utf-8")
    req = urllib.request.Request(
        endpoint_url, data=payload, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read(MAX_TTS_RESPONSE_BYTES + 1)
    if len(body) > MAX_TTS_RESPONSE_BYTES:
        raise ReleaseBlocked([f"TTS 응답이 {MAX_TTS_RESPONSE_BYTES}바이트를 넘음"])
    return body


def http_get(url):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return resp.read(), resp.headers.get("Content-Type")


def build_real_context():
    project_id = os.environ["SANITY_PROJECT_ID"]
    dataset = os.environ["SANITY_DATASET"]
    token = os.environ["SANITY_WRITE_TOKEN"]
    hf_endpoint = os.environ["HF_ENDPOINT_URL"]
    hf_token = os.environ["HF_TOKEN"]

    def query_content(channel):
        statuses = ["staged", "published"] if channel == "staging" else ["published"]
        result = sanity_query(project_id, dataset, token, CONTENT_QUERY, {"statuses": statuses})
        return {"categories": result.get("categories") or [], "recipes": result.get("recipes") or []}

    return types.SimpleNamespace(
        query_content=query_content,
        synthesize=lambda text: hf_synthesize(hf_endpoint, hf_token, text),
        cache_get=lambda key: sanity_cache_get(project_id, dataset, token, key),
        cache_put=lambda key, data: sanity_cache_put(project_id, dataset, token, key, data),
        preview_cache_get=lambda key: sanity_preview_cache_get(project_id, dataset, token, key),
        preview_cache_put=lambda key, entry: sanity_preview_cache_put(
            project_id, dataset, token, key, entry
        ),
        upload_asset=lambda data, content_type: sanity_upload_asset(project_id, dataset, token, data, content_type),
        fetch=http_get,
        get_pointer=lambda channel: sanity_get_pointer(project_id, dataset, token, channel),
        put_pointer=lambda channel, pointer: sanity_put_pointer(project_id, dataset, token, channel, pointer),
        audit=audit.write,
        now=lambda: datetime.now(timezone.utc),
        voice_version=os.environ.get("TTS_VOICE_VERSION", ""),
        model_revision=os.environ.get("TTS_MODEL_REVISION", ""),
        schema_version=1,
        locale="ko-KR",
        minimum_app_version=os.environ.get("MINIMUM_APP_VERSION", DEFAULT_MINIMUM_APP_VERSION),
    )


def handler(event, context):
    ctx = build_real_context()
    failures = []
    for record in event.get("Records", []):
        try:
            job = json.loads(record["body"])
            publish(job["channel"], job, ctx)
        except ReleaseBlocked as exc:
            logger.info("METRICS | action=blocked | reasons=%s", "; ".join(exc.reasons))
            failures.append({"itemIdentifier": record["messageId"]})
        except Exception:
            logger.exception("unhandled release error")
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
