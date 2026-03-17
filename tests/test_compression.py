"""Tests for compression output format and ratios."""

from android_uiautomator_mcp.ui_tree import UISnapshot
from android_uiautomator_mcp.compression import compress_full, compress_summary


class TestCompressFull:
    def test_produces_output(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        all_elements = list(snapshot.elements.values())
        all_elements.sort(key=lambda e: int(e.eid[1:]))
        output = compress_full(all_elements)
        assert len(output) > 0

    def test_compression_ratio(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        all_elements = list(snapshot.elements.values())
        all_elements.sort(key=lambda e: int(e.eid[1:]))
        output = compress_full(all_elements)
        ratio = len(launcher_xml) / len(output)
        # Expect at least 3x compression for full tree
        assert ratio > 3, f"Full tree compression ratio was only {ratio:.1f}x"

    def test_contains_element_ids(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        all_elements = list(snapshot.elements.values())
        all_elements.sort(key=lambda e: int(e.eid[1:]))
        output = compress_full(all_elements)
        assert "[e1]" in output
        assert "[e2]" in output

    def test_contains_app_names(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        all_elements = list(snapshot.elements.values())
        all_elements.sort(key=lambda e: int(e.eid[1:]))
        output = compress_full(all_elements)
        assert '"Gmail"' in output
        assert '"Chrome"' in output

    def test_shows_resource_ids(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        all_elements = list(snapshot.elements.values())
        all_elements.sort(key=lambda e: int(e.eid[1:]))
        output = compress_full(all_elements)
        assert "#workspace" in output
        assert "#hotseat" in output

    def test_shows_flags(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        all_elements = list(snapshot.elements.values())
        all_elements.sort(key=lambda e: int(e.eid[1:]))
        output = compress_full(all_elements)
        assert "clickable" in output
        assert "scrollable" in output

    def test_subtree_compression(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        hotseat = snapshot.query(resource_id="hotseat")
        subtree = snapshot.subtree(hotseat[0].eid)
        output = compress_full(subtree)
        assert "Phone" in output
        assert "Camera" in output


class TestCompressSummary:
    def test_produces_header(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        assert output.startswith("=== Screen Summary")

    def test_massive_compression_ratio(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        ratio = len(launcher_xml) / len(output)
        # Summary should achieve at least 5x compression
        assert ratio > 5, f"Summary compression ratio was only {ratio:.1f}x"

    def test_contains_interactive_elements(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        # All app icons should be present
        for app in ["Play Store", "Gmail", "Photos", "YouTube", "Phone", "Messages", "Chrome", "Camera"]:
            assert app in output, f"Missing app: {app}"

    def test_excludes_pure_layout_containers(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        lines = output.strip().split("\n")
        # Summary shouldn't have deeply nested layout containers with no content
        for line in lines[1:]:  # Skip header
            assert "[e" in line  # Every line should have an element ID

    def test_includes_date_text(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        assert "Mon, Aug 22" in output

    def test_summary_under_2k_chars(self, launcher_xml: str):
        """Summary for a simple launcher should be well under 2k chars."""
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        assert len(output) < 2000, f"Summary is {len(output)} chars, expected < 2000"

    def test_element_ids_can_be_looked_up(self, launcher_xml: str):
        """Verify that element IDs in summary output exist in the snapshot."""
        snapshot = UISnapshot.from_xml(launcher_xml)
        output = compress_summary(snapshot)
        import re
        eids = re.findall(r"\[e(\d+)\]", output)
        for eid_num in eids:
            eid = f"e{eid_num}"
            assert snapshot.get(eid) is not None, f"Element {eid} from summary not found in snapshot"
