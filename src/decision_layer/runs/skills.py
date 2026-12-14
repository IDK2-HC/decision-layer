"""Agent-driven Skill steps with recorded, governed queries and evidence-bound exports.

No Markdown interpreter or hidden analytic Python implementation. The client agent
chooses queries; this module enforces the shared scope and records what ran.
"""
from ..i18n import _
from ..methods.context import QueryBudgetExceeded
from datetime import datetime, timezone
from typing import Any, Literal
import math

from pydantic import BaseModel, ConfigDict, Field
from ..core.models import (Artifact, ArtifactColumn, DatasetSpec, Filter, Provenance, Result,
    SelectionCandidate, SelectionCondition, SelectionOutput, SkillQueryRecord, ValidationResult, ExecutionAuthor)
from ..core.errors import DecisionLayerError
from ..methods import InvalidBinding


def now():
    return datetime.now(timezone.utc)


class SkillQueryRequest(BaseModel):
    author: ExecutionAuthor | None = None
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    purpose: str = Field(min_length=1, max_length=600)
    spec: DatasetSpec
    period_role: Literal["current", "comparison"] = "current"


class SkillSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query_id: str
    row: int = Field(ge=0)
    dimension: str
    reason: str = Field(min_length=1, max_length=600)


class SkillOutputRows(BaseModel):
    """One declared output, filled by the agent (ADR-168). `fields` names the queried semantic field
    of each key; every key value must appear in that field's returned rows."""
    model_config = ConfigDict(extra="forbid")
    fields: dict[str, str]
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=200)


class SkillFinishRequest(BaseModel):
    author: ExecutionAuthor | None = None
    model_config = ConfigDict(extra="forbid")
    status: Literal["completed", "refused"] = "completed"
    reason: str = Field(min_length=1, max_length=1200)
    selection: SkillSelection | None = None
    outputs: dict[str, SkillOutputRows] = Field(default_factory=dict)


def active(run, step_id):
    if run.status != "open" or run.active_skill_step != step_id:
        raise InvalidBinding(_("This is not the active Skill step."))
    record = next((r for r in run.steps if r.step.id == step_id), None)
    if not record or not record.skill or record.skill.status != "awaiting_agent":
        raise InvalidBinding(_("The Skill step is not awaiting an agent."))
    return record


def fixed_skill_dataset(run, record, request):
    contract = record.skill.manifest.skill_dataset
    bindings = record.step.bindings
    params = record.step.params
    dates = (params.get("comparison") if contract.period_role == "comparison" else
             run.scope_resolution.get("evaluation_week") or run.plan.scope.get("date_range"))
    inherited = [Filter.model_validate(value) for value in [*run.plan.scope.get("filters", []), *params.get("filters", [])]]
    inherited.extend(Filter(member=value["member"], operator="equals", values=[value["value"]])
                     for value in params.get("population", []))
    spec = request.spec
    if (not dates or request.period_role != contract.period_role or not spec.time or spec.grain != "aggregate"
            or spec.entity or spec.order or spec.limit_rows != contract.limit_rows
            or spec.measures != [bindings[name] for name in contract.measures]
            or spec.dimensions != [bindings[name] for name in contract.dimensions]
            or spec.time.dimension != bindings[contract.date_role] or spec.time.granularity != contract.granularity
            or spec.time.date_range != tuple(dates) or spec.filters != inherited):
        raise InvalidBinding(_("Use the complete declared dataset without additional filters."))


def full_skill_outputs(outputs, source, bindings):
    for name, output in outputs.items():
        keys = tuple(output.fields)
        if any(key in bindings and output.fields[key] != bindings[key] for key in keys):
            raise InvalidBinding(_("Use the field bound to each declared output key."))
        observed = {tuple(row.get(output.fields[key]) for key in keys) for row in source.result.primary.data}
        exported = {tuple(row[key] for key in keys) for row in output.rows}
        if exported != observed or len(output.rows) != len(observed):
            raise InvalidBinding(_("Include every observed key exactly once in {name}.", name=name))


async def query(engine, creds, run, step_id, req, author=None):
    record = active(run, step_id)
    previous = next((q for q in record.skill.queries if q.id == req.id), None)
    if previous:
        if previous.spec != req.spec or previous.purpose != req.purpose or previous.period_role != req.period_role:
            raise InvalidBinding(_("Query ID already records a different request."))
        return previous
    contract = record.skill.manifest.skill_dataset
    if contract:
        if record.skill.queries and any(attempt.step_id == step_id and (attempt.label or "").startswith("skill:")
                                         for attempt in run.query_attempts):
            raise InvalidBinding(_("This Skill already attempted its declared dataset."))
        fixed_skill_dataset(run, record, req)
    if len(record.skill.queries) >= 12:
        raise InvalidBinding(_("This Skill step reached its 12 query-attempt limit."))
    item = SkillQueryRecord(**req.model_dump(exclude={"author"}), author=author or req.author)
    record.skill.queries.append(item)
    await engine.store.save(run)
    ctx = None
    try:
        ctx = await engine._context(creds, run)
        ctx.step_id = step_id
        spec = req.spec
        if spec.grain != "aggregate" or spec.entity:
            raise InvalidBinding(_("Skill queries use aggregate Cube reads; use a registered Python Method for entity analysis."))
        if not spec.measures or spec.limit_rows is None or not 1 <= spec.limit_rows <= min(1000, engine.policy.max_result_rows):
            raise InvalidBinding(_("Select measures and an explicit row limit between 1 and the server limit (at most 1000)."))
        if not spec.time or not spec.time.date_range:
            raise InvalidBinding(_("Skill queries require an explicit period and time dimension."))
        # Inside a Recipe the Run's scope covers the earlier periods its steps read; "current" is the
        # period the Run analyzes (ADR-167).
        current = run.scope_resolution.get("evaluation_week") or run.plan.scope.get("date_range")
        expected = tuple(current or ()) if req.period_role == "current" else tuple(record.step.params.get("comparison") or ())
        if not expected or tuple(spec.time.date_range) != expected:
            raise InvalidBinding(_("Query dates must equal the Run period, or the Skill's explicitly bound comparison period."))
        if run.plan.scope.get("time_dimension") and spec.time.dimension != run.plan.scope['time_dimension']:
            raise InvalidBinding(_("Query time dimension must match the Run scope."))
        manifest = record.skill.manifest
        allowed = set()
        for name, role in manifest.roles.items():
            if role.kind == "measure":
                value = record.step.bindings.get(name, [])
                allowed.update([value] if isinstance(value, str) else value)
        for ref in list(allowed):
            count = ctx.obj(ref).count_measure
            if count: allowed.add(count)
        if not set(spec.measures) <= allowed:
            raise InvalidBinding(_("Skill queries must use their bound metrics or provider-declared count measures."))
        for condition in record.step.params.get("population", []):
            required = Filter(member=condition['member'], operator="equals", values=[condition['value']])
            if required not in spec.filters:
                raise InvalidBinding(_("Query omitted the population inherited by this Skill step."))
        for raw_filter in record.step.params.get("filters", []):
            if Filter.model_validate(raw_filter) not in spec.filters:
                raise InvalidBinding(_("Query omitted inherited filters."))
        if run.recipe_snapshot and run.recipe_snapshot.authoring == "natural":
            from ..recipes.compiler import verify_skill_query

            inherited = [*ctx.scope.filters, *(Filter.model_validate(value) for value in record.step.params.get("filters", [])),
                         *(Filter(member=value['member'], operator="equals", values=[value['value']])
                           for value in record.step.params.get("population", []))]
            verify_skill_query(record, inherited, req)
        dataset = await ctx.dataset(spec, with_sql=True, label=f"skill:{req.id}")
        if contract and (not dataset.provenance or any(q.retrieval_complete is not True for q in dataset.provenance)):
            raise InvalidBinding(_("Complete retrieval of the declared dataset could not be verified."))
        columns = [ArtifactColumn(name=c.ref, ref=c.ref, role=c.role, granularity=c.granularity) for c in dataset.columns]
        rows = [dict(zip([c.ref for c in dataset.columns], row)) for row in dataset.rows]
        refs = list(dict.fromkeys([*spec.measures,*spec.dimensions, spec.time.dimension,*(f.member for f in spec.filters)]))
        checks = [ValidationResult(validator="skill.query_scope@1",code="QUERY_SCOPE", status="pass",
                                  message=_("Bound metrics, period, inherited population and provider query checks executed."))]
        item.result = Result(status="success", primary=Artifact(type="table",data=rows,columns=columns,title=req.purpose),
            validation=checks, warnings=[_("Returned rows are a bounded query result, not proof of complete population, appropriate peers or causal validity.")],
            provenance=Provenance(method=record.method,semantic_refs=refs,queries=ctx.queries),run_id=run.id,step_id=step_id)
        item.status = "success"
    except BaseException as exc:
        item.status = "failed" if isinstance(exc, Exception) else "interrupted"
        item.error = {"code": exc.code if isinstance(exc, DecisionLayerError) else "QUERY_INTERRUPTED" if not isinstance(exc, Exception) else "QUERY_FAILED",
                      "message": exc.message if isinstance(exc, DecisionLayerError) else _("Query failed or was interrupted; inspect the provider and retry with a new query ID.")}
        if isinstance(exc, QueryBudgetExceeded):
            item.error = exc.to_dict()
        if not isinstance(exc, Exception): raise
    finally:
        item.finished_at = now()
        refresh(record, run)
        await engine.store.save(run)
    return item


def refresh(record, run):
    outputs = [q.result for q in record.skill.queries if q.result]
    record.result.provenance.queries = [p for r in outputs for p in r.provenance.queries]
    record.result.provenance.semantic_refs = list(dict.fromkeys([*record.result.provenance.semantic_refs,
        *(ref for r in outputs for ref in r.provenance.semantic_refs)]))
    record.result.validation = [v for r in outputs for v in r.validation]
    record.result.artifacts = [r.primary for r in outputs if r.primary]


def _plain(value) -> bool:
    return isinstance(value, (str, int, bool)) or isinstance(value, float) and math.isfinite(value)


def declared_tables(declared, given, successful) -> list[Artifact]:
    """Check the agent's rows against the Skill's declared outputs and the recorded query rows,
    and turn them into result tables whose key columns carry their semantic field (ADR-168)."""
    if set(given) != set(declared):
        raise InvalidBinding(_("Fill exactly the outputs this Skill declares: {names}.", names=", ".join(declared) or "-"),
                             declared=sorted(declared))
    tables = []
    for name, output in declared.items():
        filled = given[name]
        if set(filled.fields) != set(output.keys):
            raise InvalidBinding(_("Name the queried field of each key of {output}: {keys}.", output=output.label,
                                   keys=", ".join(output.keys)), output=name)
        seen: dict[str, set] = {}
        for key, ref in filled.fields.items():
            queried = [q for q in successful if ref in q.spec.dimensions]
            if not queried:
                raise InvalidBinding(_("{key} of {output} must be a dimension one of this step's successful queries returned.",
                                       key=key, output=output.label), output=name, field=ref)
            seen[key] = {row.get(ref) for q in queried for row in q.result.primary.data}
        allowed = set(output.keys) | set(output.columns)
        data = []
        for index, row in enumerate(filled.rows):
            if set(row) != allowed:
                raise InvalidBinding(_("Each row of {output} has exactly these columns: {columns}.", output=output.label,
                                       columns=", ".join(sorted(allowed))), output=name, row=index)
            for key in output.keys:
                if not _plain(row[key]) or row[key] not in seen[key]:
                    raise InvalidBinding(_("{value} is not a {key} value the queries returned. Use returned values only.",
                                           value=row[key], key=output.keys[key]), output=name, row=index)
            for column, choices in output.columns.items():
                value = row[column]
                if choices is not None and value not in choices:
                    raise InvalidBinding(_("{column} must be one of: {choices}.", column=column, choices=", ".join(choices)),
                                         output=name, row=index)
                if not _plain(value) or isinstance(value, str) and len(value) > 200:
                    raise InvalidBinding(_("{column} holds one short value.", column=column), output=name, row=index)
            data.append({**{output.keys[key]: row[key] for key in output.keys}, **{column: row[column] for column in output.columns}})
        columns = [ArtifactColumn(name=output.keys[key], ref=filled.fields[key], role="dimension") for key in output.keys]
        tables.append(Artifact(type="table", title=output.label, data=data, columns=columns))
    return tables


def candidate_query_evidence(record, successful, outputs, comparisons):
    """A candidate used to look up its group must remain in the exported population.

    Candidate-only filter parameters identify their bound role with semantic_role.
    Their lookup and broader comparison are two separate query scopes.
    """
    manifest = record.skill.manifest
    for name, spec in manifest.parameters.items():
        if spec.type != "filters" or not spec.required or not spec.semantic_role or name == "filters":
            continue
        candidate_member = record.step.bindings.get(spec.semantic_role)
        candidate = next((Filter.model_validate(value) for value in record.step.params.get(name) or []
                          if value["member"] == candidate_member and value["operator"] == "equals"), None)
        if not candidate or not candidate.values:
            raise InvalidBinding(_("A candidate lookup requires an actual selected population."))
        for output in outputs.values():
            fields = list(output.fields)
            if output.fields.get(spec.semantic_role) != candidate_member:
                raise InvalidBinding(_("Export the selected Cube field from the candidate lookup."))
            selected = [row[spec.semantic_role] for row in output.rows]
            if len(selected) != len(set(selected)) or set(selected) != set(candidate.values):
                raise InvalidBinding(_("Export exactly the candidates selected for this step."))
            refs = [output.fields[key] for key in fields]
            lookup = {
                tuple(row.get(ref) for ref in refs)
                for query in successful
                if query.period_role == "current" and set(refs) <= set(query.spec.dimensions)
                and any(condition.member == candidate.member and condition.operator == "equals"
                        and set(condition.values) == set(candidate.values) for condition in query.spec.filters)
                and all(item.retrieval_complete is True for item in query.result.provenance.queries)
                and query.result.provenance.queries
                for row in query.result.primary.data
            }
            if any(tuple(row[key] for key in fields) not in lookup for row in output.rows):
                raise InvalidBinding(_("The candidate-to-group mapping must appear in a complete scoped lookup."))
            if manifest.require_matched_comparison:
                groups = [key for key in fields if key != spec.semantic_role]
                if not groups:
                    continue
                group_refs = [output.fields[key] for key in groups]
                required = {tuple(row[key] for key in groups) for row in output.rows}
                def covers(query):
                    return (candidate_member not in query.spec.dimensions
                            and all(condition.member != candidate_member for condition in query.spec.filters)
                            and set(group_refs) <= set(query.spec.dimensions)
                            and bool(query.result.provenance.queries)
                            and all(item.retrieval_complete is True for item in query.result.provenance.queries)
                            and required <= {tuple(row.get(ref) for ref in group_refs) for row in query.result.primary.data})
                if not any(covers(left) and covers(right) for left, right in comparisons):
                    raise InvalidBinding(_("Compare the complete earlier and current groups without the candidate filter."))


def finish(engine, run, step_id, req, author=None):
    record = active(run, step_id)
    queries = record.skill.queries
    if any(q.status == "running" for q in queries):
        raise InvalidBinding(_("Wait for the query to finish."))
    successful = [q for q in queries if q.status == "success" and q.result and q.result.primary and q.result.primary.data]
    if req.status == "completed" and not successful:
        raise InvalidBinding(_("A completed Skill needs non-empty recorded query evidence; otherwise refuse it."))
    contract = record.skill.manifest.skill_dataset
    if req.status == "completed" and contract:
        if (len(successful) != 1 or not successful[0].result.provenance.queries
                or any(q.retrieval_complete is not True for q in successful[0].result.provenance.queries)):
            raise InvalidBinding(_("Completion requires the single complete declared dataset."))
        fixed_skill_dataset(run, record, successful[0])
    comparisons = []
    if req.status == "completed" and record.skill.manifest.require_matched_comparison:
        current = [query for query in successful if query.period_role == "current"]
        comparison = [query for query in successful if query.period_role == "comparison"]
        comparisons = [
            (left, right) for left in current for right in comparison
            if left.spec.time.date_range != right.spec.time.date_range
            and left.spec.model_dump(exclude={"time": {"date_range"}})
            == right.spec.model_dump(exclude={"time": {"date_range"}})
        ]
        if not comparisons:
            raise InvalidBinding(_("This comparison needs successful queries for both periods with matching metrics, dimensions and filters."))
    if req.status == "refused" and req.selection:
        raise InvalidBinding(_("A refused Skill cannot export a selected group."))
    result = record.result.model_copy(deep=True)
    if req.selection:
        sel = req.selection
        source = next((q for q in successful if q.id == sel.query_id), None)
        if not source or sel.dimension not in source.spec.dimensions or sel.row >= len(source.result.primary.data):
            raise InvalidBinding(_("Selection must point to a returned dimension value of a successful query."))
        value = source.result.primary.data[sel.row].get(sel.dimension)
        if value is None or not isinstance(value, (str,int,float,bool)) or isinstance(value,(int,float)) and not math.isfinite(value):
            raise InvalidBinding(_("The selected group needs a finite non-null scalar value."))
        path = [SelectionCondition(member=f.member,value=f.values[0]) for f in source.spec.filters
                if f.operator == "equals" and len(f.values)==1 and f.member != sel.dimension]
        path.append(SelectionCondition(member=sel.dimension,value=value))
        result.selections['selected_group'] = SelectionOutput(kind="selected_group",complete=True,
            rank_by="agent_selected_from_query",direction="desc",candidates=[SelectionCandidate(path=path,score=0)],
            reason=sel.reason,evidence={'query_id':sel.query_id,'row':sel.row,'dimension':sel.dimension,'scope':'returned_rows_only', 'filters':[f.model_dump(mode='json') for f in source.spec.filters] + [Filter(member=sel.dimension,operator='equals',values=[value]).model_dump(mode='json')]})
    declared = record.skill.manifest.result_outputs
    if req.status == "refused" and req.outputs:
        raise InvalidBinding(_("A refused Skill cannot hand results to later steps."))
    if req.status == "completed":
        rows = [{'query':q.id, **row} for q in successful for row in q.result.primary.data]
        result.primary = Artifact(type="table", title=_("Recorded Skill query results"),data=rows)
        if declared or req.outputs:
            tables = declared_tables(declared, req.outputs, successful)
            if contract:
                full_skill_outputs(req.outputs, successful[0], record.step.bindings)
            candidate_query_evidence(record, successful, req.outputs, comparisons)
            result.artifacts = [*tables[1:], *result.artifacts, result.primary]
            result.primary = tables[0]
    result.status = "success" if req.status == "completed" else "refused"
    result.needs_input = None
    result.provides = []  # No analytical capability is certified by reading prose.
    result.warnings = [_("Skill adherence, peer suitability, source completeness and causal assumptions are not verified. Only recorded query checks executed.")]
    if any(q.status != "success" for q in queries):
        result.warnings.append(_("Some query attempts failed or were interrupted; their errors remain in this step's log."))
    record.result = result
    record.skill.status, record.skill.completion_reason, record.skill.completed_by = req.status, req.reason, author or req.author
    record.finished_at = now()
    run.active_skill_step = None
    return result
