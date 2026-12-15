# Sources and subscriptions

[Overview](../README.md) · [Server guide](./SETUP.md) · [Privacy](./PRIVACY.md)

You can build a library entirely from local files. For downloads, choose **Add source**, paste a full URL and decide whether to save new arrivals automatically. With automatic downloads off, open **New videos** to review them first. **Activity** shows discovery, refresh and download jobs.

## Import subscriptions

In **Settings**, open the subscription import, paste YAML and preview the result. Review the titles and URLs before queuing the import. The importer looks for links in nested mappings and lists, removes duplicates and ignores private or credentialed URLs. It does not execute templates.

```yaml
Studio North:
  channel_url: https://studio.example/creators/north
Field Journal:
  playlist_url: https://studio.example/playlist?list=sample-list
```

These are fictional links. Replace them with addresses you have permission to use. For a server-side file, mount only the folder containing your YAML and enter the container path under `/imports`. Full URLs work without an adapter profile.

## Configure an optional profile

The standard downloader probes ordinary links. The five additional parsers are off until you assign a host to each one you need. They handle specific page structures, so configuring a hostname alone cannot make an arbitrary site compatible.

1. Save a private `source-profiles.json` inside your data directory. With the default Compose paths, this is `./data/source-profiles.json`.
2. Keep the sections you use and replace the example hosts. Enter a DNS name without a path, scheme, port or credentials.
3. Set `DWNSHELF_SOURCE_PROFILES=/data/source-profiles.json` in `.env`. Recreate the service with `docker compose up -d --force-recreate`. A missing or invalid configured file stops startup.

```json
{
  "profile": {
    "host": "profiles.example",
    "profile_paths": ["studios"],
    "reserved_paths": ["about"]
  },
  "uploads": { "host": "uploads.example" },
  "directory": { "host": "directory.example", "creator_path": "authors" },
  "gallery": {
    "host": "gallery.example",
    "aliases": ["www.gallery.example"],
    "media_host": "files.example"
  },
  "group": { "host": "groups.example", "media_host": "assets.example" },
  "subscriptions": { "host": "studio.example" }
}
```

| Section | Page structure or behavior |
| --- | --- |
| `profile` | A creator page containing structured profile data and paginated JSON lists. `profile_paths` adds prefixes and `reserved_paths` excludes bare paths. |
| `uploads` | Paginated HTML lists under `/profile/{name}/uploaded-videos/` |
| `directory` | HTML creator pages under `/creators/{name}/` by default. Change the first segment with `creator_path`. |
| `gallery` | Album links under `/a/{id}` and search pages with a `q` query parameter |
| `group` | Group pages under `/groups/{name}/videos` with links to individual posts. May need a separate session. |
| `subscriptions` | Optional URL construction for bare `channel_id` and `playlist_id` values in YAML. Generates `/channel/{id}` and `/playlist?list={id}`. An ID-only entry from this host can use `/watch?v={id}`. |

Host matching for pages is exact, including aliases. A media host also permits its subdomains. Each page host can belong to one parser. Match the exact catalog identifier of an existing integration with the optional `extractor_key` field. Keep that key unique and stable across upgrades. Recheck saved sources after changing hosts. Direct media and referrer links are validated again when a job runs.

A profile only configures its parser. It does not limit the destinations of the general downloader. Set network policy separately on the host.

## Private sessions

If an authorized source needs a session, set `YTDL_SUB_COOKIE_PATH` to a private, readable Netscape-format cookie file on the host. Compose mounts it read-only. The worker stages a private runtime copy in the data directory. A dedicated group session can be placed at `/data/plugin-session-cookies.txt` or configured with `DWNSHELF_PLUGIN_COOKIE_FILE`. Restart the service after replacing a session.

Keep cookie files out of the repository, screenshots, logs and support reports. Use the smallest set of credentials needed for the source. Anyone admitted to this server can request work with its configured access.

To turn off the whole collection bundle, set `DWNSHELF_DISABLED_PLUGINS=extended-sources` and recreate the container. Disabling it leaves saved catalog rows in place. See the [plugin boundary](./ARCHITECTURE.md#plugin-boundary) for implementation details.
