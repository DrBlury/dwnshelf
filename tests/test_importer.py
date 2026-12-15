from __future__ import annotations

import pytest

from dwnshelf.importer import parse_ytdl_sub_yaml, read_import_file


def test_imports_nested_ytdl_sub_sources_and_deduplicates() -> None:
    candidates = parse_ytdl_sub_yaml(
        """
__preset__:
  overrides:
    output_options: test
Alice:
  preset: video
  provider:
    channel_url: https://www.video.example/@alice
Favorites:
  provider:
    playlist_url: https://www.video.example/playlist?list=PL1234567890
Again:
  url: https://www.video.example/@alice
Single:
  video_url: https://short.example/abc12345678
"""
    )
    assert [item.name for item in candidates] == ["Alice", "Favorites", "Single"]
    assert [item.kind for item in candidates] == ["channel", "playlist", "video"]


def test_import_rejects_invalid_yaml() -> None:
    with pytest.raises(ValueError, match="Invalid YAML"):
        parse_ytdl_sub_yaml("invalid: [")


def test_import_rejects_recursive_aliases_and_excessive_nesting() -> None:
    with pytest.raises(ValueError, match="Recursive YAML aliases"):
        parse_ytdl_sub_yaml("loop: &loop [*loop]")

    nested = "value: https://example.com/channel"
    for _ in range(102):
        nested = f"level:\n{nested.replace(chr(10), chr(10) + '  ')}"
    with pytest.raises(ValueError, match="nesting is too deep"):
        parse_ytdl_sub_yaml(nested)


def test_import_ignores_private_and_credentialed_urls() -> None:
    candidates = parse_ytdl_sub_yaml(
        """
private: http://127.0.0.1/admin
credentials: https://user:secret@example.com/private
public: https://example.com/channel/public
"""
    )
    assert [candidate.url for candidate in candidates] == [
        "https://example.com/channel/public"
    ]


def test_direct_subscription_mapping_uses_the_entry_name() -> None:
    candidates = parse_ytdl_sub_yaml(
        """
Preset:
  Group:
    actual_creator: https://example.com/profile/actual_creator/videos
"""
    )
    assert candidates[0].name == "actual_creator"
    assert candidates[0].kind == "channel"


def test_parser_limits_deep_yaml_before_python_recursion() -> None:
    with pytest.raises(ValueError, match="nesting is too deep"):
        parse_ytdl_sub_yaml("[" * 600 + "null" + "]" * 600)


def test_parser_bounds_merge_alias_expansion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dwnshelf.importer.MAX_IMPORT_NODES", 1_000)
    definitions = ["a0: &a0 {value: https://example.com/video}"]
    for index in range(1, 20):
        definitions.append(f"a{index}: &a{index} {{<<: [*a{index - 1}, *a{index - 1}]}}")
    with pytest.raises(ValueError, match="too many nodes"):
        parse_ytdl_sub_yaml("\n".join(definitions))


def test_parser_supports_bounded_merge_aliases() -> None:
    candidates = parse_ytdl_sub_yaml(
        "defaults: &defaults {channel_url: https://example.com/channel}\n"
        "Creator: {<<: *defaults, video_url: https://example.com/video}\n"
    )
    assert [item.url for item in candidates] == [
        "https://example.com/channel", "https://example.com/video"
    ]


def test_import_file_requires_utf8_and_a_confined_path(tmp_path) -> None:
    root = tmp_path / "imports"
    root.mkdir()
    external = tmp_path / "external.yml"
    external.write_text("url: https://example.com/video", encoding="utf-8")
    linked = root / "linked.yml"
    linked.symlink_to(external)
    with pytest.raises(ValueError, match="outside"):
        read_import_file(str(linked), root)
    invalid = root / "invalid.yml"
    invalid.write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError, match="UTF-8"):
        read_import_file(str(invalid), root)


def test_import_file_read_is_bounded(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dwnshelf.importer.MAX_IMPORT_BYTES", 16)
    source = tmp_path / "large.yml"
    source.write_bytes(b"x" * 17)
    with pytest.raises(ValueError, match="5 MB"):
        read_import_file(str(source), tmp_path)
