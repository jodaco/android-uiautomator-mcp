"""Edge case tests for UISnapshot.query()."""

from android_uiautomator_mcp.ui_tree import UISnapshot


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
    **kw,
) -> str:
    return (
        f'<node index="0" text="{text}" resource-id="{resource_id}" '
        f'class="{class_name}" package="com.test" content-desc="{content_desc}" '
        f'checkable="{checkable}" checked="{checked}" clickable="{clickable}" '
        f'enabled="true" focusable="false" focused="false" '
        f'scrollable="{scrollable}" long-clickable="{long_clickable}" '
        f'password="false" selected="false" bounds="{bounds}" />'
    )


class TestQueryContentDesc:
    def test_text_query_matches_content_desc(self):
        """query(text=...) should search content_desc too."""
        xml = _make_xml(_node(content_desc="Navigate up", clickable="true"))
        snap = UISnapshot.from_xml(xml)
        results = snap.query(text="navigate")
        assert len(results) == 1

    def test_text_query_does_not_match_resource_id(self):
        xml = _make_xml(_node(resource_id="com.app:id/toolbar"))
        snap = UISnapshot.from_xml(xml)
        results = snap.query(text="toolbar")
        assert len(results) == 0


class TestQueryClassName:
    def test_partial_class_name_matches_multiple(self):
        xml = _make_xml(
            _node(class_name="android.widget.Button", bounds="[0,0][50,50]"),
            _node(class_name="android.widget.ImageButton", bounds="[50,0][100,50]"),
            _node(class_name="android.widget.TextView", bounds="[0,50][100,100]"),
        )
        snap = UISnapshot.from_xml(xml)
        results = snap.query(class_name="Button")
        assert len(results) == 2


class TestQueryCombinations:
    def test_no_criteria_returns_all(self):
        xml = _make_xml(
            _node(text="A", bounds="[0,0][50,50]"),
            _node(text="B", bounds="[50,0][100,50]"),
        )
        snap = UISnapshot.from_xml(xml)
        results = snap.query()
        assert len(results) == 2

    def test_conflicting_criteria_returns_empty(self):
        """AND logic: text matches but clickable doesn't."""
        xml = _make_xml(_node(text="Gmail", clickable="true"))
        snap = UISnapshot.from_xml(xml)
        results = snap.query(text="Gmail", clickable=False)
        assert len(results) == 0

    def test_resource_id_none_never_matches(self):
        xml = _make_xml(_node(resource_id=""))  # becomes None
        snap = UISnapshot.from_xml(xml)
        results = snap.query(resource_id="anything")
        assert len(results) == 0
