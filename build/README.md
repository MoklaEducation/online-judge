# Site image inputs

The source repo owns dependency declarations, generated locks and image inputs.
The build implementation is a Git-pinned shared Mise task from lab.

```sh
mise trust
mise run build
mise run build -- --update-locks
```

Normal builds produce the app, assets and event images through Dagger without
publishing, exporting archives or deploying. Lock refresh is explicit; review
`pylock.toml` and `package-lock.json` before merging. OS packages and parent
images are pinned separately. First-party Git dependencies use reviewed fork
commits; changing a library requires updating the consuming declaration/lock.

Initialize `resources/libs` at its recorded Gitlink before building. The site
does not follow its latest remote branch during an image build.

Phases 0-1 introduce only this build task. Trusted-main image publication and the
thin push path are Phase 2. No test task, registry publisher credential or
Kubernetes integration is added here; lab owns composition health, promotion
and deployment.

Keep this pilot branch unmerged until Phase 2 replaces the old source dispatch
and overlapping CI. Those existing workflows still expect lab's retained inputs;
they are not the new source-owned publication path.
