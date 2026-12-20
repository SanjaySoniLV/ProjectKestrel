"""Unit tests for metadata_writer.py - XMP sidecar writing."""

import pytest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from metadata_writer import write_xmp_metadata, _safe_sidecar_path, _strip_favorite_keyword


pytestmark = pytest.mark.unit


# XMP namespace constant for matching kestrel-written files
_KESTREL_NS = 'http://ns.projectkestrel.app/xmp/1.0/'


class TestWriteBasicXMP:
    """Tests for basic XMP writing behavior."""

    def test_write_basic_xmp_all_fields(self, tmp_path):
        """XMP string contains kestrel NS, rating, label, species."""
        # Create a dummy image file (need to exist)
        (tmp_path / "IMG_001.CR3").touch()

        result = write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 4,
                'culled': 'accept',
                'culled_origin': 'manual',
                'species': 'aves,columbidae',
                'family': 'columbidae',
                'quality': 0.85
            }]
        )

        assert result['success'] == True
        assert result['written'] == 1

        # Read the XMP file and verify content
        xmp_path = tmp_path / "IMG_001.xmp"
        assert xmp_path.exists()
        content = xmp_path.read_text(encoding='utf-8')
        assert _KESTREL_NS in content
        assert 'xmp:Rating="4"' in content or '<xmp:Rating>4</xmp:Rating>' in content
        assert 'aves' in content
        assert 'columbidae' in content

    def test_xmp_label_green_on_manual_accept(self, tmp_path):
        """culled='accept', culled_origin='manual' → Green label."""
        (tmp_path / "IMG_001.CR3").touch()

        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 5,
                'culled': 'accept',
                'culled_origin': 'manual',
            }]
        )

        xmp_path = tmp_path / "IMG_001.xmp"
        content = xmp_path.read_text(encoding='utf-8')
        assert 'Green' in content

    def test_xmp_label_red_on_manual_reject(self, tmp_path):
        """culled='reject', culled_origin='manual' → Red label."""
        (tmp_path / "IMG_001.CR3").touch()

        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 1,
                'culled': 'reject',
                'culled_origin': 'manual',
            }]
        )

        xmp_path = tmp_path / "IMG_001.xmp"
        content = xmp_path.read_text(encoding='utf-8')
        assert 'Red' in content

    def test_no_label_for_auto_origin_without_flag(self, tmp_path):
        """culled_origin='auto' without use_auto_labels → no color label."""
        (tmp_path / "IMG_001.CR3").touch()

        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 3,
                'culled': 'reject',
                'culled_origin': 'auto',
            }],
            use_auto_labels=False
        )

        xmp_path = tmp_path / "IMG_001.xmp"
        content = xmp_path.read_text(encoding='utf-8')
        # The Label field should be empty or absent
        # Specifically check that neither Green nor Red appears as a label value
        assert 'xmp:Label="Red"' not in content
        assert 'xmp:Label="Green"' not in content

    def test_auto_labels_when_flag_enabled(self, tmp_path):
        """use_auto_labels=True applies labels even for auto-origin culls."""
        (tmp_path / "IMG_001.CR3").touch()

        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 3,
                'culled': 'reject',
                'culled_origin': 'auto',
            }],
            use_auto_labels=True
        )

        xmp_path = tmp_path / "IMG_001.xmp"
        content = xmp_path.read_text(encoding='utf-8')
        assert 'Red' in content

    def test_field_flags_can_disable_species(self, tmp_path):
        """fields={'species': False} → kestrel:Species not written."""
        (tmp_path / "IMG_001.CR3").touch()

        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 3,
                'culled': 'accept',
                'culled_origin': 'manual',
                'species': 'aves,columbidae',
                'family': 'columbidae',
                'quality': 0.5
            }],
            fields={'rating': True, 'label': True, 'species': False, 'family': True, 'quality': True}
        )

        xmp_path = tmp_path / "IMG_001.xmp"
        content = xmp_path.read_text(encoding='utf-8')
        # Species fields should NOT appear
        assert 'kestrel:Species' not in content


class TestExternalXMPConflict:
    """Tests for external XMP conflict handling."""

    def test_skip_external_xmp_by_default(self, tmp_path):
        """Existing XMP without kestrel NS → skipped by default."""
        # Create a fake non-kestrel XMP file
        img_path = tmp_path / "IMG_001.CR3"
        xmp_path = tmp_path / "IMG_001.xmp"
        img_path.touch()
        external_xmp = '''<?xml version="1.0"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
  <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/">
      <xmp:Rating>3</xmp:Rating>
    </rdf:Description>
  </rdf:RDF>
</x:xmpmeta>
'''
        xmp_path.write_text(external_xmp, encoding='utf-8')

        result = write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 5,
                'culled': 'accept',
                'culled_origin': 'manual',
            }],
            overwrite_external=False
        )

        # Should report a skipped conflict
        assert 'IMG_001.xmp' in result.get('skipped_conflicts', [])
        # Content should be unchanged
        content = xmp_path.read_text(encoding='utf-8')
        assert '<xmp:Rating>3</xmp:Rating>' in content

    def test_overwrite_external_xmp_when_flag_set(self, tmp_path):
        """overwrite_external=True → external XMP gets updated."""
        img_path = tmp_path / "IMG_001.CR3"
        xmp_path = tmp_path / "IMG_001.xmp"
        img_path.touch()
        xmp_path.write_text("<old>external content</old>", encoding='utf-8')

        result = write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 5,
                'culled': 'accept',
                'culled_origin': 'manual',
            }],
            overwrite_external=True
        )

        assert result['written'] == 1
        # Content should be updated with kestrel XMP
        content = xmp_path.read_text(encoding='utf-8')
        assert _KESTREL_NS in content

    def test_kestrel_xmp_always_overwritten(self, tmp_path):
        """Existing kestrel XMP → updated in place even without overwrite_external."""
        img_path = tmp_path / "IMG_001.CR3"
        img_path.touch()

        # Write initial XMP
        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 1,
                'culled': 'reject',
                'culled_origin': 'manual',
            }]
        )

        # Update with new rating - should not trigger conflict
        result = write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 5,
                'culled': 'accept',
                'culled_origin': 'manual',
            }],
            overwrite_external=False
        )

        assert result['written'] == 1
        assert len(result.get('skipped_conflicts', [])) == 0
        # Verify new rating is in file
        xmp_path = tmp_path / "IMG_001.xmp"
        content = xmp_path.read_text(encoding='utf-8')
        assert '5' in content
        # Old rating should not be present (well, the digit 5 is what we want)


class TestPathSafety:
    """Tests for path traversal protection in XMP writing."""

    def test_safe_sidecar_path_accepts_normal_filename(self, tmp_path):
        """Normal filename → accepted."""
        result = _safe_sidecar_path(str(tmp_path), "IMG_001.CR3")
        assert result is not None
        assert "IMG_001.CR3" in result

    def test_safe_sidecar_path_rejects_traversal(self, tmp_path):
        """Filename with ../ → rejected."""
        result = _safe_sidecar_path(str(tmp_path), "../IMG_001.CR3")
        assert result is None

    def test_safe_sidecar_path_rejects_absolute(self, tmp_path):
        """Absolute path as filename → rejected."""
        result = _safe_sidecar_path(str(tmp_path), "/etc/passwd")
        assert result is None

    def test_safe_sidecar_path_rejects_drive_letter(self, tmp_path):
        """Drive letter prefix → rejected."""
        result = _safe_sidecar_path(str(tmp_path), "C:evil.txt")
        assert result is None

    def test_safe_sidecar_path_rejects_null_byte(self, tmp_path):
        """NUL byte in filename → rejected."""
        result = _safe_sidecar_path(str(tmp_path), "img\x00.txt")
        assert result is None

    def test_safe_sidecar_path_rejects_dot(self, tmp_path):
        """Filename '.' or '..' → rejected."""
        assert _safe_sidecar_path(str(tmp_path), ".") is None
        assert _safe_sidecar_path(str(tmp_path), "..") is None

    def test_safe_sidecar_path_rejects_backslash(self, tmp_path):
        """Filename with backslash → rejected."""
        result = _safe_sidecar_path(str(tmp_path), "subdir\\file.txt")
        assert result is None


class TestXMPContent:
    """Tests for XMP content correctness."""

    def test_xmp_contains_kestrel_namespace(self, tmp_path):
        """Written XMP files always contain the Kestrel namespace URI."""
        (tmp_path / "IMG_001.CR3").touch()
        write_xmp_metadata(
            str(tmp_path),
            [{'filename': 'IMG_001.CR3', 'rating': 3, 'culled': 'accept', 'culled_origin': 'manual'}]
        )
        content = (tmp_path / "IMG_001.xmp").read_text(encoding='utf-8')
        assert _KESTREL_NS in content

    def test_xmp_special_chars_escaped(self, tmp_path):
        """XML special chars in species/family → escaped in output."""
        (tmp_path / "IMG_001.CR3").touch()
        write_xmp_metadata(
            str(tmp_path),
            [{
                'filename': 'IMG_001.CR3',
                'rating': 3,
                'culled': 'accept',
                'culled_origin': 'manual',
                'species': '<script>alert("xss")</script>',
            }]
        )
        content = (tmp_path / "IMG_001.xmp").read_text(encoding='utf-8')
        # The raw <script> tag should NOT appear unescaped
        assert '<script>' not in content
        # Should have escaped version
        assert '&lt;script&gt;' in content or '&lt;' in content

    def test_rating_clamped_to_valid_range(self, tmp_path):
        """Rating values outside 0-5 are clamped."""
        import re
        (tmp_path / "IMG_001.CR3").touch()
        (tmp_path / "IMG_002.CR3").touch()

        # Very high rating
        write_xmp_metadata(
            str(tmp_path),
            [{'filename': 'IMG_001.CR3', 'rating': 99, 'culled': 'accept', 'culled_origin': 'manual'}]
        )
        # Negative rating
        write_xmp_metadata(
            str(tmp_path),
            [{'filename': 'IMG_002.CR3', 'rating': -5, 'culled': 'accept', 'culled_origin': 'manual'}]
        )

        content1 = (tmp_path / "IMG_001.xmp").read_text(encoding='utf-8')
        content2 = (tmp_path / "IMG_002.xmp").read_text(encoding='utf-8')

        # Extract Rating value via regex (attribute or element form)
        rating1_match = re.search(r'xmp:Rating[=>]"?(\d+)', content1)
        rating2_match = re.search(r'xmp:Rating[=>]"?(\d+)', content2)
        assert rating1_match is not None
        assert rating2_match is not None

        # Rating should be clamped to [0, 5]
        assert int(rating1_match.group(1)) == 5  # clamped from 99
        assert int(rating2_match.group(1)) == 0  # clamped from -5


class TestFavoriteMapping:
    """A favorite is written as kestrel:Favorite + the Kestrel|Favorite keyword."""

    def _write(self, root, **entry):
        base = {'filename': 'IMG_001.CR3', 'rating': 3, 'culled': 'accept',
                'culled_origin': 'manual', 'species': 'Atlantic Puffin'}
        base.update(entry)
        fields = base.pop('fields', None)
        res = write_xmp_metadata(str(root), [base], fields=fields)
        assert res['success'] and res['written'] == 1, res
        return (root / 'IMG_001.xmp').read_text(encoding='utf-8')

    def test_favorite_adds_keyword_and_attribute(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path, favorite=True)
        assert '<rdf:li>Kestrel|Favorite</rdf:li>' in xmp
        assert 'kestrel:Favorite="True"' in xmp

    def test_unfavoriting_removes_keyword_on_next_write(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        self._write(tmp_path, favorite=True)
        xmp = self._write(tmp_path, favorite=False)
        assert 'Kestrel|Favorite' not in xmp
        assert 'kestrel:Favorite' not in xmp

    @pytest.mark.parametrize('value', ['1', '1.0', 'true', True])
    def test_csv_style_values_count_as_favorite(self, tmp_path, value):
        (tmp_path / 'IMG_001.CR3').touch()
        assert 'Kestrel|Favorite' in self._write(tmp_path, favorite=value)

    @pytest.mark.parametrize('value', ['', '0', '0.0', None, False])
    def test_non_favorites_get_no_keyword(self, tmp_path, value):
        (tmp_path / 'IMG_001.CR3').touch()
        assert 'Favorite' not in self._write(tmp_path, favorite=value)

    def test_stars_and_colour_label_are_unchanged_by_a_favorite(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        plain = self._write(tmp_path, favorite=False)
        fav = self._write(tmp_path, favorite=True)
        for xmp in (plain, fav):
            assert 'xmp:Rating="3"' in xmp
            assert 'xmp:Label="Green"' in xmp
            assert '<rdf:li>Kestrel|Rating|3 Star</rdf:li>' in xmp
        # The favorite adds exactly its two lines and nothing else moves.
        extra = [ln for ln in fav.splitlines() if ln not in plain.splitlines()]
        assert sorted(s.strip() for s in extra) == sorted([
            'kestrel:Favorite="True"', '<rdf:li>Kestrel|Favorite</rdf:li>'])

    def test_rejected_favorite_keeps_red_label(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path, favorite=True, culled='reject', rating=0)
        assert 'xmp:Label="Red"' in xmp
        assert 'Kestrel|Favorite' in xmp

    def test_field_toggle_off_writes_no_favorite(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path, favorite=True, fields={'favorite': False})
        assert 'Favorite' not in xmp
        assert 'xmp:Rating="3"' in xmp

    def test_favorite_alone_still_writes_a_keyword_bag(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        only = {'rating': False, 'label': False, 'species': False, 'family': False,
                'quality': False, 'favorite': True}
        xmp = self._write(tmp_path, favorite=True, fields=only)
        assert '<rdf:li>Kestrel|Favorite</rdf:li>' in xmp
        assert 'xmp:Rating' not in xmp and 'xmp:Label' not in xmp

    def test_best_adds_a_child_keyword_next_to_favorite(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path, favorite=True, best='1')
        assert '<rdf:li>Kestrel|Favorite</rdf:li>' in xmp
        assert '<rdf:li>Kestrel|Favorite|Best</rdf:li>' in xmp
        # Clearing Best on the next write drops only the child keyword.
        xmp = self._write(tmp_path, favorite=True, best='')
        assert '<rdf:li>Kestrel|Favorite</rdf:li>' in xmp
        assert 'Best' not in xmp

    def test_best_needs_a_favorite_and_the_favorite_field(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        assert 'Best' not in self._write(tmp_path, favorite=False, best=True)
        assert 'Favorite' not in self._write(tmp_path, favorite=True, best=True, fields={'favorite': False})

    def test_embed_cleanup_drops_favorite_and_best_keywords(self):
        xd = {}
        existing = {'Xmp.dc.subject': ['Kestrel|Favorite', 'Kestrel|Favorite|Best', 'Mine'],
                    'Xmp.lr.hierarchicalSubject': 'Kestrel|Favorite|Best'}
        _strip_favorite_keyword(existing, xd, 'Xmp.dc.subject')
        _strip_favorite_keyword(existing, xd, 'Xmp.lr.hierarchicalSubject')
        assert xd == {'Xmp.dc.subject': ['Mine'], 'Xmp.lr.hierarchicalSubject': None}

    def test_best_in_family_hierarchy(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        base = {'filename': 'IMG_001.CR3', 'rating': 3, 'culled': 'accept', 'culled_origin': 'manual',
                'species': 'Atlantic Puffin', 'family': 'Auks', 'favorite': True, 'best': True}
        res = write_xmp_metadata(str(tmp_path), [base], species_hierarchy='family')
        assert res['success'], res
        xmp = (tmp_path / 'IMG_001.xmp').read_text(encoding='utf-8')
        hier = xmp.split('<lr:hierarchicalSubject>', 1)[1].split('</lr:hierarchicalSubject>', 1)[0]
        assert '<rdf:li>Kestrel|Favorite|Best</rdf:li>' in hier


class TestSpeciesHierarchy:
    """Optional family-grouped species keywords in lr:hierarchicalSubject."""

    def _write(self, root, **kwargs):
        entry = {
            'filename': 'IMG_001.CR3',
            'rating': 4,
            'culled': 'accept',
            'culled_origin': 'manual',
            'species': 'Atlantic Puffin',
            'family': 'Alcidae',
            'quality': 0.85,
            'favorite': True,
        }
        entry.update(kwargs.pop('entry', {}))
        res = write_xmp_metadata(str(root), [entry], **kwargs)
        assert res['success'] and res['written'] == 1, res
        return (root / 'IMG_001.xmp').read_text(encoding='utf-8')

    def test_default_keeps_separate_branches_without_lr_hierarchy(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path)
        assert '<rdf:li>Kestrel|Species|Atlantic Puffin</rdf:li>' in xmp
        assert '<rdf:li>Kestrel|Family|Alcidae</rdf:li>' in xmp
        assert '<lr:hierarchicalSubject>' not in xmp

    def test_family_mode_with_default_top_level(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path, species_hierarchy='family')
        assert '<lr:hierarchicalSubject>' in xmp
        assert '<rdf:li>Birds|Alcidae|Atlantic Puffin</rdf:li>' in xmp
        assert '<rdf:li>Atlantic Puffin</rdf:li>' in xmp
        assert '<rdf:li>Alcidae</rdf:li>' in xmp
        assert 'Kestrel|Species|' not in xmp
        assert 'Kestrel|Family|' not in xmp
        # Rating and favorite stay available in both dc:subject and lr:hierarchicalSubject.
        assert xmp.count('<rdf:li>Kestrel|Rating|4 Star</rdf:li>') == 2
        assert xmp.count('<rdf:li>Kestrel|Favorite</rdf:li>') == 2

    def test_family_mode_with_custom_and_empty_top_level(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp_custom = self._write(
            tmp_path,
            species_hierarchy='family',
            species_top_level=' Animals | Birds ',
        )
        assert '<rdf:li>Animals|Birds|Alcidae|Atlantic Puffin</rdf:li>' in xmp_custom

        for blank in ('', '   ', '|||', None):
            xmp_none = self._write(
                tmp_path,
                species_hierarchy='family',
                species_top_level=blank,
            )
            assert '<rdf:li>Alcidae|Atlantic Puffin</rdf:li>' in xmp_none
            assert '<rdf:li>|Alcidae|Atlantic Puffin</rdf:li>' not in xmp_none

    def test_family_mode_missing_family_or_species_or_both(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        no_fam = self._write(
            tmp_path,
            entry={'family': ''},
            species_hierarchy='family',
            species_top_level='Birds',
        )
        assert '<rdf:li>Birds|Atlantic Puffin</rdf:li>' in no_fam

        no_sp = self._write(
            tmp_path,
            entry={'species': ''},
            species_hierarchy='family',
            species_top_level='Birds',
        )
        assert '<rdf:li>Birds|Alcidae</rdf:li>' in no_sp

        neither = self._write(
            tmp_path,
            entry={'species': '', 'family': '', 'favorite': False},
            fields={'rating': False, 'label': True, 'species': True, 'family': True, 'quality': False, 'favorite': False},
            species_hierarchy='family',
            species_top_level='Birds',
        )
        assert '<dc:subject>' not in neither
        assert '<lr:hierarchicalSubject>' not in neither

    def test_family_mode_escapes_xml_in_top_level_and_taxa(self, tmp_path):
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(
            tmp_path,
            entry={'species': 'A & B', 'family': '<Fam>'},
            species_hierarchy='family',
            species_top_level='Top & <Root>',
        )
        assert '&lt;Root&gt;' in xmp
        assert '&lt;Fam&gt;' in xmp
        assert 'A &amp; B' in xmp
        assert '<Fam>' not in xmp
        assert '<Root>' not in xmp

    def test_species_language_translates_keywords_only(self, tmp_path, monkeypatch):
        import metadata_writer
        monkeypatch.setattr(metadata_writer, 'load_names', lambda code: {'Atlantic Puffin': '北极海鹦'} if code == 'zh' else {})
        (tmp_path / 'IMG_001.CR3').touch()
        xmp = self._write(tmp_path, species_language='zh')
        assert '<rdf:li>Kestrel|Species|北极海鹦</rdf:li>' in xmp
        assert 'kestrel:Species="Atlantic Puffin"' in xmp
        assert '<rdf:li>Kestrel|Family|Alcidae</rdf:li>' in xmp
        grouped = self._write(tmp_path, species_language='zh', species_hierarchy='family')
        assert '<rdf:li>Birds|Alcidae|北极海鹦</rdf:li>' in grouped

    def test_species_language_falls_back_to_english(self, tmp_path, monkeypatch):
        import metadata_writer
        calls = []
        monkeypatch.setattr(metadata_writer, 'load_names', lambda code: calls.append(code) or {})
        (tmp_path / 'IMG_001.CR3').touch()
        assert '<rdf:li>Kestrel|Species|Atlantic Puffin</rdf:li>' in self._write(tmp_path, species_language='zh')
        assert '<rdf:li>Kestrel|Species|Atlantic Puffin</rdf:li>' in self._write(tmp_path, species_language='en')
        assert '<rdf:li>Kestrel|Species|Atlantic Puffin</rdf:li>' in self._write(tmp_path)
        assert calls == ['zh']


def test_xml_escape_strips_characters_xml_1_0_forbids(tmp_path):
    """XML 1.0 forbids most C0 controls, U+FFFE, U+FFFF and lone surrogates."""
    from metadata_writer import _xml_escape

    dirty = "Owl\x00\x08\x0b\x0c\x0e\x1f\ufffe\uffff\ud800 & <hawk>"
    assert _xml_escape(dirty) == "Owl &amp; &lt;hawk&gt;"
    # Tab, LF and CR are legal in XML 1.0 and must survive.
    assert _xml_escape("a\tb\nc\rd") == "a\tb\nc\rd"

    (tmp_path / "IMG_001.CR3").touch()
    result = write_xmp_metadata(
        str(tmp_path),
        [{
            "filename": "IMG_001.CR3",
            "rating": 3,
            "culled": "accept",
            "culled_origin": "manual",
            "species": dirty,
        }],
    )
    assert result["success"] is True
    content = (tmp_path / "IMG_001.xmp").read_text(encoding="utf-8")
    assert "\x00" not in content
    assert "\ufffe" not in content
    assert "\ud800" not in content
    assert "Owl &amp; &lt;hawk&gt;" in content


def test_embed_dict_uses_species_label_for_keywords_only():
    from metadata_writer import _build_embed_xmp_dict
    xd = _build_embed_xmp_dict(
        3, "", "accept", "a.jpg", "Atlantic Puffin", "Alcidae", 0.5, None,
        species_label="北极海鹦",
    )
    assert xd["Xmp.kestrel.Species"] == "Atlantic Puffin"
    assert "Kestrel|Species|北极海鹦" in xd["Xmp.dc.subject"]
