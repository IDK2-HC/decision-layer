"""Versioned instruction and tool-description text for the MCP interface."""

SECTIONS = {
    "direct_query": "For a single Cube aggregate with clear metrics and dates, use query_cube unless the user requested a Method or Recipe, or the question requires an analysis procedure. Read get_semantic_catalog first. query_cube completes its own Run; poll get_run if it is still running.",
    'authoring_preflight': (
        "When check_authoring is available, call it before any new or revised proposal. Use a compact flow proposal with the procedure and unpublished sources. For missing business inputs, return its one question and wait. "
        "For an ordinary valid review without a source request, your entire final answer must be the one Markdown text result verbatim. Do not add an introduction, explanation, identifiers, or another question before or after it. The result already has the flow, step table, and one question. Use text format only if the host cannot render Mermaid. "
        "After flow approval, check the exact copy with phase before_save. Open source only on request from that unchanged review. "
        "Ask only the reported question, do not save a blocked or incomplete proposal, and wait for the next user turn. "
        "After explicit approval publish in the returned order using the checked digests and normal save tools. Recheck before resuming partial success. "
        "Publication and approval to run a sample are separate."
    ),
    'recipe_discovery_fallback': 'When a question-only search returns no candidates, use get_semantic_catalog and retry find_recipes with grounded goals. Compare candidate purpose, exclusions and procedure. Include a required lookback in the complete analysis period.',
    'discovery': "For a Method or Recipe listing, answer with names, short purposes and tool types by default; add inputs or other details when requested. Do not append generic disclaimers to discovery answers. Report actual errors and data-specific limitations when they affect the requested answer. Do not infer the user's industry from examples or add unrelated domain-availability statements. A missing domain-specific Recipe means no such saved procedure was found, not that the question cannot be answered: inspect the semantic catalog and registered Method capabilities before making an availability claim when the user asks about that analysis.",
    'analysis_limits': "Use recorded rankings for descriptive follow-up. Report missing results as unsupported with a specific reason. Never invent data, substitute missing metrics, or silently alter Cube models during analysis.",
    'authoring_choice': (
        "For authoring, use get_my_permissions when the Space is unclear and clarify the comparison, inputs, period and result. Check find_recipes, list_methods and get_method for reuse. "
        "For a standalone Method, read get_method(name=\"authoring\"). Inspect the full SKILL.md and any method.py and its assumptions internally. Show the user source only when requested. Wait for explicit source approval before save_method. Use reviewed=true only for the exact approved Python source and pass verified required_semantic_refs. "
        "Return the saved Method name, version and clickable Web link at <public-or-origin>/ui/methods/<name>."
    ),
    'authoring_cube_gate': (
        "Verify required Cube fields and joins with get_semantic_catalog. Stop if any definition is missing. "
        "Give a copyable request with the Cube, missing definition and reason. Recheck the catalog when the semantic model is ready."
    ),
    'recipe_authoring_approval': (
        "Follow the authoring guide: graph in business terms, short key points, then only the next decision. Use Mermaid with verified rendering or a vertical text graph in terminals. A missing required link calls for a numbered list with the same step IDs and a question about the missing input. "
        "Explain a saved Recipe from caller-visible get_recipe and prefer compiled_plan.handoffs, including []. Never run it just to explain it. "
        "For reuse, confirm scope and permission to run preview_recipe with draft. On a successful draft trial, show the result table and end the same reply with next.question. Call save_recipe with trial only after separate explicit approval. "
        "For new Methods, confirm the flow first. Then inspect complete sources, assumptions, exact @Cube references and links internally before asking separately to save the exact checked copy. Show source only on request. Use reviewed=true only for the exact approved Python source and pass verified required_semantic_refs."
    ),
    'recipe_authoring_qa': (
        "After an ordinary save or revision, run sample QA on confirmed dates with preview_recipe or start_analysis. Continue Skill steps and inspect the actual status and checks with get_run. Explain failures and what to change before retesting. "
        "For revisions show the exact change, obtain explicit approval, pass base_version or method.base_version, then retest. Follow the guide and return the Recipe and Run links at <public-or-origin>/ui/recipes/<name> and <public-or-origin>/ui/runs/<run_id>."
    ),
    'method_selection': "Use list_methods to read registered descriptions, then get_method for the chosen Method's inputs and options. Choose only a Method whose documented procedure fits the question. Ask for ambiguous variables, periods or comparisons. If none fits, explain what is unsupported; do not invent analytical code. Execution checks packages, provider support and selected inputs. Existing Recipes own investigation order. Use returned selection_sources for ranked branches and ask about unclear or tied choices. Report significance or causal claims only when supported by the recorded result and its stated limitations.",
    'reuse': "Recipe reuse: compare the executable reuse.procedure, required_filters and fixed_method_periods with the question. source_question and source_purpose are historical evidence, not execution constraints. If the period binding is runtime, a different requested period does not make the Recipe unsuitable. An empty objective means no separate description was authored, not that the procedure is invalid. Prefer a suitable existing Recipe over rebuilding the same steps. If starting without a Recipe when candidates exist, provide recipe_review entries with decision='skipped' and concrete reasons. The server records these decisions but does not verify narrative truth.",
    'routing': 'Before choosing a Recipe, use find_recipes with the original question and known goals. Inspect the matching Recipe with get_recipe. If none fits, use query_cube for one plain aggregate when the tool is available, or use registered Methods, including analysis.metric_lookup for a lookup that needs analysis steps. For Method or Recipe analyses, record every requested part as a goal, including unsupported parts. Complete one outcome per goal and link supported outcomes to evidence.',
    'periods': "Periods: omission is unresolved, not all data. Use an explicit date range from the request or conversation, a relative period rule, or period={mode: 'all'} when appropriate and permitted. If Run.needs_input is present, resolve it with set_run_scope before calling another Method. You may propose a period; ask the user when their intent is unclear. Never invent a date range silently or treat source labels as user approval. Server policy cannot be overridden.",
    'conclude': 'Complete each Method or Recipe analysis with complete_run and a structured conclusion. A Run remains open until an answer and findings linked to recorded steps are saved. Do not leave the final answer only in the chat.',
    'run_presentation': (
        "For a completed analysis, start the visible answer with presentation.run_link. "
        "Use recipe_title and step_label for headings, and use business names in the user's language. "
        "Keep Recipe and Method identifiers, step IDs, Cube references, and validator codes in tool calls and evidence. "
        "Put the recorded results and material limitations in the body. End with the collapsible "
        "presentation.verification_details and include useful reasons from unverified_or_missing without referring to internal codes. "
        "Use the existing draft trial format and its final save question for a draft trial."
    ),
    'attribution': 'If your host explicitly supplies the model provider, model ID or revision, pass the known values in author on start, step and completion calls. Omit unknown values; never infer a model from the client product or claim a version from memory. Client/model attribution is informational, not an authenticated identity.',
    'intro': 'Decision Layer runs registered analysis Methods on top of the connected semantic layer.',
    'proceed': (
        'Before replying to a Recipe design review or explaining one Recipe, read get_method(name="authoring"). '
        "Draw links only for confirmed output-to-input mappings or declared conditions. Leave independent steps unconnected. "
        "If a required mapping is unresolved, use a numbered list, ask only for that input and hold the save question. "
        "End a save-ready new Method review by asking “Save the reviewed source and analysis procedure?” "
        "Use start_analysis for either a suitable Recipe or a question investigated with registered Methods. "
        "A pipeline can pause for a Skill, a choice or a period. Continue on its Run ID and finish with complete_run."
    ),
    'rules': "Rules\n- Read get_semantic_catalog and choose inputs from its objects by their definitions and types. Never invent refs or guess internal model names.\n- Check a Method's roles and parameters with get_method and fill them accordingly.\n- If status is needs_input, ask the user needs_input.question with its candidates as given. Never pick for them.\n- If status is refused, explain the reasons in warnings and validation. You may suggest another approach, but\n  never work around it with your own calculation.\n- Report validation warnings (incomplete period, small sample, stale data) with the answer, but only as far as\n  the message says. Do not add guessed causes or effects. If it needs checking, run another Method (e.g. a\n  monthly comparison) and answer from that, or say clearly that it is an unverified possibility.\n- Do not present facts that are not in the results (common wisdom, how the data was made, presumed causes)\n  as conclusions.",
    'numbers_strict': '- Quote numbers only from stored tool results (including query_cube). Never compute or estimate ratios,\n  differences or significance yourself.',
    'numbers_relaxed': '- Numbers come from tool results. You may do simple arithmetic on them (sums, differences, ratios)\n  and say so. Judgements — whether a change or difference is significant, whether a factor is related,\n  whether data can be trusted — come only from result fields (tests, validation). Never make them yourself.',
    'record_question': "When starting a Run, copy the user's full original question verbatim into question. Do not shorten or paraphrase it. Separately supply title: a short one-line summary of the analysis topic in the user's language, preferably 20–40 characters and at most 80. Include the period when useful; omit execution instructions and do not invent findings. Never replace question with this title. Put step-specific intent in purpose instead.",
}

DOCS = {
    'check_authoring': 'Check a proposal before answering about a new analysis. In flow mode supply proposal.recipe with name, title, and steps. Each step has method, purpose and any known bindings. Example: recipe name order-review, title Order review, step method analysis.metric_lookup with purpose Read total orders. Use proposal.methods entries with name, kind=skill, label, and body for a new query procedure. Defaults cover new versions and pipeline mode only. Leave unknown business choices open. For an ordinary valid review, return its one Markdown text result verbatim as your entire final answer. For an explicit authorized source request, show only the requested files. Add no text, catalog identifiers, or questions before or after it. Use text for a client without Mermaid. No writes, data queries, Runs, or Python imports. before_save takes exact sources for separate approval.',
    'get_semantic_catalog': 'Read the full caller-visible semantic catalog: refs, titles, descriptions, data types, measures, dimensions, dates and provider-declared relationships. Choose inputs from these definitions; ask when meaning is ambiguous. This reads metadata, not data rows.',
    'list_methods': 'Registered analysis Methods (name, description, roles).',
    'start_analysis': "Start one Run for the user's original question. Pass a published recipe name (optionally @version) when it fits. Otherwise execute registered Methods with run_step. The title is a short topic summary. Use date_range, period or the Recipe defaults, and resolve an outstanding period on the same Run. Filters take canonical cube:// member references; use operator equals with a list of values to match multiple values.",
    'run_step': "Run one step of an investigation. Set purpose to the specific part of the user's question this Method will address; it is recorded as intent, not evidence. A Recipe Run enforces its Method and metric scope; a Recipe-free Run accepts registered Methods with normal binding and query validation.\nThe Run period and shared filters apply. A Recipe line makes an earlier result available to read. It never applies a filter or chooses a rank or count by itself. Only use an earlier result as a filter when the procedure calls for it, the receiving input accepts a filter, and the catalog field and grain agree. Prefer a declared selection whose criteria match the step. Pass an explicit step reference using the output recorded for that step, the rank or count required by the procedure, and project=filters for a filter input. Otherwise use a row reference with the exact linked column when appropriate. Never copy selected values as fixed Recipe filters. Use complete successful outputs and stop on an ambiguous boundary tie. For a query Skill, step filters and population constrain all queries. Use a query-specific filter when only one query should inspect the earlier candidates. Preserve inherited scope. Never move discovered branch conditions into the Run's shared filters when an overall population comparison is needed.",
    'complete_run': 'Finish a Run with a short answer, findings linked to zero-based step_indices, and limitations. A goal with an inventory check must keep its recorded blocked or inconclusive status. The response separates server-recorded verified_checks and unverified_or_missing from the caller conclusion. Report both parts in the final answer. Existing caller conclusions cannot be overwritten. Supply model attribution only when explicitly known.',
    'get_run': 'Read a stored Run with its scope, step results, and conclusion. Use verified_checks and unverified_or_missing to distinguish what ran from missing checks. Set wait=true to wait up to about 45 seconds for an active operation.',
    'get_method': 'Read a Method manifest and its guide. Use source=true for versioned SKILL.md and Python files, current access and revision as applicable. Read the built-in authoring, cube-query or analysis-core guide by name.',
    'save_method': (
        "Check existing tools with list_methods and get_method, including get_method(name=\"authoring\"). Verify required Cube fields with get_semantic_catalog, pass verified required_semantic_refs, and stop if any definition is missing. "
        "Supply the full SKILL.md and, for Python, complete method.py and input declarations. Show the checked copy name and its scope. Open exact source only on request, and obtain explicit approval of that copy before calling this tool. Set method.reviewed=true only for the exact approved Python source. "
        "Pass the current method.base_version when revising, including fixes after a failed QA Run. Use null for a new Method. Registration checks run in isolation without Cube data rows."
    ),
    'archive_method': 'Archive a managed Method after explicit user authorization. Use its current version as base_version. Pinned versions and historical Runs remain readable.',
    'get_recipe': 'Read an active Recipe by name, optionally at a previous version. Use from_run to read an editable candidate without saving it.',
    'save_recipe': (
        "Compile and activate after explicit user approval to save. Pass natural-language steps, exact @Cube references, explicit connections and verified required_semantic_refs. Stop if a required definition is missing. "
        "For a first save of a successful draft trial, pass trial with its run_id and the confirmed scope from get_run. This records evidence without another Run. Otherwise run sample QA after saving. Pass the current base_version for a revision. Earlier versions and Runs are preserved."
    ),
    'preview_recipe': (
        "Test a saved pipeline with name, exact version and scope, or an unsaved pipeline with draft and scope. Confirm dates before running. This creates Run evidence without saving a Recipe. "
        "Continue active Skill steps with run_skill_query and finish_skill_step. Use get_run to inspect pending work, failures or checks. Show the recorded result table with the next choice in the same response."
    ),
    'archive_recipe': 'Archive a Recipe after explicit user authorization. Pass the active version as base_version. Existing Runs keep their Recipe snapshots.',
}
