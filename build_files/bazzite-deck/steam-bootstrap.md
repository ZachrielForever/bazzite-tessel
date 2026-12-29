# Steam bootstrap

Deck images ship `/usr/share/gamescope-session-plus/bootstrap_steam.tar.zst`, a
ready-to-run Steam client that is unpacked into `~/.local/share/Steam` when
Steam starts. It is used by gamescope-session-plus in Game Mode and by
`bazzite-steam` in Desktop Mode.

## Immutable input

The image build does **not** download Valve's current manifest and does not use
an unverified prebuilt archive. It builds the archive from this tracked file:

`steam_bootstrap/steam_client_steamdeck_stable_steamrt64.manifest`

`build_files/download-pins.json` records the manifest's SHA-256, currently
`d77f1c931958a16136a0a2c91eb54db0de8249584df0de911e6152681a432092`.
The build verifies that digest before running `build_files/tools/steam-bootstrap`.
The tool then downloads only the package names in that manifest, restricts
curl to HTTPS, and requires every package's recorded size and SHA-256 to match.
`build_files/tools/steam_bootstrap.py` parses package blocks structurally,
including reordered/extra fields and the manifest's signature blocks, and
rejects incomplete or duplicate packages. ZIP members must be normalized
relative paths. Special files, traversal, escaping link targets, reserved
metadata-link replacement, and symlink pivots are rejected. Every target is
also resolved through the complete symlink graph, with cycles, regular-file
traversal, root collapse, and escapes rejected. Symlinks are created only
after regular-file extraction and only when no member is below the link.

There is no `steam_bootstrap.yml` producer workflow and no Actions artifact to
download. This file and the pin JSON are the complete producer input.

## Updating deliberately

Updating the Steam client requires a reviewed source change:

1. Download a candidate manifest into a scratch directory, not directly over
   the tracked file.
2. Inspect its client version, package names, sizes, and SHA-256 entries.
3. Replace the tracked manifest and update `steam-bootstrap-manifest.sha256`
   in `build_files/download-pins.json` in the same review.
4. Build a Mesa image and perform the offline boot test below. Do not update
   only the manifest or only its recorded digest.

To build an archive manually from the reviewed input:

```sh
expected=$(jq -er '.["steam-bootstrap-manifest"].sha256' build_files/download-pins.json)
actual=$(sha256sum steam_bootstrap/steam_client_steamdeck_stable_steamrt64.manifest | cut -d' ' -f1)
[[ "$actual" == "$expected" ]]
./build_files/tools/steam-bootstrap \
  steam_bootstrap/steam_client_steamdeck_stable_steamrt64.manifest \
  /tmp/bootstrap_steam.tar.zst
```

The archive is intended to be reproducible for the same manifest, tool, and
compressor. A client update changes the bootstrap layer, which is approximately
600 MB.

## Offline verification

Boot a disposable Mesa VM without network access. Steam should reach the login
screen, and `~/.local/share/Steam/logs/bootstrap_log.txt` should end with
`Verification complete` and contain no `Downloading manifest` line.

If a new bootstrap fails offline, compare it with a real installation running
the same client version. The `version` in `package/*.manifest` must match:

```sh
tar -xf /usr/share/gamescope-session-plus/bootstrap_steam.tar.zst \
  -O Steam/package/steam_client_steamrt64.installed | sort > /tmp/bootstrap.installed
sort ~/.local/share/Steam/package/steam_client_steamrt64.installed > /tmp/real.installed
diff -u /tmp/real.installed /tmp/bootstrap.installed
```

Only the `SHA1=` line should differ because the two files can list entries in a
different order. Record the manifest digest, image digest, VM configuration,
and complete log when reporting a failure.
