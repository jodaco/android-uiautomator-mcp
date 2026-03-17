"""Tests using the Android Settings fixture for more complex scenarios."""

import re

from android_uiautomator_mcp.ui_tree import UISnapshot
from android_uiautomator_mcp.compression import compress_summary, compress_full


class TestSettingsParsing:
    def test_element_count(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        assert snap.element_count > 15

    def test_all_ids_unique(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        eids = list(snap.elements.keys())
        assert len(eids) == len(set(eids))

    def test_unicode_text_preserved(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        results = snap.query(text="こんにちは")
        assert len(results) >= 1
        assert results[0].text == "こんにちは設定"

    def test_xml_entity_decoded(self, settings_xml: str):
        """&amp; in XML should be decoded to & in text."""
        snap = UISnapshot.from_xml(settings_xml)
        results = snap.query(text="Sound")
        assert len(results) >= 1
        assert "Sound & vibration" in results[0].text


class TestSettingsSummary:
    def test_switch_checked_state_in_output(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        # Wi-Fi row should show checked state from its Switch child
        assert "checked" in output

    def test_long_description_truncated(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        # The Display row has an 85-char summary — should be truncated
        assert "…" in output

    def test_edittext_appears_in_summary(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        assert "EditText" in output

    def test_back_button_content_desc_appears(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        assert "Navigate up" in output

    def test_recycler_view_scrollable_skipped_when_children_interactive(self, settings_xml: str):
        """RecyclerView is scrollable but its children are individually interactive,
        so it's correctly skipped from summary to avoid redundancy."""
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        # RecyclerView should NOT appear — its children are more specific
        assert "RecyclerView" not in output
        # But its children (Wi-Fi, Bluetooth, etc.) should
        assert "Wi-Fi" in output

    def test_header_count_matches_lines(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        lines = output.strip().split("\n")
        count = int(re.search(r"\((\d+) elements\)", lines[0]).group(1))
        assert count == len(lines) - 1

    def test_settings_summary_under_3k_chars(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        output = compress_summary(snap)
        assert len(output) < 3000

    def test_query_switch_by_class_name(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        results = snap.query(class_name="Switch")
        assert len(results) == 2  # Wi-Fi and Bluetooth switches


class TestSettingsFullTree:
    def test_all_ids_resolvable(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        elements = sorted(snap.elements.values(), key=lambda e: int(e.eid[1:]))
        output = compress_full(elements)
        eids = re.findall(r"\[e(\d+)\]", output)
        for num in eids:
            assert snap.get(f"e{num}") is not None

    def test_compression_ratio(self, settings_xml: str):
        snap = UISnapshot.from_xml(settings_xml)
        summary = compress_summary(snap)
        ratio = len(settings_xml) / len(summary)
        assert ratio > 3
