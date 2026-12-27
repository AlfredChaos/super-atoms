from __future__ import annotations

import hashlib
import os

import pytest

from t0_05.assets import ALLOWED_MIMES, AssetStoreError, LocalDirAssetStore

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
GIF = b"GIF89a" + b"\x00" * 16
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 16
SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
HTML = b"<!doctype html><html><body><script>alert(1)</script></body></html>"


@pytest.fixture
def store(tmp_path):
    return LocalDirAssetStore(tmp_path / "data")


def test_put_get_exists_delete_contract(store, tmp_path):
    record = store.put("proj_a", "as_1", "photo.png", PNG, "image/png")
    assert record.project_id == "proj_a"
    assert record.asset_id == "as_1"
    assert record.filename == "photo.png"
    assert record.storage_key == "assets/proj_a/as_1/photo.png"
    assert record.mime == "image/png"
    assert record.bytes == len(PNG)
    assert record.sha256 == hashlib.sha256(PNG).hexdigest()

    on_disk = tmp_path / "data" / "assets" / "proj_a" / "as_1" / "photo.png"
    assert on_disk.is_file()
    assert on_disk.read_bytes() == PNG
    assert on_disk.stat().st_mode & 0o777 == 0o600

    assert store.exists("proj_a", "as_1", "photo.png") is True
    assert store.get("proj_a", "as_1", "photo.png") == PNG
    assert store.storage_key("proj_a", "as_1", "photo.png") == "assets/proj_a/as_1/photo.png"

    # No temp upload files left behind.
    assert [p.name for p in on_disk.parent.iterdir()] == ["photo.png"]

    assert store.delete("proj_a", "as_1", "photo.png") is True
    assert store.exists("proj_a", "as_1", "photo.png") is False
    assert store.delete("proj_a", "as_1", "photo.png") is False
    with pytest.raises(AssetStoreError) as exc_info:
        store.get("proj_a", "as_1", "photo.png")
    assert exc_info.value.code == "not_found"


def test_project_prefix_isolation(store, tmp_path):
    store.put("proj_a", "as_1", "photo.png", PNG, "image/png")

    assert store.exists("proj_b", "as_1", "photo.png") is False
    with pytest.raises(AssetStoreError) as exc_info:
        store.get("proj_b", "as_1", "photo.png")
    assert exc_info.value.code == "not_found"
    assert store.delete("proj_b", "as_1", "photo.png") is False

    store.put("proj_b", "as_1", "photo.png", JPEG, "image/jpeg")
    assert store.get("proj_a", "as_1", "photo.png") == PNG
    assert store.get("proj_b", "as_1", "photo.png") == JPEG
    assert (tmp_path / "data" / "assets" / "proj_a" / "as_1" / "photo.png").is_file()
    assert (tmp_path / "data" / "assets" / "proj_b" / "as_1" / "photo.png").is_file()


@pytest.mark.parametrize(
    "field,value",
    [
        ("project_id", "../proj"),
        ("project_id", ".."),
        ("project_id", "."),
        ("project_id", "a/b"),
        ("project_id", "a\\b"),
        ("project_id", ".hidden"),
        ("project_id", "proj%2e%2e"),
        ("project_id", ""),
        ("asset_id", ".."),
        ("asset_id", "../as"),
        ("asset_id", "as/1"),
        ("asset_id", "as\\1"),
        ("asset_id", ".as"),
        ("asset_id", "as%2f1"),
        ("filename", "../escape.png"),
        ("filename", "../../escape.png"),
        ("filename", "a/../../escape.png"),
        ("filename", "/etc/passwd"),
        ("filename", "..\\escape.png"),
        ("filename", "sub/file.png"),
        ("filename", ".."),
        ("filename", "."),
        ("filename", ".hidden.png"),
        ("filename", "bad\x00.png"),
        ("filename", "a%2e%2e%2fescape.png"),
        ("filename", "a%2f..%2fescape.png"),
        ("filename", ""),
        ("filename", "bad\nname.png"),
    ],
)
def test_path_traversal_rejected(store, tmp_path, field, value):
    project, asset, filename = "proj_a", "as_1", "photo.png"
    if field == "project_id":
        project = value
    elif field == "asset_id":
        asset = value
    else:
        filename = value

    with pytest.raises(AssetStoreError) as exc_info:
        store.put(project, asset, filename, PNG, "image/png")
    assert exc_info.value.code == "invalid_path"

    for operation in (store.exists, store.get, store.delete):
        with pytest.raises(AssetStoreError) as exc_info:
            operation(project, asset, filename)
        assert exc_info.value.code == "invalid_path"

    # Nothing escaped the assets root.
    assert not (tmp_path / "escape.png").exists()
    assert not (tmp_path / "data" / "escape.png").exists()
    assert not (tmp_path / "data" / "assets" / "escape.png").exists()


def test_symlink_escape_rejected(store, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    assets_root = tmp_path / "data" / "assets"

    # Symlinked project directory pointing outside the assets root.
    (assets_root / "proj_link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(AssetStoreError) as exc_info:
        store.put("proj_link", "as_1", "photo.png", PNG, "image/png")
    assert exc_info.value.code == "invalid_path"
    assert not (outside / "as_1" / "photo.png").exists()

    # Symlinked asset directory inside an otherwise valid project pointing outside.
    project_dir = assets_root / "proj_a"
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "as_link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(AssetStoreError) as exc_info:
        store.put("proj_a", "as_link", "photo.png", PNG, "image/png")
    assert exc_info.value.code == "invalid_path"
    assert not (outside / "photo.png").exists()

    # Symlinked filename pointing outside the project prefix.
    other = tmp_path / "other.txt"
    other.write_text("outside")
    project_dir.joinpath("as_1").mkdir(parents=True, exist_ok=True)
    (project_dir / "as_1" / "link.png").symlink_to(other)
    with pytest.raises(AssetStoreError) as exc_info:
        store.get("proj_a", "as_1", "link.png")
    assert exc_info.value.code == "invalid_path"


@pytest.mark.parametrize(
    "mime",
    [
        "image/svg+xml",
        "text/html",
        "application/xhtml+xml",
        "application/javascript",
        "text/javascript",
        "application/x-sh",
        "text/x-python",
        "application/x-httpd-php",
        "application/octet-stream",
        "application/pdf",
        "text/csv",
        "",
    ],
)
def test_mime_whitelist_rejects(store, mime):
    with pytest.raises(AssetStoreError) as exc_info:
        store.put("proj_a", "as_1", "file.bin", b"plain bytes", mime)
    assert exc_info.value.code == "unsupported_media_type"
    assert store.exists("proj_a", "as_1", "file.bin") is False


@pytest.mark.parametrize(
    "filename,mime,data",
    [
        ("photo.png", "image/png", PNG),
        ("photo.jpg", "image/jpeg", JPEG),
        ("photo.gif", "image/gif", GIF),
        ("photo.webp", "image/webp", WEBP),
        ("clip.mp4", "video/mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 16),
        ("clip.webm", "video/webm", b"\x1a\x45\xdf\xa3" + b"\x00" * 16),
        ("song.mp3", "audio/mpeg", b"ID3" + b"\x00" * 16),
        ("song.wav", "audio/wav", b"RIFF" + b"\x00\x00\x00\x00" + b"WAVE" + b"\x00" * 8),
        ("notes.txt", "text/plain", b"hello world\n"),
        ("notes.md", "text/markdown", b"# Heading\n\nBody\n"),
    ],
)
def test_mime_whitelist_accepts(store, filename, mime, data):
    record = store.put("proj_a", "as_1", filename, data, mime)
    assert record.mime == mime
    assert store.get("proj_a", "as_1", filename) == data


def test_allowed_mimes_constant_matches_whitelist():
    assert {"image/png", "image/jpeg", "image/webp", "image/gif"} <= ALLOWED_MIMES
    assert {"video/mp4", "video/webm", "audio/mpeg", "audio/wav"} <= ALLOWED_MIMES
    assert {"text/plain", "text/markdown"} <= ALLOWED_MIMES
    for blocked in (
        "image/svg+xml",
        "text/html",
        "application/javascript",
        "text/javascript",
        "application/x-sh",
    ):
        assert blocked not in ALLOWED_MIMES


@pytest.mark.parametrize(
    "filename,mime,data",
    [
        ("fake.png", "image/png", SVG),
        ("fake2.png", "image/png", HTML),
        ("evil.txt", "text/plain", HTML),
        ("evil.md", "text/markdown", b"# title\n<script>alert(1)</script>"),
        ("evil.md", "text/markdown", b"<svg onload=alert(1)>"),
        ("not_really.png", "image/png", b"plain text pretending to be png"),
        ("wrong.jpg", "image/jpeg", PNG),
        ("wrong.gif", "image/gif", b"not a gif"),
        ("wrong.webp", "image/webp", PNG),
        ("bad_utf8.txt", "text/plain", b"\xff\xfe\x00\x01"),
    ],
)
def test_content_sniffing_rejects_disguised_svg_html_script(store, filename, mime, data):
    with pytest.raises(AssetStoreError) as exc_info:
        store.put("proj_a", "as_1", filename, data, mime)
    assert exc_info.value.code == "unsupported_media_type"
    assert store.exists("proj_a", "as_1", filename) is False


def test_size_limit_rejects(tmp_path):
    store = LocalDirAssetStore(tmp_path / "data", max_bytes=16)
    with pytest.raises(AssetStoreError) as exc_info:
        store.put("proj_a", "as_1", "photo.png", PNG, "image/png")
    assert exc_info.value.code == "file_too_large"
    assert exc_info.value.details["bytes"] == len(PNG)
    assert exc_info.value.details["max_bytes"] == 16
    assert store.exists("proj_a", "as_1", "photo.png") is False


def test_validate_mime_false_still_enforces_path_safety(tmp_path):
    store = LocalDirAssetStore(tmp_path / "data")
    with pytest.raises(AssetStoreError) as exc_info:
        store.put("proj_a", "../escape", "x.bin", b"data", "application/octet-stream", validate_mime=False)
    assert exc_info.value.code == "invalid_path"
    assert not (tmp_path / "escape").exists()


def test_failed_write_leaves_no_partial_file(store, tmp_path):
    with pytest.raises(AssetStoreError):
        store.put("proj_a", "as_1", "evil.svg", HTML, "image/svg+xml")
    asset_dir = tmp_path / "data" / "assets" / "proj_a" / "as_1"
    assert not asset_dir.exists()

    store.put("proj_a", "as_1", "photo.png", PNG, "image/png")
    assert os.listdir(asset_dir) == ["photo.png"]
