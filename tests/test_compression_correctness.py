"""Correctness tests for compression output."""

import re

from android_uiautomator_mcp.ui_tree import UISnapshot
from android_uiautomator_mcp.compression import compress_full, compress_summary


def _make_xml(*nodes: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8" ?><hierarchy rotation="0">{"".join(nodes)}</hierarchy>'


def _node(
    text="",
    resource_id="",
    class_name="android.view.View",
    content_desc="",
    bounds="[0,0][100,100]",
    clickable="false",
    checkable="false",
    checked="false",
    scrollable="false",
    long_clickable="false",
    focusable="false",
    enabled="true",
    children="",
) -> str:
    return (
        f'<node index="0" text="{text}" resource-id="{resource_id}" '
        f'class="{class_name}" package="com.test" content-desc="{content_desc}" '
        f'checkable="{checkable}" checked="{checked}" clickable="{clickable}" '
        f'enabled="{enabled}" focusable="{focusable}" '
        f'focused="false" scrollable="{scrollable}" long-clickable="{long_clickable}" '
        f'password="false" selected="false" bounds="{bounds}">{children}</node>'
    )


class TestCompressFullFormat:
    def test_indentation_reflects_depth(self):
        child = _node(text="child", bounds="[0,50][100,100]")
        parent = _node(bounds="[0,0][200,200]", children=child)
        xml = _make_xml(parent)
        snap = UISnapshot.from_xml(xml)
        elements = sorted(snap.elements.values(), key=lambda e: int(e.eid[1:]))
        output = compress_full(elements)
        lines = output.split("\n")
        assert not lines[0].startswith(" ")  # parent: no indent
        assert lines[1].startswith("  ")  # child: 2 spaces
        assert not lines[1].startswith("    ")  # not 4 spaces

    def test_base_depth_override(self):
        """Passing base_depth makes indentation relative."""
        child = _node(text="child", bounds="[0,50][100,100]")
        parent = _node(bounds="[0,0][200,200]", children=child)
        xml = _make_xml(parent)
        snap = UISnapshot.from_xml(xml)

        # Manually set depths as if this were a deep subtree
        for el in snap.elements.values():
            el.depth += 5

        elements = sorted(snap.elements.values(), key=lambda e: int(e.eid[1:]))
        output = compress_full(elements, base_depth=5)
        lines = output.split("\n")
        assert not lines[0].startswith(" ")  # relative depth 0
        assert lines[1].startswith("  ")  # relative depth 1

    def test_text_truncation_boundary(self):
        # Exactly 50 chars: no truncation
        text_50 = "A" * 50
        xml = _make_xml(_node(text=text_50))
        snap = UISnapshot.from_xml(xml)
        el = list(snap.elements.values())[0]
        output = compress_full([el])
        assert f'"{text_50}"' in output

        # 51 chars: truncated
        text_51 = "B" * 51
        xml2 = _make_xml(_node(text=text_51))
        snap2 = UISnapshot.from_xml(xml2)
        el2 = list(snap2.elements.values())[0]
        output2 = compress_full([el2])
        assert "…" in output2
        assert text_51 not in output2

    def test_content_desc_omitted_when_same_as_text(self):
        xml = _make_xml(_node(text="Gmail", content_desc="Gmail", clickable="true"))
        snap = UISnapshot.from_xml(xml)
        el = list(snap.elements.values())[0]
        output = compress_full([el])
        # "Gmail" should appear exactly once (as text), not twice
        assert output.count("Gmail") == 1


class TestCompressSummaryCorrectness:
    def test_header_count_matches_line_count(self, launcher_xml: str):
        snap = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snap)
        lines = output.strip().split("\n")
        header = lines[0]
        count = int(re.search(r"\((\d+) elements\)", header).group(1))
        assert count == len(lines) - 1  # minus header

    def test_all_element_ids_in_full_output_resolvable(self, launcher_xml: str):
        snap = UISnapshot.from_xml(launcher_xml)
        elements = sorted(snap.elements.values(), key=lambda e: int(e.eid[1:]))
        output = compress_full(elements)
        eids = re.findall(r"\[e(\d+)\]", output)
        for num in eids:
            assert snap.get(f"e{num}") is not None

    def test_pure_layout_container_excluded_from_summary(self):
        """A non-interactive container should not appear; its child should."""
        child = _node(
            text="Visible", class_name="android.widget.TextView",
            clickable="true", bounds="[0,50][100,100]",
        )
        container = _node(
            class_name="android.widget.FrameLayout",
            bounds="[0,0][200,200]", children=child,
        )
        xml = _make_xml(container)
        snap = UISnapshot.from_xml(xml)
        output = compress_summary(snap)
        assert "Visible" in output
        # Container should not have its own line
        lines = [l for l in output.split("\n") if "FrameLayout" in l]
        assert len(lines) == 0

    def test_interactive_container_collapses_text_children(self):
        """A clickable container with non-interactive text children should collapse."""
        t1 = _node(text="Wi-Fi", class_name="android.widget.TextView", bounds="[0,0][200,50]")
        t2 = _node(text="Connected", class_name="android.widget.TextView", bounds="[0,50][200,100]")
        container = _node(
            class_name="android.widget.LinearLayout",
            clickable="true", bounds="[0,0][300,150]", children=t1 + t2,
        )
        xml = _make_xml(container)
        snap = UISnapshot.from_xml(xml)
        output = compress_summary(snap)
        # Should see collapsed form with >
        assert ">" in output
        assert "Wi-Fi" in output
        assert "Connected" in output
        # Should be a single element in summary (the container)
        lines = output.strip().split("\n")
        assert len(lines) == 2  # header + 1 collapsed line

    def test_interactive_container_with_interactive_children_skipped(self):
        """Container is skipped when children are individually interactive."""
        btn1 = _node(
            text="OK", class_name="android.widget.Button",
            clickable="true", bounds="[0,0][100,50]",
        )
        btn2 = _node(
            text="Cancel", class_name="android.widget.Button",
            clickable="true", bounds="[100,0][200,50]",
        )
        container = _node(
            class_name="android.widget.LinearLayout",
            clickable="true", bounds="[0,0][300,100]", children=btn1 + btn2,
        )
        xml = _make_xml(container)
        snap = UISnapshot.from_xml(xml)
        output = compress_summary(snap)
        # Both buttons appear individually
        assert "OK" in output
        assert "Cancel" in output
        # Container line with ">" collapse should not appear
        lines = [l for l in output.split("\n")[1:] if "LinearLayout" in l and ">" in l]
        assert len(lines) == 0

    def test_summary_sorted_top_to_bottom_left_to_right(self):
        a = _node(text="Bottom", clickable="true", bounds="[0,100][100,200]")
        b = _node(text="TopLeft", clickable="true", bounds="[0,0][50,50]")
        c = _node(text="TopRight", clickable="true", bounds="[50,0][100,50]")
        xml = _make_xml(a + b + c)
        snap = UISnapshot.from_xml(xml)
        output = compress_summary(snap)
        lines = output.strip().split("\n")[1:]  # skip header
        texts = [re.search(r'"([^"]+)"', l).group(1) for l in lines]
        assert texts == ["TopLeft", "TopRight", "Bottom"]

    def test_consumed_children_not_duplicated(self):
        """Text children collapsed into a container should not also appear as separate lines."""
        t1 = _node(text="Label", class_name="android.widget.TextView", bounds="[0,0][200,50]")
        container = _node(
            class_name="android.widget.LinearLayout",
            clickable="true", bounds="[0,0][300,100]", children=t1,
        )
        xml = _make_xml(container)
        snap = UISnapshot.from_xml(xml)
        output = compress_summary(snap)
        # "Label" should appear exactly once
        assert output.count("Label") == 1
