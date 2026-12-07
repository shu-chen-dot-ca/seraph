# Live copy and updates

![Updating the live copy](updates.svg)

The live copy is the release that runs on the server, in `~/seraph` ([Setup](setup.md#server)). Your own computer runs your working code with `./run.sh`.

- **Every push is a release.** When a push to `main` passes CI, the [release job](../.github/workflows/ci.yml) tags the next patch (`v0.2.5`, then `v0.2.6`) with the built page attached. A newer push cancels the older one's run, so only the newest is released. When `main` has exactly the files of the last release (commits made over, the same files in the end), nothing is released.
- **The server installs it by itself.** It checks GitHub every 15 minutes, gets the release ready and starts it on a copy of your data on its own port first. A release that passes goes live; [`deploy/switch.sh`](../deploy/switch.sh) switches to it and takes it back if it stops answering or reports errors in its first 10 minutes. **Previous version** in Settings → About goes back by hand.
- **It starts with the server.** It runs as the user service `seraph`, which starts again if it crashes.
- **Backups.** Every switch copies your data to `~/seraph/backups`, keeping the last 10 copies.
- **Fix all** pushes its fixes to `main` like you do, so they become a release the same way. See [Development](development.md).
