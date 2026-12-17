"""Publish-time graph validation.

Drafts can be saved in any state; publishing requires a sound graph. Each
error carries the offending node/edge id so the canvas can surface it in
place.
"""

import json
import re

from .models import (
    WorkflowNode,
    WorkflowSecret,
    WorkflowVersion,
)
from .actions import (
    AI_ACTION_TYPES,
    CREATABLE_MODELS,
    UPDATABLE_MODELS,
    _creatable_values,
    _writable_values,
)
from .actions import compute_rows as _compute_rows
from .actions import validate_action_config as _validate_action_config
from .actions import validate_read_config as _validate_read_config
from .approvals import PORTS, is_approval
from .context import RESERVED_VARIABLE_KEYS
from core.expressions import referenced_paths
from .triggers import validate_trigger_config

SECRET_NAME_RE = re.compile(r"\{\{\s*secrets\.(\w+)")
NODE_REF_RE = re.compile(r"\{\{\s*nodes\.([A-Za-z_]\w*)")
TEMPLATE_TOKEN_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")

# Node/action types cut from v1: the engine still runs them for seeded/legacy
# graphs, but the API refuses to author (graph PUT) or import them. Enabling a
# feature means removing it here — and dropping its per-site user message in the
# graph endpoint / importer. Single source for "what is disabled".
DISABLED_NODE_TYPES = frozenset(
    {
        WorkflowNode.Type.SUBPROCESS,
        WorkflowNode.Type.TASK,
        WorkflowNode.Type.EVENT,
    }
)
DISABLED_ACTION_TYPES = frozenset({"emit_event"})


def validate_graph(version):
    # Local: engine imports actions, actions is imported here.
    from .engine import coerce_variable_value

    errors = []
    nodes = list(version.nodes.prefetch_related("branches"))
    edges = list(version.edges.all())
    nodes_by_id = {node.id: node for node in nodes}
    existing_secrets = _existing_secret_names(version, nodes)
    ai_refs, ai_variables, ai_item_nodes = _ai_sources(nodes, edges)
    # Which branches carry a wire (a branch with a condition but no wire is a
    # defined-but-unrouted case).
    wired_branch_ids = {
        e.source_branch_id for e in edges if e.source_branch_id is not None
    }

    for variable in version.variables.all():
        if variable.key in RESERVED_VARIABLE_KEYS:
            errors.append(
                _error(
                    "variable_key_reserved",
                    f"'{variable.key}' is set by the engine on every run — "
                    "rename this variable",
                )
            )
        # "" is how YAML and older graphs spell "no default".
        if variable.default_value not in (None, ""):
            # The editor writes typed defaults; YAML and older graphs may not.
            # Same rule as the run dialog's seeds, so a default never fails
            # where a seed would pass.
            try:
                coerce_variable_value(variable.default_value, variable.type)
            except ValueError, TypeError:
                errors.append(
                    _error(
                        "variable_default_invalid",
                        f"'{variable.key}' has a default that is not a valid "
                        f"{variable.type}",
                    )
                )

    loop_ids = {n.id for n in nodes if n.type == WorkflowNode.Type.LOOP}
    for edge in edges:
        is_loop_source = edge.source_node_id in loop_ids
        if is_loop_source and edge.source_port not in ("each", "done"):
            errors.append(
                _error(
                    "loop_port_missing",
                    "Edges leaving a loop node must use its 'each' or 'done' port",
                    edge=edge,
                )
            )
        is_approval_source = is_approval(nodes_by_id[edge.source_node_id])
        if is_approval_source and edge.source_port not in PORTS.values():
            errors.append(
                _error(
                    "approval_port_missing",
                    "Edges leaving an approval must use one of its exits: "
                    f"{', '.join(PORTS.values())}",
                    edge=edge,
                )
            )
        if not is_loop_source and not is_approval_source and edge.source_port:
            errors.append(
                _error(
                    "loop_port_missing",
                    "Only edges leaving a loop or an approval may carry a source_port",
                    edge=edge,
                )
            )

    known_refs = {n.ref for n in nodes if n.ref}
    trigger_nodes = [n for n in nodes if n.type == WorkflowNode.Type.TRIGGER]

    if not trigger_nodes:
        errors.append(
            _error("trigger_node_missing", "The graph needs at least one trigger node")
        )

    outgoing = {node.id: [] for node in nodes}
    incoming = {node.id: [] for node in nodes}
    for edge in edges:
        outgoing[edge.source_node_id].append(edge.target_node_id)
        incoming[edge.target_node_id].append(edge.source_node_id)

    if trigger_nodes:
        reachable = set()
        for trigger_node in trigger_nodes:
            reachable |= _traverse(trigger_node.id, outgoing)
        for node in nodes:
            if node.id not in reachable:
                errors.append(
                    _error(
                        "node_unreachable",
                        "This node cannot be reached from any trigger node",
                        node=node,
                    )
                )

    # A terminal is any leaf: an unwired output just ends that branch, and
    # end nodes are leaves by construction (end_has_outgoing). So the
    # only structural failure left is a node that can reach no leaf at all,
    # which means it sits in a cycle with no exit and could never finish. This
    # is deliberately the one thing you cannot see by looking at the canvas.
    leaves = [n for n in nodes if not outgoing[n.id]]
    reaches_terminal = set()
    for leaf in leaves:
        reaches_terminal |= _traverse(leaf.id, incoming)
    for node in nodes:
        if node.id not in reaches_terminal:
            errors.append(
                _error(
                    "dead_end",
                    "This node is in a loop with no exit, so no path from it "
                    "can finish",
                    node=node,
                )
            )

    for node in nodes:
        if node.type == WorkflowNode.Type.TRIGGER:
            if incoming[node.id]:
                errors.append(
                    _error(
                        "trigger_has_incoming",
                        "Trigger nodes cannot have incoming edges",
                        node=node,
                    )
                )
            for code, message in validate_trigger_config(node, version.workflow):
                errors.append(_error(code, message, node=node))
        if node.type == WorkflowNode.Type.ACTION:
            for name in sorted(_referenced_secret_names(node)):
                if name not in existing_secrets:
                    errors.append(
                        _error(
                            "secret_missing",
                            f"Secret '{name}' does not exist — add it in the "
                            "secrets panel before publishing",
                            node=node,
                        )
                    )
            for code, message in _validate_action_config(node):
                errors.append(_error(code, message, node=node))
            # Inside a loop over an AI list, `item` is that list's row.
            item = {"item"} if node.id in ai_item_nodes else set()
            for code, message in _validate_ai_value_fencing(
                node, ai_refs, ai_variables | item
            ):
                errors.append(_error(code, message, node=node))
        for key in sorted(RESERVED_VARIABLE_KEYS & set(node.output_mapping or {})):
            errors.append(
                _error(
                    "output_mapping_reserved",
                    f"'{key}' is set by the engine on every run — map this "
                    "step's output to a different variable",
                    node=node,
                )
            )
        for ref in sorted(_referenced_node_refs(node) - known_refs):
            errors.append(
                _error(
                    "node_reference_missing",
                    f"'{{{{nodes.{ref}}}}}' references a node that does not exist",
                    node=node,
                )
            )
        if node.type == WorkflowNode.Type.CONDITION:
            branches = list(node.branches.all())
            # Exactly one default (otherwise) branch guarantees exhaustiveness:
            # it always matches, so the exclusive fork can never strand a token
            # at runtime (engine raises "No branch matched" otherwise).
            if not any(b.is_default for b in branches):
                errors.append(
                    _error(
                        "condition_default_missing",
                        "This branch node has no default (otherwise) branch — "
                        "add one so no case is left unhandled",
                        node=node,
                    )
                )
            # A branch that is defined but not wired routes nowhere.
            if any(b.id not in wired_branch_ids for b in branches):
                errors.append(
                    _error(
                        "branch_unwired",
                        "A branch is not connected to a next step — wire every "
                        "branch or remove it",
                        node=node,
                    )
                )
        if node.type == WorkflowNode.Type.LOOP:
            for code, message in _validate_loop_read(node):
                errors.append(_error(code, message, node=node))
            for code, message in _validate_loop(node, edges, outgoing, nodes_by_id):
                errors.append(_error(code, message, node=node))
        if node.type == WorkflowNode.Type.TASK and not node.task_template_id:
            errors.append(
                _error(
                    "task_template_missing",
                    "Task nodes need a task template",
                    node=node,
                )
            )
        if node.type == WorkflowNode.Type.EVENT and not node.event_key:
            errors.append(
                _error(
                    "event_key_missing",
                    "Event nodes need an event key",
                    node=node,
                )
            )
        if node.type == WorkflowNode.Type.SUBPROCESS:
            target = node.subprocess_workflow
            if target is None:
                errors.append(
                    _error(
                        "subprocess_missing",
                        "Subprocess nodes need a target workflow",
                        node=node,
                    )
                )
            elif target.id == version.workflow_id:
                errors.append(
                    _error(
                        "subprocess_self_reference",
                        "A subprocess node cannot call its own workflow "
                        "(infinite recursion)",
                        node=node,
                    )
                )
            elif not target.versions.filter(
                status=WorkflowVersion.Status.PUBLISHED
            ).exists():
                errors.append(
                    _error(
                        "subprocess_unpublished",
                        "The subprocess workflow has no published version",
                        node=node,
                    )
                )
            elif not target.is_active:
                errors.append(
                    _error(
                        "subprocess_inactive",
                        "The subprocess workflow is inactive — enable it "
                        "before publishing",
                        node=node,
                    )
                )
            elif target.published_version.run_as is None:
                # Same TOCTOU caveat as subprocess_inactive: the child
                # republishes independently; the engine re-checks at run time.
                errors.append(
                    _error(
                        "subprocess_missing_identity",
                        "The subprocess workflow has no run identity — "
                        "republish it first",
                        node=node,
                    )
                )
            else:
                # Best effort (the child republishes independently, same
                # TOCTOU as subprocess_unpublished): the child's current
                # published version must resolve an unambiguous entry.
                from .engine import EngineError, default_entry_node

                try:
                    default_entry_node(target.published_version)
                except EngineError:
                    errors.append(
                        _error(
                            "subprocess_entry_ambiguous",
                            "The subprocess workflow has no unambiguous entry "
                            "trigger (give it a single manual trigger node)",
                            node=node,
                        )
                    )
            # Scope gate (mirrors the runtime guard in engine._start_subprocess):
            # the target must sit within this workflow's folder subtree, so a
            # subprocess can never reach into an unrelated domain.
            if target is not None and target.id != version.workflow_id:
                from core.reads import subtree_folder_ids

                if target.folder_id not in subtree_folder_ids(version.folder):
                    errors.append(
                        _error(
                            "subprocess_out_of_scope",
                            "The subprocess workflow is outside this workflow's scope",
                            node=node,
                        )
                    )

    for edge in edges:
        source = nodes_by_id.get(edge.source_node_id)
        if source and source.type == WorkflowNode.Type.END:
            errors.append(
                _error(
                    "end_has_outgoing",
                    "Nothing can follow a stop node: it ends the run",
                    edge=edge,
                )
            )

    errors.extend(_inline_errors(nodes))
    return errors


INLINE_NODE_TYPES = {
    WorkflowNode.Type.TRIGGER,
    WorkflowNode.Type.CONDITION,
    WorkflowNode.Type.ACTION,
    WorkflowNode.Type.END,
}
# Database-only steps: an inline run holds up the user's save.
INLINE_ACTION_TYPES = {
    "log",
    "set_variables",
    "date_offset",
    "read_objects",
    "create_object",
    "update_object",
}


def _inline_errors(nodes):
    errors = []
    inline_triggers = []
    for node in nodes:
        if node.type != WorkflowNode.Type.TRIGGER:
            continue
        config = node.trigger_config or {}
        inline = config.get("inline", False)
        if not isinstance(inline, bool):
            errors.append(
                _error(
                    "trigger_inline_invalid", "inline must be true or false", node=node
                )
            )
        elif inline and config.get("type") != WorkflowNode.TriggerType.INTERNAL_EVENT:
            errors.append(
                _error(
                    "trigger_inline_invalid",
                    "Only event triggers can run immediately",
                    node=node,
                )
            )
        elif inline:
            inline_triggers.append(node)
    if not inline_triggers:
        return errors
    for node in nodes:
        action_type = (node.action_config or {}).get("type")
        if node.type not in INLINE_NODE_TYPES or (
            node.type == WorkflowNode.Type.ACTION
            and action_type not in INLINE_ACTION_TYPES
        ):
            errors.append(
                _error(
                    "trigger_inline_slow_step",
                    "A workflow that runs immediately can only read, create or "
                    "update objects, branch and set variables: this step would "
                    "hold up the save that triggered it",
                    node=node,
                )
            )
    return errors


def _referenced_secret_names(node):
    return set(SECRET_NAME_RE.findall(json.dumps(node.action_config or {})))


LOOP_COLLECTION_RE = re.compile(r"^\{\{\s*[\w.]+\s*\}\}$")


def _validate_loop_read(node):
    """A loop that pulls its own pages carries a read config; hold it to the
    same rules a read_objects node answers to."""
    read_config = (node.loop_config or {}).get("read")
    if not read_config:
        return []
    if not isinstance(read_config, dict):
        return [("loop_read_invalid", "The loop's read configuration is invalid")]
    if (node.loop_config or {}).get("collection"):
        return [
            (
                "loop_source_ambiguous",
                "A loop reads its own pages or iterates a collection, not both",
            )
        ]
    if read_config.get("mode") == "aggregate":
        return [
            (
                "loop_read_invalid",
                "A loop pages rows; aggregate mode returns none",
            )
        ]
    probe = WorkflowNode(action_config={**read_config, "type": "read_objects"})
    return _validate_read_config(probe)


def _validate_loop(node, edges, outgoing, nodes_by_id):
    """Loop rules: a valid collection expression, both ports wired,
    every `each` path returns to the loop, and no `each` path escapes into the
    rest of the graph."""
    results = []
    config = node.loop_config or {}
    collection = config.get("collection") or ""
    # A reading loop has no collection: it pulls its own pages.
    if config.get("read"):
        pass
    elif not isinstance(collection, str) or not LOOP_COLLECTION_RE.match(collection):
        results.append(
            (
                "loop_collection_invalid",
                "The loop needs a collection: a single {{path}} expression "
                "resolving to a list",
            )
        )
    if config.get("on_item_error", "continue") not in ("continue", "stop"):
        results.append(
            (
                "loop_collection_invalid",
                f"Unknown on_item_error '{config.get('on_item_error')}'",
            )
        )

    own_edges = [e for e in edges if e.source_node_id == node.id]
    each_edges = [e for e in own_edges if e.source_port == "each"]
    done_edges = [e for e in own_edges if e.source_port == "done"]
    if not each_edges:
        results.append(
            ("loop_body_no_return", "Nothing is wired to the loop's 'each' port")
        )
    if not done_edges:
        results.append(
            ("loop_body_no_return", "Nothing is wired to the loop's 'done' port")
        )
    if not each_edges:
        return results

    # Walk forward from the each targets; the loop node itself is the only
    # legal exit. A body path that just dead-ends never comes home, so the
    # controller would wait forever — that's an escape. An END node is the
    # exception: terminating consumes the controller too, so "bail out of the
    # whole run from inside the loop" is legitimate.
    body = set()
    stack = [e.target_node_id for e in each_edges]
    escapes = False
    returns = False
    while stack:
        current = stack.pop()
        if current == node.id:
            returns = True
            continue
        if current in body:
            continue
        body.add(current)
        current_node = nodes_by_id.get(current)
        if current_node is not None and current_node.type == WorkflowNode.Type.END:
            continue
        next_ids = outgoing.get(current, [])
        if not next_ids:
            escapes = True
            continue
        stack.extend(next_ids)
    done_reachable = set()
    stack = [e.target_node_id for e in done_edges]
    while stack:
        current = stack.pop()
        if current in done_reachable or current == node.id:
            continue
        done_reachable.add(current)
        stack.extend(outgoing.get(current, []))
    if body & done_reachable:
        escapes = True
    # Parallel fan-out inside the body breaks the controller's per-iteration
    # accounting (one emitted token, N returning tokens), so forbid it. A
    # condition node is exempt: exactly one branch fires, so one token returns.
    # A nested loop is exempt too: its two edges are its own each/done ports
    # (enforced above), not a parallel split.
    for body_id in body:
        body_node = nodes_by_id.get(body_id)
        if body_node is None or body_node.type in (
            WorkflowNode.Type.CONDITION,
            WorkflowNode.Type.LOOP,
        ):
            continue
        if is_approval(body_node):
            # One exit is taken, so each must lead back, and by a single path.
            wired = [e.source_port for e in edges if e.source_node_id == body_id]
            expected = set(PORTS.values())
            if not (body_node.action_config or {}).get("deadline_days"):
                expected.discard("expired")
            if expected - set(wired):
                results.append(
                    (
                        "approval_exit_unwired",
                        "Inside a loop, every exit of an approval must lead back "
                        f"to the loop. Not connected: "
                        f"{', '.join(sorted(expected - set(wired)))}",
                    )
                )
            if len(set(wired)) == len(wired):
                continue
        if len(outgoing.get(body_id, [])) > 1:
            results.append(
                (
                    "loop_body_fan_out",
                    "A loop body step branches into parallel paths; parallel "
                    "fan-out inside a loop body is not supported — use a "
                    "condition node to choose a single path",
                )
            )
            break
    if not returns:
        results.append(
            (
                "loop_body_no_return",
                "The loop body never returns to the loop node — wire the last "
                "step back to the loop",
            )
        )
    if escapes:
        results.append(
            (
                "loop_body_escape",
                "A path from the loop's 'each' port leaves the body without "
                "returning to the loop",
            )
        )
    return results


def _referenced_node_refs(node):
    """Refs named by {{nodes.<ref>...}} anywhere in the node's configs. The
    builder rewrites references on rename; this is the safety net
    for imports and hand-written documents. loop_config is included: a loop's
    collection/collect expressions hold {{nodes.<ref>...}} too."""
    blob = json.dumps(
        [
            node.action_config or {},
            node.input_mapping or {},
            node.output_mapping or {},
            node.loop_config or {},
        ]
    )
    refs = set(NODE_REF_RE.findall(blob))
    # compute expressions name outputs as bare `nodes.<ref>` paths, not
    # {{...}} templates, so the regex above does not see them.
    for path in _compute_paths(node):
        segments = path.split(".")
        if segments[0] == "nodes" and len(segments) > 1 and segments[1] != "*":
            refs.add(segments[1])
    return refs


def _compute_paths(node):
    """Every path a compute node's expressions read, or an empty set for any
    other node."""
    config = node.action_config or {}
    if config.get("type") != "compute":
        return set()
    paths = set()
    for _, expression in _compute_rows(config):
        paths |= referenced_paths(expression)
    return paths


def _loop_bodies(nodes, edges):
    """Each loop node's body: the node ids reachable from its 'each' port
    before coming back to it."""
    outgoing = {}
    for edge in edges:
        outgoing.setdefault(edge.source_node_id, []).append(edge.target_node_id)
    bodies = {}
    for loop in nodes:
        if loop.type != WorkflowNode.Type.LOOP:
            continue
        body = set()
        stack = [
            e.target_node_id
            for e in edges
            if e.source_node_id == loop.id and e.source_port == "each"
        ]
        while stack:
            current = stack.pop()
            if current == loop.id or current in body:
                continue
            body.add(current)
            stack.extend(outgoing.get(current, []))
        bodies[loop.id] = body
    return bodies


def _ai_sources(nodes, edges):
    """AI node refs, every variable that can carry their answer, and the nodes
    whose `item` is a row of an AI answer.

    Directly: a variable an AI node's own output_mapping writes. Indirectly: a
    variable a set_variables step assigns from one, which is how a graph would
    otherwise walk an AI answer past the fencing check. Chains and a node list
    that is not in execution order both need a fixpoint rather than one pass.

    A loop's `collect` is followed too: it yields the loop's `results` list,
    which can match no fenced field but can be posted as results. So is its
    collection: over an AI list, `item` in its body carries the answer.
    """
    refs, variables = set(), set()
    bodies = _loop_bodies(nodes, edges)
    # `item` belongs to the innermost loop around a node; nested bodies are
    # subsets, so that is the smallest body holding it.
    innermost = {}
    for loop_id, body in sorted(bodies.items(), key=lambda pair: -len(pair[1])):
        for node_id in body:
            innermost[node_id] = loop_id
    ai_loops = set()

    def scope(node_id):
        return variables | {"item"} if innermost.get(node_id) in ai_loops else variables

    setters, loops = [], []
    for node in nodes:
        if (node.loop_config or {}).get("collect"):
            loops.append(node)
        action_type = (node.action_config or {}).get("type")
        if action_type in AI_ACTION_TYPES:
            if node.ref:
                refs.add(node.ref)
            variables |= {str(key) for key in (node.output_mapping or {})}
        elif action_type == "set_variables":
            setters.append((node, _set_variables_rows(node), _template_paths))
        elif action_type == "compute":
            # Same hop, other syntax: a compute row reads bare CEL paths
            # instead of {{tokens}}, and a derived number is still a guess.
            setters.append((node, _compute_rows(node.action_config), referenced_paths))

    changed = bool(setters or loops or bodies)
    while changed:
        changed = False
        for node in nodes:
            collection = (node.loop_config or {}).get("collection")
            if (
                node.id in bodies
                and node.id not in ai_loops
                and _ai_sources_in(collection, refs, scope(node.id))
            ):
                ai_loops.add(node.id)
                changed = True
        for node in loops:
            output = f"{node.ref}.results"
            if not node.ref or output in refs:
                continue
            own_item = {"item"} if node.id in ai_loops else set()
            if _ai_sources_in(node.loop_config["collect"], refs, variables | own_item):
                refs.add(output)
                changed = True
                for alias, source in (node.output_mapping or {}).items():
                    if str(source).split(".")[0] == "results":
                        variables.add(str(alias))
        for node, rows, paths_of in setters:
            tainted = {
                key
                for key, value in rows
                if _ai_sources_among(paths_of(value), refs, scope(node.id))
            }
            if not tainted:
                continue
            # The step's own output carries the answer under those keys, so
            # {{nodes.<ref>.<key>}} downstream is a source too. Only those
            # keys: a clean sibling row stays writable to a fenced field.
            for key in tainted:
                output = f"{node.ref}.{key}"
                if node.ref and output not in refs:
                    refs.add(output)
                    changed = True
            for key in tainted - variables:
                variables.add(key)
                changed = True
            # An output_mapping alias of a tainted row is the same value
            # under another name.
            for alias, source in (node.output_mapping or {}).items():
                if str(source) in tainted and str(alias) not in variables:
                    variables.add(str(alias))
                    changed = True
    item_nodes = {
        node_id for node_id, loop_id in innermost.items() if loop_id in ai_loops
    }
    return refs, variables, item_nodes


def _set_variables_rows(node):
    assigned = (node.action_config or {}).get("variables") or {}
    if not isinstance(assigned, dict):
        return []
    return [(str(key), value) for key, value in assigned.items()]


def _template_paths(value):
    """The {{token}} paths a config value reads, as the author wrote them."""
    if not isinstance(value, str):
        # set_variables may assign a dict or list; the tokens are in there.
        value = json.dumps(value, default=str)
    return set(TEMPLATE_TOKEN_RE.findall(value))


def _ai_sources_in(value, ai_refs, ai_variables):
    """AI-derived references a config value reads, as the author wrote them."""
    return _ai_sources_among(_template_paths(value), ai_refs, ai_variables)


def _ai_sources_among(paths, ai_refs, ai_variables):
    """`ai_refs` holds whole AI node refs (`classify`) and the tainted outputs
    of setter steps (`score_step.score`)."""
    found = set()
    for path in paths:
        segments = path.split(".")
        if segments[0] == "nodes":
            # `nodes` alone or `nodes.*` (a computed index) can reach any
            # step: read as every AI output rather than none.
            if ai_refs and (len(segments) == 1 or segments[1] == "*"):
                found.add(path)
            elif len(segments) == 1:
                continue
            elif segments[1] in ai_refs:
                found.add(path)
            elif len(segments) == 2 or segments[2] == "*":
                # The whole output, or any key of it.
                if any(ref.startswith(segments[1] + ".") for ref in ai_refs):
                    found.add(path)
            elif f"{segments[1]}.{segments[2]}" in ai_refs:
                found.add(path)
        elif segments[0] in ai_variables:
            found.add(path)
    return found


def _validate_ai_value_fencing(node, ai_refs, ai_variables):
    """A model's answer must not set a fenced field: the audit trail would
    record a guess as fact, and the registry cannot tell a template from a
    literal at the write site. Branch on the output and write literals instead.

    Creating a row is the same problem as updating one — a severity a model
    guessed reads as a severity someone set, whichever verb wrote it — so both
    write actions are checked, each against its own registry's fence.

    Provenance is followed through set_variables (see _ai_sources), so routing
    the answer through a variable first does not evade this."""
    config = node.action_config or {}
    action_type = config.get("type")
    if action_type == "post_results":
        # Each row carries a result (pass, fail...): the same fixed-value decision.
        return [
            (
                "action_update_ai_value_on_fenced_field",
                f"Results only accept a fixed set of values, so they cannot be "
                f"set from '{{{{{source}}}}}', which carries an AI answer — "
                f"branch on it and write the results on each branch instead",
            )
            for source in sorted(
                _ai_sources_in(config.get("results"), ai_refs, ai_variables)
            )
        ]
    if action_type == "update_object":
        entry = UPDATABLE_MODELS.get(config.get("model"))
        fields, fenced = (
            (entry.fields, lambda key: _writable_values(entry, key))
            if entry is not None
            else (None, None)
        )
    elif action_type in ("create_object", "upsert_objects"):
        entry = CREATABLE_MODELS.get(config.get("model"))
        fields, fenced = (
            (entry["fields"], lambda key: _creatable_values(entry, key))
            if entry is not None
            else (None, None)
        )
    else:
        return []
    if entry is None or not (ai_refs or ai_variables):
        return []
    items_from_ai = action_type == "upsert_objects" and _ai_sources_in(
        config.get("items"), ai_refs, ai_variables
    )
    # upsert_objects renders `fields` with its own row as `item`, shadowing any
    # outer loop's: that row is AI only when `items` is.
    field_variables = (
        ai_variables - {"item"} if action_type == "upsert_objects" else ai_variables
    )
    errors = []
    for key, value in sorted((config.get("fields") or {}).items()):
        if key not in fields or fenced(key) is None:
            continue
        sources = _ai_sources_in(value, ai_refs, field_variables)
        if items_from_ai:
            sources |= {
                path for path in _template_paths(value) if path.split(".")[0] == "item"
            }
        for source in sorted(sources):
            errors.append(
                (
                    "action_update_ai_value_on_fenced_field",
                    f"'{key}' only accepts a fixed set of values, so it cannot "
                    f"be set from '{{{{{source}}}}}', which carries an AI "
                    f"answer — branch on it and write the value on each "
                    f"branch instead",
                )
            )
    return errors


def _existing_secret_names(version, nodes):
    """Names resolvable at runtime: workflow-scoped, so the engine looks secrets
    up on the version's own workflow (actions._secrets_context)."""
    referenced = set()
    for node in nodes:
        if node.type == WorkflowNode.Type.ACTION:
            referenced |= _referenced_secret_names(node)
    if not referenced:
        return set()

    return set(
        WorkflowSecret.objects.filter(
            workflow_id=version.workflow_id,
            name__in=referenced,
        ).values_list("name", flat=True)
    )


def _traverse(start_id, adjacency):
    seen = {start_id}
    stack = [start_id]
    while stack:
        for neighbor in adjacency.get(stack.pop(), []):
            if neighbor not in seen:
                seen.add(neighbor)
                stack.append(neighbor)
    return seen


def _error(code, message, node=None, edge=None):
    return {
        "code": code,
        "message": message,
        "node_id": str(node.id) if node else None,
        "edge_id": str(edge.id) if edge else None,
    }
