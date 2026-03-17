"""Compact text representation of UI element trees for LLM consumption."""

from __future__ import annotations

from .ui_tree import UIElement, UISnapshot

# Max text length before truncation in compact output
MAX_TEXT_LEN = 50


def _truncate(text: str, max_len: int = MAX_TEXT_LEN) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1] + "…"


def _format_element_line(el: UIElement, indent: int = 0) -> str:
    """Format a single element as a compact one-liner.

    Example: [e4] ImageButton #back_btn (Navigate up) [0,48][96,144] clickable
    """
    parts: list[str] = []

    # Indent
    prefix = "  " * indent

    # Element ID and short class
    parts.append(f"{prefix}[{el.eid}] {el.short_class}")

    # Text (quoted)
    if el.text:
        parts.append(f'"{_truncate(el.text)}"')

    # Resource ID
    if el.resource_id:
        parts.append(f"#{el.resource_id}")

    # Content description (in parens) — skip if same as text
    if el.content_desc and el.content_desc != el.text:
        parts.append(f"({_truncate(el.content_desc)})")

    # Bounds
    l, t, r, b = el.bounds
    parts.append(f"[{l},{t}][{r},{b}]")

    # Flags
    flags = el.display_flags
    if flags:
        parts.append(" ".join(flags))

    return " ".join(parts)


def compress_full(elements: list[UIElement], base_depth: int | None = None) -> str:
    """Render a list of elements as a compact indented tree.

    Args:
        elements: Elements to render (typically from UISnapshot.subtree()).
        base_depth: If set, depths are relative to this. Otherwise uses first element's depth.
    """
    if not elements:
        return "(empty)"

    if base_depth is None:
        base_depth = elements[0].depth

    lines: list[str] = []
    for el in elements:
        indent = el.depth - base_depth
        lines.append(_format_element_line(el, indent=max(0, indent)))

    return "\n".join(lines)


def compress_summary(snapshot: UISnapshot) -> str:
    """Render only interactive/meaningful elements as a flat summary.

    This is the primary output for get_screen_summary — designed to be
    as compact as possible while giving the LLM everything it needs to
    decide what to tap/type/swipe.
    """
    # First pass: collect candidate elements
    candidates: list[UIElement] = []
    for el in snapshot.elements.values():
        if not el.is_visible_in_summary:
            continue
        if _is_pure_layout_container(el, snapshot):
            continue
        candidates.append(el)

    # Second pass: deduplicate — if an interactive container's children all
    # appear individually, skip the container (its children are more specific).
    # Conversely, if an interactive container will be collapsed (its children
    # have text but aren't individually interactive), keep the container and
    # mark children as "consumed" so they don't appear twice.
    consumed_eids: set[str] = set()
    skip_eids: set[str] = set()

    for el in candidates:
        if not el.is_interactive or not el.children_eids or el.text or el.content_desc:
            continue
        # Check if children are individually interactive
        descendant_eids = _all_descendant_eids(el, snapshot)
        interactive_descendants = [
            eid for eid in descendant_eids
            if snapshot.get(eid) and snapshot.get(eid).is_interactive  # type: ignore[union-attr]
        ]
        if interactive_descendants:
            # Children are interactive on their own — skip this container
            skip_eids.add(el.eid)
        else:
            # Children aren't interactive — collapse them into this container
            consumed_eids.update(descendant_eids)

    summary_elements = [
        el for el in candidates
        if el.eid not in skip_eids and el.eid not in consumed_eids
    ]

    # Sort by vertical then horizontal position for natural reading order
    summary_elements.sort(key=lambda e: (e.bounds[1], e.bounds[0]))

    lines: list[str] = []
    lines.append(f"=== Screen Summary ({len(summary_elements)} elements) ===")

    for el in summary_elements:
        lines.append(_format_summary_line(el, snapshot))

    return "\n".join(lines)


def _all_descendant_eids(el: UIElement, snapshot: UISnapshot) -> set[str]:
    """Get all descendant element IDs (not including el itself)."""
    result: set[str] = set()
    queue = list(el.children_eids)
    while queue:
        eid = queue.pop()
        if eid in result:
            continue
        result.add(eid)
        child = snapshot.get(eid)
        if child:
            queue.extend(child.children_eids)
    return result


def _format_summary_line(el: UIElement, snapshot: UISnapshot) -> str:
    """Format an element for summary mode.

    For clickable containers with text children, collapses into:
    [e6] Layout > "Wi-Fi" + Switch checked [0,168][1080,312] clickable
    """
    # Check if this is a clickable container with text children
    if el.is_interactive and el.children_eids and not el.text and not el.content_desc:
        child_texts = _collect_child_texts(el, snapshot)
        if child_texts:
            parts = [f"[{el.eid}] {el.short_class} > {' + '.join(child_texts)}"]
            l, t, r, b = el.bounds
            parts.append(f"[{l},{t}][{r},{b}]")
            flags = el.display_flags
            if flags:
                parts.append(" ".join(flags))
            return " ".join(parts)

    # Standard single-element line (no indent in summary mode)
    return _format_element_line(el, indent=0)


def _collect_child_texts(el: UIElement, snapshot: UISnapshot, max_depth: int = 3) -> list[str]:
    """Collect text representations from immediate descendants for collapsing."""
    texts: list[str] = []
    queue = list(el.children_eids)
    depth = 0

    visited: set[str] = set()
    current_level = list(el.children_eids)

    while current_level and depth < max_depth:
        next_level: list[str] = []
        for child_eid in current_level:
            if child_eid in visited:
                continue
            visited.add(child_eid)
            child = snapshot.get(child_eid)
            if not child:
                continue

            if child.text:
                desc = f'"{_truncate(child.text, 30)}"'
                # Add notable flags
                child_flags = [f for f in child.display_flags if f != "clickable"]
                if child_flags:
                    desc += f" ({' '.join(child_flags)})"
                texts.append(desc)
            elif child.content_desc:
                texts.append(f"({_truncate(child.content_desc, 30)})")
            elif child.short_class not in ("View", "FrameLayout", "LinearLayout", "RelativeLayout", "ViewGroup"):
                # Non-text widget like Switch, CheckBox, ImageView
                desc = child.short_class
                if child.resource_id:
                    desc += f" #{child.resource_id}"
                child_flags = child.display_flags
                if child_flags:
                    desc += f" {' '.join(child_flags)}"
                texts.append(desc)

            next_level.extend(child.children_eids)

        current_level = next_level
        depth += 1

    return texts


def _is_pure_layout_container(el: UIElement, snapshot: UISnapshot) -> bool:
    """Check if an element is a layout container with no direct content.

    Returns True if the element:
    - Has no text or content_desc
    - Has children that are individually visible in summary
    - Is not interactive itself (not clickable/scrollable)

    These containers add no value to the summary — their children
    already appear individually.
    """
    if el.text or el.content_desc:
        return False
    if el.is_interactive:
        return False
    if el.is_editable:
        return False
    if not el.children_eids:
        return False

    # It's a pure layout container — its children will represent it
    return True
