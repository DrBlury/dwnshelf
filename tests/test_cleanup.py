from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dwnshelf import cleanup
from dwnshelf.config import Config
from dwnshelf.db import Database
from dwnshelf.main import create_app
from dwnshelf.service import DwnshelfService


def add_file(db: Database, path: Path, thumbnail: Path | None = None) -> int:
    path.write_bytes(b"movie")
    return db.upsert_video(
        extractor="local",
        media_id=path.name,
        title="Example",
        source_url=None,
        creator_id=db.upsert_creator(name="Local"),
        creator_name="Local",
        file_path=str(path),
        status="available",
        duration_seconds=42,
        thumbnail_path=str(thumbnail) if thumbnail else None,
    )[0]


async def delete(config: Config, db: Database, ids: list[int]) -> None:
    service = DwnshelfService(config, db)
    rows = db.available_videos_for_repair(ids)
    job = db.create_job("delete_videos")
    await service._delete_videos(
        job,
        {"video_ids": ids, "review_token": service.review_deletion_token(rows)},
    )


async def test_only_exact_exclusive_sidecars_are_deleted(
    config: Config,
    database: Database,
) -> None:
    root = config.library_dir
    keep = [
        "Film.notes.txt",
        "Film.private.docx",
        "Film.cut.info.json",
        "Film.en.vtt",
        "Film.cut.srt",
        "Film.en.mp4",
        "Film.cut.jpg",
        "Film.cut.mkv",
        "Film.notes.mp3",
        "Film.preview.png",
        "Other.jpg",
        "cover.jpg",
    ]
    remove = ["Film.srt", "Film.pt-BR.forced.vtt", "Film.description", "Film-thumb.jpg"]
    for name in keep + remove:
        (root / name).write_bytes(b"data")
    (root / "Film.jpg").symlink_to(root / "Other.jpg")
    video_id = add_file(database, root / "Film.mp4", root / "Other.jpg")
    await delete(config, database, [video_id])
    assert not (root / "Film.mp4").exists()
    assert all(not (root / name).exists() for name in remove)
    assert all((root / name).read_bytes() == b"data" for name in keep)
    assert (root / "Film.jpg").is_symlink()


@pytest.mark.parametrize("both", [False, True])
async def test_shared_metadata_stays_out_of_the_frozen_batch(
    config: Config,
    database: Database,
    both: bool,
) -> None:
    root = config.library_dir
    shared = [root / name for name in ("Show.info.json", "Show.en.vtt", "Show.jpg")]
    for path in shared:
        path.write_bytes(b"shared")
    ids = [
        add_file(database, root / f"Show.{suffix}", shared[-1])
        for suffix in ("mp4", "webm")
    ]
    await delete(config, database, ids if both else ids[:1])
    assert not (root / "Show.mp4").exists()
    assert (root / "Show.webm").exists() is not both
    assert all(path.read_bytes() == b"shared" for path in shared)


async def test_replacement_during_copy_shutdown_is_left_alone(
    config: Config,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = config.library_dir / "Film.mp4"
    video_id = add_file(database, source)
    service = DwnshelfService(config, database)
    token = service.review_deletion_token(
        database.available_videos_for_repair([video_id])
    )

    async def substitute(_):
        source.write_bytes(b"another file")

    monkeypatch.setattr(service.copies, "stop", substitute)
    with pytest.raises(ValueError, match="changed during deletion"):
        await service._delete_videos(
            "unused",
            {"video_ids": [video_id], "review_token": token},
        )
    assert source.read_bytes() == b"another file"
    assert database.get_video(video_id)["status"] == "available"


def test_preview_is_private_and_rejects_changes_before_queueing(
    config: Config,
    database: Database,
) -> None:
    root = config.library_dir
    video_id = add_file(database, root / "private-name.mp4")
    subtitle = root / "private-name.srt"
    subtitle.write_bytes(b"captions")
    body = {"video_ids": [video_id, video_id]}
    with TestClient(create_app(config)) as client:
        response = client.post("/api/videos/delete-preview", json=body)
        assert response.status_code == 200 and "private-name" not in response.text
        assert str(root) not in response.text
        preview = response.json()
        assert preview["sidecars"] == 1
        assert preview["missing"] == 0
        assert preview["total_bytes"] == 13
        assert len(preview["items"]) == 1
        assert preview["items"][0]["media_format"] == "mp4"
        subtitle.write_bytes(b"replacement")
        stale = {**body, "review_token": preview["review_token"]}
        assert client.post("/api/videos/bulk-delete", json=stale).status_code == 409
        assert database.list_jobs() == []
        renewed = client.post("/api/videos/delete-preview", json=body).json()
        assert renewed["review_token"] != preview["review_token"]
        accepted = client.post(
            "/api/videos/bulk-delete",
            json={**body, "review_token": renewed["review_token"]},
        )
        assert accepted.status_code == 202
        [job] = database.list_jobs()
        assert job["id"] == accepted.json()["job_id"]
        assert renewed["review_token"] in job["payload_json"]


def test_replaced_link_and_unreviewed_target_are_never_removed(
    config: Config,
    database: Database,
) -> None:
    path = config.library_dir / "first.mp4"
    video_id = add_file(database, path)
    rows = database.available_videos_for_repair([video_id])
    frozen = cleanup.snapshot(rows, config.library_dir, strict=True)
    other = config.library_dir / "second.mp4"
    path.rename(other)
    path.symlink_to(other)
    with pytest.raises(ValueError, match="regular"):
        cleanup.remove_reviewed(frozen[0]["_review_files"])
    with TestClient(create_app(config)) as client:
        data = {"video_ids": [video_id]}
        assert client.post("/api/videos/delete-preview", json=data).status_code == 409
        assert client.delete(f"/api/videos/{video_id}").status_code == 409
    assert path.is_symlink() and other.read_bytes() == b"movie"
