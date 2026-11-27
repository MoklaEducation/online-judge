# Site image inputs

The source repo owns dependency declarations, generated locks and image inputs.
The build implementation is a Git-pinned shared Mise task from lab.

```sh
mise trust
mise run build
mise run build -- --update-locks
mise run push  # trusted main Actions only; local/PR publication is refused
```

Normal builds produce the app, assets and event images through Dagger without
publishing, exporting archives or deploying. Lock refresh is explicit; review
`pylock.toml` and `package-lock.json` before merging. OS packages and parent
images are pinned separately. First-party Git dependencies use reviewed fork
commits; changing a library requires updating the consuming declaration/lock.
Runtime adapters, including Redis/Celery and the WebSocket client, are declared
here rather than inherited from a retained platform dependency bundle.

Initialize `resources/libs` at its recorded Gitlink before building. The site
does not follow its latest remote branch during an image build.

The single image workflow builds exact same-repository PR merge previews without
publisher credentials. Main pushes publish app/assets/event as one release group,
using immutable full-commit tags and source/toolkit/parent labels. Failed or
partial releases are not consumable; retries reuse matching ready images or
refuse mismatches. No image archives, test gate, lab callback or deployment
trigger is added.

The push task delegates to the same shared build task. There is one toolkit pin,
no source Go module and no separate bootstrap implementation. Operators use the
existing SSH task URL; CI rewrites its Git transport to authenticated HTTPS
using a source-only reader and system Git (Mise's embedded Git backends do not
honor the HTTP authentication headers). Dependency authentication is configured
after checkout removes its own credentials, avoiding duplicate headers.
Lab owns the narrow credential declarations, basic
composition health, manual pull collection and deployment through Flux.
