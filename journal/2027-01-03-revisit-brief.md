# Revisit brief, 2027-01-03

A one-shot scheduled task (`kk-address-layerist-revisit`) opens a session on this
brief. The build-speed work of 2026-12-02 (journal/2026-12-02-build-speed.md) changed
address-layerist, layer-kit and 13 sibling layer repos. Check that it held up for a
month, then report. Do not publish, force-push gh-pages, or edit scheduled tasks.

## Check

1. Every layer's scheduled task since 2026-12-02: last result 0, and its
   `logs/scheduler.log` shows "Exploding mbtiles" plus "Published to the gh-pages
   branch" with no traceback. Tasks: `Get-ScheduledTask -TaskName 'kk-*'`.
2. The first live toronto-streets run (kk-TorontoStreetsLayer, 2027-01-01 09:00).
   This is the largest vector change (~186k tiles) and the last one not yet seen
   live. Note its vector-step time against ~25 min before / 49 s in testing.
3. Address layers: raster z17-z19 rendered on many workers, total build minutes.
   Look for a build that hung (no end line, or ended by the 2 h task limit): that
   is the killed-worker case parked in TODO.md.
4. toronto-waterways-layer has no scheduled task; say whether it has run at all.
5. WSL `/tmp` holds no leftover `layerkit-*` or `addresslayerist-*` stage dirs.

## Push

On 2026-12-03 only these were pushed (live runs had proven them):
address-layerist, layer-kit, toronto-poster-columns-layer, guelph-buildings-layer.

Still local, one commit each on main (toronto-waterways has three): guelph-bike,
guelph-bus-stops, guelph-gardens, guelph-hydrants, guelph-parks, guelph-sidewalks,
guelph-trees, guelph-water, toronto-parks, toronto-streets, toronto-waterways.
Check `git rev-list --count @{u}..HEAD` in each first; some may already be pushed.
For each whose live runs passed in step 1, ask the owner once, as a list, to push them.

## Then

Update TODO.md "Build speed, parked", write findings to a journal entry, delete
the one-shot task only if the owner agrees, and declare the session state.
