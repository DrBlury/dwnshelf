"""Fictional sources for the offline adapter fixtures."""

from dwnshelf.profiles import SourceProfile, SourceProfiles

SAMPLE_PROFILES = SourceProfiles(
    profile=SourceProfile(
        host="www.profiles.example",
        aliases=("profiles.example",),
        profile_paths=("studios", "publishers", "teams", "authors"),
    ),
    uploads=SourceProfile(host="www.uploads.example", aliases=("uploads.example",)),
    directory=SourceProfile(host="directory.example", aliases=("www.directory.example",)),
    gallery=SourceProfile(
        host="www.gallery.example", aliases=("gallery.example",), media_host="gallery.example"
    ),
    group=SourceProfile(
        host="groups.example", aliases=("www.groups.example",), media_host="media.example"
    ),
    subscriptions=SourceProfile(host="www.video.example", aliases=("video.example",)),
)
