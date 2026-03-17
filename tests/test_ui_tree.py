"""Tests for UI tree parsing and element model."""

from android_uiautomator_mcp.ui_tree import UISnapshot


class TestUISnapshotParsing:
    def test_parses_launcher_dump(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        # Launcher has ~30 nodes, some zero-size might be filtered
        assert snapshot.element_count > 10
        assert len(snapshot.root_eids) >= 1

    def test_element_ids_are_sequential(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        for i, eid in enumerate(sorted(snapshot.elements.keys(), key=lambda e: int(e[1:])), 1):
            assert eid == f"e{i}"

    def test_root_element_is_frame_layout(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        root = snapshot.get(snapshot.root_eids[0])
        assert root is not None
        assert root.short_class == "FrameLayout"

    def test_finds_app_icons(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        # The launcher has Play Store, Gmail, Photos, YouTube, Phone, Messages, Chrome, Camera
        app_names = {"Play Store", "Gmail", "Photos", "YouTube", "Phone", "Messages", "Chrome", "Camera"}
        found_texts = {el.text for el in snapshot.elements.values() if el.text}
        assert app_names.issubset(found_texts)

    def test_clickable_apps_have_flag(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        apps = snapshot.query(text="Gmail")
        assert len(apps) == 1
        assert apps[0].flags.get("clickable", False) is True

    def test_resource_id_stripped(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        # Find the hotseat element (unique resource ID)
        hotseat_els = snapshot.query(resource_id="hotseat")
        assert len(hotseat_els) == 1
        assert hotseat_els[0].resource_id == "hotseat"
        # "workspace" partial-matches "search_container_workspace" too
        workspace_els = snapshot.query(resource_id="workspace")
        assert len(workspace_els) >= 1
        assert any(el.resource_id == "workspace" for el in workspace_els)

    def test_short_class_extraction(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        classes = {el.short_class for el in snapshot.elements.values()}
        assert "TextView" in classes
        assert "ScrollView" in classes
        assert "FrameLayout" in classes

    def test_bounds_parsed_correctly(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        root = snapshot.get(snapshot.root_eids[0])
        assert root is not None
        assert root.bounds == (0, 0, 1080, 2240)

    def test_subtree_returns_descendants(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        # Get hotseat subtree
        hotseat = snapshot.query(resource_id="hotseat")
        assert len(hotseat) == 1
        subtree = snapshot.subtree(hotseat[0].eid, max_depth=2)
        assert len(subtree) > 3  # hotseat + its children

    def test_query_by_clickable(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        clickables = snapshot.query(clickable=True)
        # Should find app icons + search bar + others
        assert len(clickables) >= 8

    def test_query_by_scrollable(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        scrollables = snapshot.query(scrollable=True)
        assert len(scrollables) >= 1  # workspace ScrollView


class TestUISnapshotQuery:
    def test_query_text_case_insensitive(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        results = snapshot.query(text="gmail")
        assert len(results) == 1
        assert results[0].text == "Gmail"

    def test_query_partial_text(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        results = snapshot.query(text="Play")
        assert len(results) == 1
        assert results[0].text == "Play Store"

    def test_query_combined_criteria(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        results = snapshot.query(text="Chrome", clickable=True)
        assert len(results) == 1

    def test_query_no_results(self, launcher_xml: str):
        snapshot = UISnapshot.from_xml(launcher_xml)
        results = snapshot.query(text="nonexistent_app_xyz")
        assert len(results) == 0
