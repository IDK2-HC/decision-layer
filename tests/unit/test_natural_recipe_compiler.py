from pathlib import Path

import pytest

from decision_layer.core.models import AgentSelectionChoice, CallerInfo, DatasetSpec, Filter, PlanStep, Recipe, TimeScope
from decision_layer.i18n import reset_locale, set_locale
from decision_layer.recipes.compiler import compile_recipe, verify_identity
from decision_layer.recipes.drift import RecipeDrift, check_catalog, check_model, impact
from decision_layer.runs.skills import SkillFinishRequest, SkillQueryRequest
from tests.support.api import client
from tests.support.semantic import AMOUNT, CAT, CHANNEL, CREDS, DT, Q2, Q3, RR
from tests.unit.test_mixed_handoffs import setup


def _natural(engine, existing: str, **changes) -> Recipe:
    return engine.recipes.get(existing).model_copy(update={
        "authoring": "natural", "name": "natural-meeting", "title": "Natural meeting", "status": "draft", **changes,
    })


async def test_natural_compile_freezes_bindings_and_explains_filter_contamination(tmp_path, cube_meta):
    engine, name = setup(tmp_path, cube_meta)
    try:
        natural = _natural(engine, name)
        valid = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert valid["status"] == "valid", valid
        assert [(e["from_step_id"], e["to_step_id"]) for e in valid["plan"]["handoffs"]] == [
            ("rank", "qualify"), ("qualify", "trace"), ("trace", "price"),
        ]
        assert len(valid["plan"]["steps"][1]["queries"]) == 3
        checked = Recipe.model_validate(valid["recipe"])
        verify_identity(checked, engine.registry)
        engine.recipes.save(checked, None)
        verify_identity(engine.recipes.get(checked.name, include_drafts=True), engine.registry)

        contaminated = "품목 전체 비교에도 제품코드 10720 필터를 적용한다."
        natural.steps[1] = natural.steps[1].model_copy(update={"purpose": contaminated})
        for locale, suggestion in (("en", "only to identify"), ("ko", "확인할 때만")):
            locale_token = set_locale(locale)
            try:
                invalid = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
            finally:
                reset_locale(locale_token)
            assert invalid["status"] == "blocked"
            diag = invalid["diagnostics"][0]
            assert diag["step_id"] == "qualify" and diag["code"] == "WHOLE_GROUP_CANDIDATE_FILTER"
            assert diag["excerpt"] == contaminated and suggestion in diag["suggestion"]
            assert not invalid["recipe"]

        natural.steps[1] = checked.steps[1]
        natural.steps[3] = natural.steps[3].model_copy(update={
            "params": {"targets": [{"product": "B", "customer": "BOGUS"}]},
        })
        pairs = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert pairs["status"] == "blocked"
        assert pairs["diagnostics"][0]["code"] == "RESULT_ROWS_MUST_STAY_PAIRED"

        natural.steps[3] = checked.steps[3]
        natural.semantic_scope.required_filters = [Filter(member=CAT, operator="equals", values=["B"])]
        invalid = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert invalid["status"] == "blocked"
        assert invalid["diagnostics"][0]["code"] == "WHOLE_GROUP_CANDIDATE_FILTER"
    finally:
        engine.jobs.shutdown()


async def test_protected_skill_blocks_wrong_query_before_cube_attempt(tmp_path, cube_meta, isolated_plain):
    engine, name = setup(tmp_path, cube_meta)
    for order in engine.provider.orders:
        if order[CAT] == "B":
            order[CHANNEL] = "app"
    caller = CallerInfo(subject="analyst")
    try:
        checked = await compile_recipe(_natural(engine, name), engine.registry, engine.provider, CREDS)
        draft = Recipe.model_validate(checked["recipe"])
        engine.recipes.save(draft, None)
        engine.recipes.publish(draft.name, draft.version)
        scope = {"date_range": Q3}
        run = await engine.start(CREDS, caller, recipe=draft.name, question="Prepare the meeting", scope=scope)
        choice = next(iter(run.awaiting_wiring["selections"]))
        run, _ = await engine.step(CREDS, caller, run.id, PlanStep(id="qualify", method="test.qualify_products"),
                                   selection_choices={choice: AgentSelectionChoice(ranks=[1], reason="The top group grew.")})

        def request(query_id, dimensions, filters, period=Q3, role="current"):
            return SkillQueryRequest(id=query_id, purpose=query_id, period_role=role, spec=DatasetSpec(
                grain="aggregate", measures=[AMOUNT], dimensions=dimensions, filters=filters,
                time=TimeScope(dimension=DT, date_range=period), limit_rows=50,
            ))

        candidate = Filter(member=CAT, operator="equals", values=["B"])
        expected_part = Filter(member=CHANNEL, operator="equals", values=["app"])
        _, lookup = await engine.skill_query(CREDS, caller, run.id, "qualify", request("lookup", [CAT, CHANNEL], [candidate]))
        assert lookup.status == "success", lookup.error
        before = len((await engine.store.get(run.id)).query_attempts)
        for invalid in (
            request("leaked_candidate", [CHANNEL], [expected_part, candidate]),
            request("wrong_grain", [CHANNEL, CAT], [expected_part]),
            request("unknown_part", [CHANNEL], [Filter(member=CHANNEL, operator="equals", values=["unexpected"])]),
        ):
            _, stopped = await engine.skill_query(CREDS, caller, run.id, "qualify", invalid)
            assert stopped.status == "failed", stopped
            assert len((await engine.store.get(run.id)).query_attempts) == before
        for valid in (
            request("current_group", [CHANNEL], [expected_part]),
            request("previous_group", [CHANNEL], [expected_part], Q2, "comparison"),
        ):
            _, observed = await engine.skill_query(CREDS, caller, run.id, "qualify", valid)
            assert observed.status == "success", observed.error
        done = await engine.finish_skill(CREDS, caller, run.id, "qualify", SkillFinishRequest(
            reason="Confirmed the chosen product and compared its whole group.",
            outputs={"qualified_products": {"fields": {"product": CAT, "group": CHANNEL},
                                            "rows": [{"product": "B", "group": "app", "evidence": "Observed group membership"}]}},
        ))
        assert done.status == "completed"
        assert all(item.result.status == "success" for item in done.steps)
        assert done.steps[-1].input_resolutions[0]["source"]["step_id"] == "trace"
    finally:
        engine.jobs.shutdown()


async def test_model_drift_is_dependency_scoped_and_fails_closed(tmp_path, cube_meta, monkeypatch):
    import json

    engine, name = setup(tmp_path, cube_meta)
    try:
        manifest = Path(tmp_path) / "cube-model.json"
        manifest.write_text(json.dumps({"revision": "a", "members": {"ecom_order": "definition-a", "ecom_product": "products"}}))
        monkeypatch.setenv("DL_CUBE_MODEL_MANIFEST", str(manifest))
        compiled = await compile_recipe(_natural(engine, name), engine.registry, engine.provider, CREDS)
        assert compiled["status"] == "valid", compiled
        recipe = Recipe.model_validate(compiled["recipe"])
        catalog = await engine.provider.discover(CREDS)
        cosmetics = catalog.model_copy(update={"objects": [member.model_copy(update={"title": "New title"}) for member in catalog.objects]})
        check_catalog(recipe, cosmetics)

        harmless = {"revision": "b", "members": {"ecom_order": "definition-a", "ecom_product": "products", "unused": "changed"}}
        manifest.write_text(json.dumps(harmless))
        assert impact([recipe], harmless) == []
        check_model(recipe, harmless)

        incompatible = {"revision": "c", "members": {"ecom_order": "definition-b", "ecom_product": "products"}}
        manifest.write_text(json.dumps(incompatible))
        assert impact([recipe], incompatible)[0]["state"] == "review"
        with pytest.raises(RecipeDrift, match="Save the Recipe again"):
            check_catalog(recipe, catalog)
    finally:
        engine.jobs.shutdown()


@pytest.mark.usefixtures("query_methods")
def test_natural_rest_saves_three_thousand_instruction_characters(cube_meta, tmp_path):
    c = client(cube_meta, secret="s", recipes_dir=str(tmp_path))
    lead = "평가 기간 추이를 비교한다. "
    wording = lead + "가" * (3_000 - len(lead))
    instruction = wording + "\n\n@ecom_order.return_rate"
    draft = {
        "name": "long-instruction", "title": "Long instruction", "description": "Inspect the trend",
        "version": "1.0.0", "authoring": "natural", "mode": "pipeline",
        "steps": [{"id": "trend", "method": "test.series", "purpose": instruction,
                   "field_refs": [RR], "bindings": {"metric": RR}, "params": {"granularity": "month"}}],
    }
    saved = c.put("/recipes/long-instruction", json={"recipe": draft})
    assert saved.status_code == 200, saved.json()
    stored = c.get("/recipes/long-instruction").json()
    assert stored["steps"][0]["purpose"] == instruction
    assert stored["steps"][0]["field_refs"] == [RR]
    assert stored["steps"][0]["bindings"] == {"metric": RR}

    draft["steps"][0]["purpose"] = "가" + instruction
    invalid = c.put("/recipes/long-instruction", json={"recipe": draft, "base_version": "1.0.0"})
    assert invalid.status_code == 422, invalid.json()
    assert "3,000 text characters" in invalid.text
    draft["steps"][0]["purpose"] = wording[:-1] + " @123456789"
    invalid = c.post("/recipes:compile", json={"recipe": draft})
    assert invalid.status_code == 422 and "3,000 text characters" in invalid.text
    for unresolved in ("@not_available.unknown", "@ecom_order.return_rateX"):
        draft["steps"][0]["purpose"] = wording[:-3] + " " + unresolved
        invalid = c.post("/recipes:compile", json={"recipe": draft})
        assert invalid.status_code == 200 and invalid.json()["status"] == "blocked"
        assert invalid.json()["diagnostics"][0]["code"] == "INSTRUCTION_TOO_LONG"
    draft["steps"][0]["purpose"] = wording[:-3] + " @ecom_order.return_rate.x"
    invalid = c.post("/recipes:compile", json={"recipe": draft})
    assert invalid.status_code == 422 and "3,000 text characters" in invalid.text
    valid = c.post("/recipes:compile", json={"recipe": draft | {"steps": [
        draft["steps"][0] | {"purpose": "평가 기간 추이를 비교한다. @ecom_order.return_rate."},
    ]}})
    assert valid.json()["status"] == "valid", valid.json()
    for text in ("@ecom_order.return_rate.x", "@ecom_order.return_rate. @ecom_order.return_rate.x"):
        draft["steps"][0]["purpose"] = "평가 기간 추이를 비교한다. " + text
        invalid = c.post("/recipes:compile", json={"recipe": draft})
        assert invalid.json()["status"] == "needs_input", invalid.json()
        assert invalid.json()["diagnostics"][0]["code"] == "MEMBER_NEEDS_EXACT_REFERENCE"
    assert c.get("/recipes/long-instruction").json() == stored
    assert c.get("/runs").json() == []
    assert c.app.state.provider.client.loads == c.app.state.provider.client.sqls == []


@pytest.mark.usefixtures("query_methods")
def test_natural_rest_save_compiles_proposal_without_running_and_preview_is_independent(cube_meta, tmp_path):
    import json

    c = client(cube_meta, secret="s", recipes_dir=str(tmp_path))
    draft = {
        "name": "natural-trend", "title": "Natural trend", "description": "Inspect the trend",
        "version": "1.0.0", "authoring": "natural", "mode": "pipeline",
        "steps": [{"id": "trend", "method": "test.series", "purpose": "평가 기간 @ecom_order.return_rate 추이를 비교한다.",
                   "params": {"granularity": "month"}}],
    }
    transport = c.app.state.provider.client
    parsed = c.post("/recipes:parse", json={"yaml": json.dumps(draft)})
    assert parsed.status_code == 200, parsed.json()
    assert not parsed.json()["steps"][0]["bindings"]
    assert c.get("/recipes").json() == []
    assert c.get("/runs").json() == []
    assert transport.loads == transport.sqls == []
    saved = c.put("/recipes/natural-trend", json={"recipe": parsed.json()})
    assert saved.status_code == 200, saved.json()
    assert saved.json()["status"] == "published"
    assert saved.json()["steps"][0]["bindings"] == {"metric": RR}
    assert saved.json()["handoffs"] == saved.json()["compiled_plan"]["handoffs"]
    assert c.get("/recipes/natural-trend").json() == saved.json()
    assert c.get("/runs").json() == []
    assert transport.loads == transport.sqls == []

    tampered = saved.json()
    tampered["steps"][0]["purpose"] += " Changed after compilation."
    preview = {"recipe": tampered, "step_index": 0, "scope": {"date_range": Q3}}
    assert c.post("/recipes:preview", json=preview).status_code == 409
    assert transport.loads == []
    preview["recipe"] = saved.json()
    checked = c.post("/recipes:preview", json=preview)
    assert checked.status_code == 200, checked.json()
    assert checked.json()["status"] == "completed" and checked.json()["preview"]
    assert transport.loads
    assert c.get("/recipes/natural-trend").json() == saved.json()


@pytest.mark.usefixtures("query_methods")
def test_save_preserves_versions_and_runs_and_ignores_legacy_working_draft(cube_meta, tmp_path):
    c = client(cube_meta, secret="s" * 32, recipes_dir=str(tmp_path))
    authored = {
        "name": "weekly-trend", "title": "Weekly trend", "description": "Sales summary",
        "version": "2.1.0", "authoring": "natural", "mode": "pipeline",
        "routing": {"objective": "Sales summary", "use_for": ["Weekly sales", "Weekly sales"],
                    "do_not_use_for": ["Market analysis", "Market analysis"]},
        "steps": [{"id": "trend", "method": "test.series",
                   "purpose": "Compare @ecom_order.return_rate during the evaluation period.",
                   "params": {"granularity": "month"}}],
    }
    origin = c.put("/recipes/weekly-trend", json={"recipe": authored})
    assert origin.status_code == 200, origin.json()
    baseline = origin.json()
    assert baseline["version"] == "2.1.0"
    assert baseline["routing"] == {"objective": "", "use_for": ["Weekly sales"], "do_not_use_for": ["Market analysis"]}
    prior = c.post("/runs", json={"recipe": "weekly-trend@2.1.0", "scope": {"date_range": Q3}})
    assert prior.status_code == 200 and prior.json()["status"] == "completed", prior.json()
    draft = {**authored, "version": "2.1.1", "status": "draft", "title": "Abandoned draft"}
    legacy = c.post("/recipes:compile", json={"recipe": draft}).json()
    assert legacy["status"] == "valid", legacy
    from decision_layer.recipes.loader import RecipeStore
    RecipeStore(tmp_path, "cube", "local").save(Recipe.model_validate(legacy["recipe"]), "2.1.0")
    assert c.get("/recipes/weekly-trend/edit").json() == baseline
    assert len(c.get("/recipes").json()) == 1
    assert c.get("/recipes/weekly-trend", params={"version": "2.1.1"}).status_code == 404
    transport = c.app.state.provider.client
    prior_query_count = len(transport.loads)
    invalid = {**authored, "steps": [{**authored["steps"][0], "purpose": "Compare @ecom_order.unknown_member."}]}
    blocked = c.put("/recipes/weekly-trend", json={"recipe": invalid, "base_version": "2.1.0"})
    assert blocked.status_code == 422 and blocked.json()["error"]["details"]["diagnostics"], blocked.json()
    assert c.get("/recipes/weekly-trend").json() == baseline
    update = {"recipe": {**authored, "title": "Updated weekly trend"}, "base_version": "2.1.0", "note": "Clarify title"}
    changed = c.put("/recipes/weekly-trend", json=update)
    assert changed.status_code == 200, changed.json()
    assert changed.json()["version"] == "2.1.2"
    assert c.get("/recipes/weekly-trend").json() == changed.json()
    assert c.get("/recipes/weekly-trend", params={"version": "2.1.0"}).json() == baseline
    history = c.get("/recipes/weekly-trend/history").json()
    assert [(entry["action"], entry["version"]) for entry in history] == [("publish", "2.1.2"), ("publish", "2.1.0")]
    assert history[0]["note"] == "Clarify title"
    assert c.put("/recipes/weekly-trend", json=update).status_code == 409
    assert c.delete("/recipes/weekly-trend", params={"base_version": "2.1.0"}).status_code == 409
    assert c.delete("/recipes/weekly-trend", params={"base_version": "2.1.2"}).status_code == 204
    reread = c.get(f"/runs/{prior.json()['id']}").json()
    assert reread.pop("verified_checks")
    assert isinstance(reread.pop("unverified_or_missing"), list)
    assert reread == prior.json()
    assert len(transport.loads) == prior_query_count


async def test_checked_handoffs_follow_the_receiving_instruction(tmp_path, cube_meta):
    engine, name = setup(tmp_path, cube_meta)
    try:
        natural = _natural(engine, name)
        receiver = natural.steps[1]
        natural.steps[1] = receiver.model_copy(update={"purpose": receiver.purpose + "\n[[step:rank]]"})
        linked = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert linked["status"] == "valid", linked
        expected = linked["recipe"]["compiled_plan"]["handoffs"]
        assert expected == linked["plan"]["handoffs"]
        assert any(link["from_step_id"] == "rank" and link["to_step_id"] == "qualify" for link in expected)
        natural.steps[1] = receiver.model_copy(update={"purpose": receiver.purpose + "\n[[no-step-result]]"})
        unlinked = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert unlinked["status"] == "needs_input", unlinked
        assert any(item["step_id"] == "qualify" and item["code"] == "REQUIRED_INPUT_UNRESOLVED"
                   for item in unlinked["diagnostics"])
        natural.steps[1] = receiver.model_copy(update={
            "purpose": receiver.purpose + "\n[[no-step-result]]",
            "params": {**receiver.params, "candidate_filters": {"source": "step", "step_id": "rank"}},
        })
        conflicted = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert conflicted["status"] == "blocked", conflicted
        assert any(item["step_id"] == "qualify" and item["code"] == "HANDOFF_INPUT_CONFLICT"
                   for item in conflicted["diagnostics"])
        natural.steps[1] = receiver.model_copy(update={"purpose": receiver.purpose + "\n[[step:trace]]"})
        forward = await compile_recipe(natural, engine.registry, engine.provider, CREDS)
        assert forward["status"] == "blocked", forward
        assert any(item["step_id"] == "qualify" and item["code"] == "HANDOFF_SOURCE_NOT_EARLIER"
                   for item in forward["diagnostics"])
    finally:
        engine.jobs.shutdown()


@pytest.mark.usefixtures("query_methods")
def test_multiple_compatible_mentions_are_an_inline_clarification(cube_meta):
    c = client(cube_meta, secret="s")
    draft = {
        "name": "ambiguous-trend", "title": "Trend", "description": "test",
        "version": "1.0.0", "status": "draft", "authoring": "natural", "mode": "pipeline",
        "steps": [{"id": "trend", "method": "test.series", "purpose": "평가 기간 @ecom_order.return_rate와 @ecom_order.count를 비교한다."}],
    }
    response = c.post("/recipes:compile", json={"recipe": draft}).json()
    assert response["status"] == "needs_input", response
    choices = response["diagnostics"][0]
    assert choices["code"] == "BINDING_AMBIGUOUS" and choices["step_id"] == "trend"
    assert len(choices["candidates"]) == 2


def test_release_gate_tracks_transitive_dependencies_and_writes_only_safe_candidate(tmp_path, capsys, monkeypatch):
    import json
    import sys

    import yaml

    from decision_layer.recipes.model_release import build_model_manifest, main

    models = tmp_path / "model"
    models.mkdir()
    model = models / "sales.yml"
    model.write_text("""
cubes:
  - name: order_fact
    sql: SELECT * FROM orders
    joins:
      - name: product
        relationship: many_to_one
        sql: "{CUBE}.product_code = {product}.code"
  - name: product
    title: Products
    sql: SELECT * FROM products
  - name: independent
    sql: SELECT * FROM events
""".strip())
    draft_models = models / ".draft"
    draft_models.mkdir()
    (draft_models / "sales.yml").write_text(model.read_text().replace("FROM products", "FROM draft_products"))
    config = tmp_path / "cube-config.js"
    config.write_text("module.exports = {};\n")
    initial = build_model_manifest(models, configuration=[config])
    store = tmp_path / "recipes"
    store.mkdir()
    ref = "cube://local/order_fact/count"
    document = {"name": "orders", "version": "1.0.0", "status": "published", "compiled_plan": {
        "fingerprint": "fixture", "methods": {}, "semantic_members": {ref: "meta"},
        "model_members": {ref: initial["members"]["order_fact"]}, "model_revision": initial["revision"],
    }}
    (store / "orders@1.0.0.yaml").write_text(yaml.safe_dump(document))
    output = tmp_path / "candidate.json"
    args = ["release", str(models), "--recipes", str(store), "--output", str(output)]
    monkeypatch.setattr(sys, "argv", [*args, "--require-recipe", "orders@1.0.0"])
    assert main() == 2
    assert not output.exists()
    assert len(json.loads(capsys.readouterr().out)["affected"]) == 1
    args += ["--config", str(config)]
    monkeypatch.setattr(sys, "argv", [*args, "--require-recipe", "orders@1.0.0"])
    model.write_text(model.read_text().replace("Products", "Products updated")
                     .replace("FROM events", "FROM other_events"))
    assert main() == 0
    accepted = json.loads(output.read_text())
    assert accepted["members"]["order_fact"] == initial["members"]["order_fact"]
    assert accepted["members"]["independent"] != initial["members"]["independent"]
    capsys.readouterr()
    model.write_text(model.read_text().replace("FROM products", "FROM restricted_products"))
    assert main() == 2
    report = json.loads(capsys.readouterr().out)
    assert report["affected"] == [{"recipe": "orders", "version": "1.0.0", "state": "review", "members": [ref]}]
    assert report["checked_recipe_count"] == 1
    assert json.loads(output.read_text()) == accepted

    installed = tmp_path / "installed.json"
    installed.write_text(json.dumps(accepted))
    monkeypatch.setattr(sys, "argv", [*args, "--require-recipe", "orders@1.0.0", "--expected-manifest", str(installed)])
    assert main() == 3
    assert json.loads(capsys.readouterr().out)["matches_expected_manifest"] is False
    assert json.loads(output.read_text()) == accepted

    model.write_text(model.read_text().replace("FROM restricted_products", "FROM products"))
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["matches_expected_manifest"] is True

    monkeypatch.setattr(sys, "argv", [*args, "--require-recipe", "orders@2.0.0"])
    assert main() == 3
    assert json.loads(capsys.readouterr().out)["missing_required_recipes"] == ["orders@2.0.0"]
    assert json.loads(output.read_text()) == accepted
