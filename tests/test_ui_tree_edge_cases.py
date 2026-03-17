"""Edge case tests for UI tree parsing."""

from android_uiautomator_mcp.ui_tree import UISnapshot
from android_uiautomator_mcp.compression import compress_full, compress_summary


def _make_xml(*nodes: str) -> str:
    """Wrap node XML strings in a hierarchy root."""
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
    focused="false",
    selected="false",
    password="false",
    enabled="true",
    children="",
    package="com.test",
) -> str:
    return (
        f'<node index="0" text="{text}" resource-id="{resource_id}" '
        f'class="{class_name}" package="{package}" content-desc="{content_desc}" '
        f'checkable="{checkable}" checked="{checked}" clickable="{clickable}" '
        f'enabled="{enabled}" focusable="{focusable}" focused="{focused}" '
        f'scrollable="{scrollable}" long-clickable="{long_clickable}" '
        f'password="{password}" selected="{selected}" bounds="{bounds}">'
        f'{children}</node>'
    )


class TestEmptyAndDegenerateTrees:
    def test_empty_hierarchy_produces_empty_snapshot(self):
        xml = '<?xml version="1.0" ?><hierarchy rotation="0"></hierarchy>'
        snap = UISnapshot.from_xml(xml)
        assert snap.element_count == 0
        assert snap.root_eids == []
        assert compress_full([]) == "(empty)"
        output = compress_summary(snap)
        assert "0 elements" in output

    def test_all_zero_size_elements_produces_empty_snapshot(self):
        xml = _make_xml(
            _node(bounds="[0,0][0,0]"),
            _node(bounds="[50,50][50,50]"),
            _node(bounds="[0,0][100,0]"),  # zero height
        )
        snap = UISnapshot.from_xml(xml)
        assert snap.element_count == 0

    def test_zero_size_parent_children_reparented(self):
        """Children of a zero-size parent should be parented to the grandparent."""
        child1 = _node(text="Child1", bounds="[0,0][100,50]")
        child2 = _node(text="Child2", bounds="[0,50][100,100]")
        zero_parent = _node(bounds="[0,0][0,0]", children=child1 + child2)
        grandparent = _node(bounds="[0,0][200,200]", children=zero_parent)
        xml = _make_xml(grandparent)
        snap = UISnapshot.from_xml(xml)

        # Grandparent + 2 children (zero parent skipped)
        assert snap.element_count == 3
        gp = snap.get("e1")
        assert gp is not None
        # Both children should be reparented to grandparent
        c1 = snap.query(text="Child1")[0]
        c2 = snap.query(text="Child2")[0]
        assert c1.parent_eid == "e1"
        assert c2.parent_eid == "e1"
        assert c1.eid in gp.children_eids
        assert c2.eid in gp.children_eids


class TestBFSOrdering:
    def test_bfs_ids_breadth_first_not_depth_first(self):
        """BFS should assign IDs level by level, not depth-first."""
        # Tree:  root -> [A -> [C], B]
        # BFS order: root=e1, A=e2, B=e3, C=e4
        c = _node(text="C", bounds="[0,50][50,100]")
        a = _node(text="A", bounds="[0,0][50,50]", children=c)
        b = _node(text="B", bounds="[50,0][100,50]")
        root = _node(bounds="[0,0][200,200]", children=a + b)
        xml = _make_xml(root)
        snap = UISnapshot.from_xml(xml)

        root_el = snap.get("e1")
        a_el = snap.query(text="A")[0]
        b_el = snap.query(text="B")[0]
        c_el = snap.query(text="C")[0]

        assert root_el is not None
        # A and B are at the same level — A before B in document order
        assert int(a_el.eid[1:]) < int(b_el.eid[1:])
        # B before C because B is at depth 1, C at depth 2
        assert int(b_el.eid[1:]) < int(c_el.eid[1:])


class TestTextAndAttributeParsing:
    def test_unicode_text_preserved(self):
        xml = _make_xml(_node(text="こんにちは", content_desc="日本語テスト"))
        snap = UISnapshot.from_xml(xml)
        el = list(snap.elements.values())[0]
        assert el.text == "こんにちは"
        assert el.content_desc == "日本語テスト"
        output = compress_full([el])
        assert "こんにちは" in output

    def test_whitespace_only_text_becomes_none(self):
        xml = _make_xml(_node(text="   "))
        snap = UISnapshot.from_xml(xml)
        el = list(snap.elements.values())[0]
        assert el.text is None
        assert not el.has_meaningful_content

    def test_missing_bounds_filtered_as_zero_size(self):
        # Node with no bounds attribute at all — defaults to [0,0][0,0]
        node = (
            '<node index="0" text="ghost" resource-id="" '
            'class="android.view.View" package="com.test" content-desc="" '
            'checkable="false" checked="false" clickable="false" '
            'enabled="true" focusable="false" focused="false" '
            'scrollable="false" long-clickable="false" '
            'password="false" selected="false">'
            '</node>'
        )
        xml = _make_xml(node)
        snap = UISnapshot.from_xml(xml)
        assert snap.element_count == 0

    def test_resource_id_without_slash_returned_as_is(self):
        xml = _make_xml(_node(resource_id="plain_id"))
        snap = UISnapshot.from_xml(xml)
        el = list(snap.elements.values())[0]
        assert el.resource_id == "plain_id"

    def test_resource_id_empty_becomes_none(self):
        xml = _make_xml(_node(resource_id=""))
        snap = UISnapshot.from_xml(xml)
        el = list(snap.elements.values())[0]
        assert el.resource_id is None


class TestSubtreeAndDepth:
    def test_subtree_max_depth_zero_returns_only_root(self):
        child = _node(text="child", bounds="[0,50][100,100]")
        parent = _node(bounds="[0,0][200,200]", children=child)
        xml = _make_xml(parent)
        snap = UISnapshot.from_xml(xml)
        result = snap.subtree("e1", max_depth=0)
        assert len(result) == 1
        assert result[0].eid == "e1"

    def test_subtree_unknown_eid_returns_empty(self):
        xml = _make_xml(_node(text="hello"))
        snap = UISnapshot.from_xml(xml)
        assert snap.subtree("e9999") == []

    def test_element_depth_matches_tree_depth(self):
        grandchild = _node(text="gc", bounds="[0,60][50,90]")
        child = _node(text="c", bounds="[0,30][50,60]", children=grandchild)
        root = _node(bounds="[0,0][100,100]", children=child)
        xml = _make_xml(root)
        snap = UISnapshot.from_xml(xml)

        root_el = snap.get("e1")
        child_el = snap.query(text="c")[0]
        gc_el = snap.query(text="gc")[0]
        assert root_el.depth == 0
        assert child_el.depth == 1
        assert gc_el.depth == 2
