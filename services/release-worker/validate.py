import json_schema


def schema_errors(bundle):
    return [f"스키마 오류: {err}" for err in json_schema.validate("bundle.schema.json", bundle)]


def manifest_schema_errors(manifest):
    return [f"스키마 오류: {err}" for err in json_schema.validate("manifest.schema.json", manifest)]


def content_schema_errors(content):
    errors = []
    for category in content.get("categories", []):
        errors.extend(f"스키마 오류: {err}" for err in json_schema.validate("category.schema.json", category))
    for recipe in content.get("recipes", []):
        errors.extend(f"스키마 오류: {err}" for err in json_schema.validate("recipe.schema.json", recipe))
    return errors


def _recipe_errors(recipe_id, recipe, audio_ids):
    errors = []
    ingredient_ids = set()
    group_orders = set()
    for group in recipe.get("ingredientGroups", []):
        order = group.get("order")
        if order in group_orders:
            errors.append(f"레시피 {recipe_id}: 재료 그룹 순서 중복 {order}")
        group_orders.add(order)
        for ingredient in group.get("ingredients", []):
            ingredient_id = ingredient.get("id")
            if ingredient_id in ingredient_ids:
                errors.append(f"레시피 {recipe_id}: 재료 ID 중복 {ingredient_id}")
            ingredient_ids.add(ingredient_id)

    steps = recipe.get("steps", [])
    step_ids = set()
    for i, step in enumerate(steps):
        step_id = step.get("id")
        if step_id in step_ids:
            errors.append(f"레시피 {recipe_id}: 단계 ID 중복 {step_id}")
        step_ids.add(step_id)
        if step.get("order") != i + 1:
            errors.append(f"레시피 {recipe_id} 단계[{i}]: 순서 값은 {i + 1}이어야 함 (배열 순서가 조리 순서)")
        for ingredient_id in step.get("ingredientIds", []):
            if ingredient_id not in ingredient_ids:
                errors.append(f"레시피 {recipe_id} 단계 {step_id}: 존재하지 않는 재료 ID 참조 {ingredient_id}")
        if audio_ids is not None and step.get("audioId") not in audio_ids:
            errors.append(f"레시피 {recipe_id} 단계 {step_id}: 존재하지 않는 오디오 ID 참조 {step.get('audioId')}")

    if audio_ids is not None:
        for field in ("introSpeech", "ingredientSpeech"):
            speech = recipe.get(field) or {}
            if speech.get("audioId") not in audio_ids:
                errors.append(f"레시피 {recipe_id} {field}: 존재하지 않는 오디오 ID 참조 {speech.get('audioId')}")

    return errors


def content_reference_errors(content):
    errors = []
    recipes = content.get("recipes", [])
    categories = content.get("categories", [])

    recipe_ids = set()
    for recipe in recipes:
        recipe_id = recipe.get("id")
        if recipe_id in recipe_ids:
            errors.append(f"레시피 ID 중복: {recipe_id}")
        recipe_ids.add(recipe_id)
        errors.extend(_recipe_errors(recipe_id, recipe, audio_ids=None))

    category_ids = set()
    for category in categories:
        category_id = category.get("id")
        if category_id in category_ids:
            errors.append(f"카테고리 ID 중복: {category_id}")
        category_ids.add(category_id)
        for recipe_id in category.get("recipeIds", []):
            if recipe_id not in recipe_ids:
                errors.append(f"카테고리 {category_id}: 존재하지 않는 레시피 ID 참조 {recipe_id}")

    for recipe in recipes:
        for category_id in recipe.get("categories", []):
            if category_id not in category_ids:
                errors.append(f"레시피 {recipe.get('id')}: 존재하지 않는 카테고리 ID 참조 {category_id}")

    return errors


def content_errors(content):
    errors = content_schema_errors(content)
    if errors:
        return errors
    return content_reference_errors(content)


def cross_reference_errors(bundle):
    errors = []
    audio_ids = set()
    for asset in bundle.get("audio", []):
        asset_id = asset.get("id")
        if asset_id in audio_ids:
            errors.append(f"오디오 ID 중복: {asset_id}")
        audio_ids.add(asset_id)

    recipes = bundle.get("recipes", [])
    recipe_ids = set()
    for recipe in recipes:
        recipe_id = recipe.get("id")
        if recipe_id in recipe_ids:
            errors.append(f"레시피 ID 중복: {recipe_id}")
        recipe_ids.add(recipe_id)
        if recipe.get("schemaVersion") != bundle.get("schemaVersion"):
            errors.append(f"레시피 {recipe_id}: schemaVersion이 번들과 다름")
        if recipe.get("locale") != bundle.get("locale"):
            errors.append(f"레시피 {recipe_id}: locale이 번들과 다름")
        errors.extend(_recipe_errors(recipe_id, recipe, audio_ids))

    category_ids = set()
    for category in bundle.get("categories", []):
        category_id = category.get("id")
        if category_id in category_ids:
            errors.append(f"카테고리 ID 중복: {category_id}")
        category_ids.add(category_id)
        for recipe_id in category.get("recipeIds", []):
            if recipe_id not in recipe_ids:
                errors.append(f"카테고리 {category_id}: 존재하지 않는 레시피 ID 참조 {recipe_id}")

    for recipe in recipes:
        for category_id in recipe.get("categories", []):
            if category_id not in category_ids:
                errors.append(f"레시피 {recipe.get('id')}: 존재하지 않는 카테고리 ID 참조 {category_id}")

    return errors


def validate_bundle(bundle):
    errors = schema_errors(bundle)
    if errors:
        return errors
    return cross_reference_errors(bundle)


def gate_errors(recipes):
    errors = []
    for recipe in recipes:
        recipe_id = recipe.get("id")
        if recipe.get("rightsStatus") != "approved":
            errors.append(f"레시피 {recipe_id}: 권리 상태가 승인되지 않음 (rightsStatus={recipe.get('rightsStatus')})")
        if not recipe.get("cookTestedAt"):
            errors.append(f"레시피 {recipe_id}: 조리 테스트 기록(cookTestedAt) 누락")
        if not recipe.get("audioReviewedAt"):
            errors.append(f"레시피 {recipe_id}: 오디오 검수 기록(audioReviewedAt) 누락")
        for source in recipe.get("sources", []):
            if source.get("rightsStatus") != "approved":
                errors.append(
                    f"레시피 {recipe_id}: 출처 권리 상태가 승인되지 않음 "
                    f"({source.get('titleAtReview')}, rightsStatus={source.get('rightsStatus')})"
                )
    return errors
