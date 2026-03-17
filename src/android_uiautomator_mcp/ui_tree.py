"""XML parsing, element tree, and BFS ID assignment for UIAutomator dumps."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from collections import deque


# Boolean attributes we track — only True values are interesting
BOOL_ATTRS = [
    "clickable",
    "long-clickable",
    "scrollable",
    "checkable",
    "checked",
    "focusable",
    "focused",
    "selected",
    "password",
    "enabled",
]

# Flags worth showing in compressed output (subset of BOOL_ATTRS)
DISPLAY_FLAGS = [
    "clickable",
    "long-clickable",
    "scrollable",
    "checkable",
    "checked",
    "focused",
    "selected",
    "password",
]

INTERACTIVE_FLAGS = {"clickable", "long-clickable", "scrollable", "checkable"}


def _parse_bounds(bounds_str: str) -> tuple[int, int, int, int]:
    """Parse '[left,top][right,bottom]' into (left, top, right, bottom)."""
    # Format: [0,0][1080,2240]
    parts = bounds_str.replace("][", ",").strip("[]")
    left, top, right, bottom = (int(x) for x in parts.split(","))
    return left, top, right, bottom


def _short_class(class_name: str) -> str:
    """Extract short class name: 'android.widget.TextView' -> 'TextView'."""
    return class_name.rsplit(".", 1)[-1] if "." in class_name else class_name


def _short_resource_id(resource_id: str) -> str | None:
    """Strip package prefix: 'com.app:id/toolbar' -> 'toolbar'. Returns None if empty."""
    if not resource_id:
        return None
    return resource_id.split("/", 1)[-1] if "/" in resource_id else resource_id


@dataclass
class UIElement:
    """A single UI element parsed from UIAutomator XML."""

    eid: str  # "e1", "e2", ...
    class_name: str  # Full class name
    short_class: str  # Last segment
    resource_id: str | None  # Stripped of package prefix
    text: str | None
    content_desc: str | None
    bounds: tuple[int, int, int, int]  # left, top, right, bottom
    flags: dict[str, bool]  # Only stores True flags from BOOL_ATTRS
    parent_eid: str | None
    children_eids: list[str] = field(default_factory=list)
    depth: int = 0

    @property
    def is_interactive(self) -> bool:
        return any(self.flags.get(f, False) for f in INTERACTIVE_FLAGS)

    @property
    def is_editable(self) -> bool:
        return "EditText" in self.class_name

    @property
    def has_meaningful_content(self) -> bool:
        return bool(self.text or self.content_desc)

    @property
    def is_visible_in_summary(self) -> bool:
        """Should this element appear in summary mode?"""
        return self.is_interactive or self.has_meaningful_content or self.is_editable

    @property
    def display_flags(self) -> list[str]:
        """Flags worth showing in compressed output."""
        return [f for f in DISPLAY_FLAGS if self.flags.get(f, False)]

    @property
    def width(self) -> int:
        return self.bounds[2] - self.bounds[0]

    @property
    def height(self) -> int:
        return self.bounds[3] - self.bounds[1]


class UISnapshot:
    """Parsed UI hierarchy with element lookup by ID."""

    def __init__(
        self,
        elements: dict[str, UIElement],
        root_eids: list[str],
        timestamp: float = 0.0,
    ):
        self.elements = elements
        self.root_eids = root_eids
        self.timestamp = timestamp

    @classmethod
    def from_xml(cls, xml_str: str, timestamp: float = 0.0) -> UISnapshot:
        """Parse UIAutomator XML dump into a UISnapshot."""
        root = ET.fromstring(xml_str)
        elements: dict[str, UIElement] = {}
        root_eids: list[str] = []
        counter = 1

        # BFS traversal for stable ID assignment
        queue: deque[tuple[ET.Element, str | None, int]] = deque()

        # The root <hierarchy> element contains child <node> elements
        for child in root:
            queue.append((child, None, 0))

        while queue:
            xml_node, parent_eid, depth = queue.popleft()

            if xml_node.tag != "node":
                continue

            # Parse bounds and skip zero-size elements
            bounds_str = xml_node.get("bounds", "[0,0][0,0]")
            bounds = _parse_bounds(bounds_str)
            width = bounds[2] - bounds[0]
            height = bounds[3] - bounds[1]
            if width <= 0 or height <= 0:
                # Still process children — they might have valid bounds
                for child in xml_node:
                    queue.append((child, parent_eid, depth))
                continue

            eid = f"e{counter}"
            counter += 1

            # Parse boolean flags — only store True values
            flags = {}
            for attr in BOOL_ATTRS:
                if xml_node.get(attr, "false") == "true":
                    flags[attr] = True

            text = xml_node.get("text", "").strip() or None
            content_desc = xml_node.get("content-desc", "").strip() or None
            class_name = xml_node.get("class", "android.view.View")

            element = UIElement(
                eid=eid,
                class_name=class_name,
                short_class=_short_class(class_name),
                resource_id=_short_resource_id(xml_node.get("resource-id", "")),
                text=text,
                content_desc=content_desc,
                bounds=bounds,
                flags=flags,
                parent_eid=parent_eid,
                depth=depth,
            )

            elements[eid] = element

            if parent_eid is None:
                root_eids.append(eid)
            elif parent_eid in elements:
                elements[parent_eid].children_eids.append(eid)

            # Enqueue children
            for child in xml_node:
                queue.append((child, eid, depth + 1))

        return cls(elements, root_eids, timestamp)

    def get(self, eid: str) -> UIElement | None:
        return self.elements.get(eid)

    def subtree(self, eid: str, max_depth: int = 100) -> list[UIElement]:
        """Get an element and all descendants up to max_depth levels deep."""
        root = self.elements.get(eid)
        if not root:
            return []

        result = []
        queue: deque[tuple[UIElement, int]] = deque([(root, 0)])
        while queue:
            el, depth = queue.popleft()
            result.append(el)
            if depth < max_depth:
                for child_eid in el.children_eids:
                    child = self.elements.get(child_eid)
                    if child:
                        queue.append((child, depth + 1))
        return result

    def query(
        self,
        text: str | None = None,
        class_name: str | None = None,
        resource_id: str | None = None,
        clickable: bool | None = None,
        scrollable: bool | None = None,
    ) -> list[UIElement]:
        """Find elements matching all given criteria (AND logic)."""
        results = []
        for el in self.elements.values():
            if text is not None:
                el_text = (el.text or "") + " " + (el.content_desc or "")
                if text.lower() not in el_text.lower():
                    continue
            if class_name is not None:
                if class_name.lower() not in el.class_name.lower():
                    continue
            if resource_id is not None:
                if not el.resource_id or resource_id.lower() not in el.resource_id.lower():
                    continue
            if clickable is not None:
                if el.flags.get("clickable", False) != clickable:
                    continue
            if scrollable is not None:
                if el.flags.get("scrollable", False) != scrollable:
                    continue
            results.append(el)
        return results

    @property
    def element_count(self) -> int:
        return len(self.elements)
