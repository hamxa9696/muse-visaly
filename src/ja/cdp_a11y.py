"""Real accessibility-tree inventory via CDP (Muse Visaly Bit 25).

Bit 2's accessibility inventory is computed in the page, because the
candidate-browser helper has no Playwright/CDP. The automatic walker does:
Chromium's own accessibility tree (``Accessibility.getFullAXTree``) is what
a screen reader actually meets, and it can see controls the in-page
computation approximates or misses (a zero-height aria textbox, a canvas
with an accessible name, enterprise-portal custom widgets). So the walker
collects it as a fourth ledger witness and ``ja.ledger`` reconciles it
exactly like the other three: a control only CDP sees is parked as a
disagreement, never silently skipped.

Privacy: an AX node carries the candidate's typed value; this module reads
only whether a value is present and never retains, returns or logs the
value itself. DOM attributes are read for identity only (the ledger stamp,
id, name, type) — never ``value``.

Graceful absence: the helper path never calls this, and any failure
(non-Chromium browser, CDP refused, page gone) returns ``None`` so the
three in-page witnesses judge the step exactly as before.
"""

import logging

log = logging.getLogger(__name__)
QUESTION_ROLES = {
    "textbox", "searchbox", "combobox", "listbox", "radio", "checkbox",
    "switch", "slider", "spinbutton",
}
NAV_ROLES = {"button", "link", "tab", "menuitem", "treeitem"}


def _props(node):
    out = {}
    for prop in node.get("properties") or []:
        value = (prop.get("value") or {}).get("value")
        out[prop.get("name")] = value
    return out


def _attrs_by_backend(root):
    """backendNodeId -> {attribute: value} for identity attributes only."""
    found = {}

    def walk(node):
        if not isinstance(node, dict):
            return
        attrs = node.get("attributes") or []
        pairs = dict(zip(attrs[0::2], attrs[1::2]))
        keep = {k: pairs[k] for k in
                ("data-visaly-ledger", "id", "name", "type") if k in pairs}
        if keep and node.get("backendNodeId") is not None:
            found[node["backendNodeId"]] = keep
        for key in ("children", "shadowRoots", "pseudoElements"):
            for child in node.get(key) or []:
                walk(child)
        for key in ("contentDocument", "templateContent"):
            if node.get(key):
                walk(node[key])

    walk(root or {})
    return found


def ax_entries(ax_nodes, dom_root=None, inventories=None):
    """Turn CDP AX nodes into ledger entries. Pure and testable.

    ``inventories`` (the in-page readings) maps a stamped ledger id to the
    entry the collector made, so a CDP node for the same element merges
    with it (groups/composites keep counting once) instead of duplicating.
    A node with no in-page twin stands alone and reconciliation parks it
    as a disagreement.
    """
    attrs = _attrs_by_backend(dom_root)
    by_id = {}
    for entries in (inventories or {}).values():
        for entry in entries or []:
            if isinstance(entry, dict) and entry.get("id"):
                by_id.setdefault(str(entry["id"]), entry)
    nodes = [n for n in ax_nodes or [] if isinstance(n, dict)]
    parents = {n.get("nodeId"): n for n in nodes}

    def group_name(node):
        parent = parents.get(node.get("parentId"))
        seen = 0
        while parent is not None and seen < 8:
            role = ((parent.get("role") or {}).get("value") or "").lower()
            name = ((parent.get("name") or {}).get("value") or "").strip()
            if role in ("group", "radiogroup") and name:
                return name, parent.get("backendDOMNodeId")
            parent = parents.get(parent.get("parentId"))
            seen += 1
        return "", None

    entries = []
    for node in nodes:
        if node.get("ignored"):
            continue  # aria-hidden / hidden: the tree itself does not see it
        role = ((node.get("role") or {}).get("value") or "").strip()
        role_key = role.lower()
        name = ((node.get("name") or {}).get("value") or "").strip()[:200]
        backend = node.get("backendDOMNodeId")
        identity = attrs.get(backend) or {}
        mapped = by_id.get(str(identity.get("data-visaly-ledger") or ""))
        is_canvas = role_key == "canvas"
        if role_key not in QUESTION_ROLES and role_key not in NAV_ROLES \
                and not is_canvas:
            continue
        if role_key in NAV_ROLES and mapped is None:
            continue  # navigation the in-page inventories already judge
        if is_canvas and mapped is None and not name:
            continue  # decoration or a chart, as in the in-page collector
        props = _props(node)
        # presence only: the value itself is the candidate's and never kept
        raw_value = (node.get("value") or {}).get("value")
        value_present = bool(str(raw_value).strip()) if raw_value is not None \
            else False
        if props.get("checked") in (True, "true") or \
                props.get("selected") in (True, "true"):
            value_present = True
        entry = {
            "id": (mapped or {}).get("id") or f"cdp:{backend or node.get('nodeId')}",
            "label": name,
            "type": (mapped or {}).get("type") or identity.get("type") or role_key,
            "role": role_key,
            "required": bool(props.get("required")),
            "question": role_key in QUESTION_ROLES or is_canvas,
            "value_present": value_present,
            "expected": list((mapped or {}).get("expected") or
                             ["dom", "a11y", "tab", "cdp"]),
        }
        if props.get("disabled"):
            entry["disabled"] = True
        if props.get("readonly"):
            entry["readonly"] = True
        if mapped is not None:
            if mapped.get("group"):
                entry["group"] = mapped["group"]
                entry["label"] = mapped.get("label") or name
            if mapped.get("question") is False:
                entry["question"] = False
                entry["not_question_reason"] = \
                    mapped.get("not_question_reason") or "not a question"
            for flag in ("honeypot", "signature"):
                if mapped.get(flag):
                    entry[flag] = True
            if mapped.get("uninspectable"):
                entry["uninspectable"] = mapped["uninspectable"]
        elif role_key in ("radio", "checkbox"):
            label, parent_backend = group_name(node)
            if label:
                entry["label"] = label[:200]
                entry["group"] = f"cdp-group:{parent_backend or label}"
            elif identity.get("name"):
                entry["group"] = f"{role_key}:{identity['name']}"
        if is_canvas and "sign" in name.lower():
            entry["signature"] = True
            entry["label"] = name
        elif is_canvas and mapped is None:
            entry["uninspectable"] = ("Visaly cannot look inside this drawn "
                                      "box: fill it in yourself")
            entry["label"] = name or "a drawn box"
        entries.append(entry)
    return entries


def collect(page, inventories=None):
    """The CDP witness for one walker page, or None when unavailable.

    Never raises: accounting must not break a fill that worked, and the
    helper path (candidate's own browser) has no CDP at all.
    """
    session = None
    try:
        session = page.context.new_cdp_session(page)
        ax = session.send("Accessibility.getFullAXTree")
        dom = session.send("DOM.getDocument", {"depth": -1, "pierce": True})
        return ax_entries(ax.get("nodes"), dom.get("root"), inventories)
    except Exception:  # noqa: BLE001 - graceful absence, three witnesses judge
        return None
    finally:
        if session is not None:
            try:
                session.detach()
            except Exception as error:  # noqa: BLE001 - detach is cleanup
                log.warning("CDP session detach failed: %s", error)
