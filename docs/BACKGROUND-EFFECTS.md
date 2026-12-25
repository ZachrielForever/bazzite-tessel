# Interim downstream background-effect fixes

This branch carries reviewed Tessel fixes while their upstream PRs are pending. It is an interim downstream source patch set, not a fork of the Tessel source tree and not an image publication.

## Scope of commit 1: shared core and shell

Upstream provenance:

- PR: <https://github.com/GloriousEggroll/tessel-desktop/pull/120>
- Production commit: `622cf6c6072ea8d40d699ffe7a78227e193477df`
- Shell regression commit: `ac3af0beff9bfccf9950ce265342a4c6fa519c1b`
- PR head with desktop context-menu regression coverage: `ad4980eb1ca8c467e4dde437aeb407fb34061d56`
- Complete reviewed PR diff SHA256: `a88be63f57dbbfcfb54c523e41adb1482a1b66364bc97174e741258a769ea9be`

The downstream build applies these patches to the exact `tessel-shell` source pin `ff8461d3465668b45a608650307620874cb03728`:

1. `core-graphics-override.patch`
   - SHA256 `c206003b30b20ef8504c788783c3ce6cc589c53ae44e85ca985d54326354f8c2`
   - Changes `crates/core/src/lib.rs` and adds `crates/core/src/startup.rs`.
2. `shell-background-effect-startup.patch`
   - SHA256 `8723e4a2964834cd4fdf0561f6f843b85e8e5bf7c54c3eaedb2c0825f92a6e0a`
   - Changes `components/shell/src/app.rs`, `components/shell/tests/run_headless_switcher.sh`, and `components/shell/tests/switcher_ui.rs`.

The optional upstream `crates/README.md` hunks are not applied to the older source pin. No production or test code is omitted. The complete upstream diff hashes above retain provenance for those documentation changes.

The dock fix is intentionally not part of commit 1. It depends on the shared core patch and is split into the following commit.

## Scope of commit 2: dock

Upstream provenance:

- Local source commit: `003df99277a5a911a00096d9ef81c85c37d73563` (`Fix dock GTK background-effect ownership`)
- Complete reviewed diff SHA256: `50d32fec34eb98c2c61627ab5b1a9ab656a4fafffee955a43da18660c3ae816f`
- The commit remains local to the upstream source worktree; the downstream tests do not resolve or require that object.

The downstream build applies the shared `core-graphics-override.patch` and then `dock-background-effect-startup.patch` to the exact `tessel-dock` source pin `972d61e327d5835ec568eb7b93fb1836a1c5cea1`.

`dock-background-effect-startup.patch` has SHA256 `ec14425e974f772fe95de5bd0f4b874d04ec0848c465f643d855509d98255f81` and changes `components/dock/src/app.rs` plus `components/dock/tests/e_headless.rs`. Together with the two core files, `validated-dock.sha256` pins four post-patch identities. The optional upstream README hunk is omitted for the same older-pin context reason as in commit 1; no production or test code is omitted.

## Spec and source revisions are different

The RPM specs come from `TESSEL_REF` (normally `main`), while each spec downloads an older exact per-component source archive. The patch helper reads the spec from `TESSEL_REF`, verifies its expected component pin, and the RPM then applies the patches to that pinned source archive.

This distinction is covered by the source-export tests; exporting a component pin and expecting its embedded spec to have the same pin is not a valid model of the build.

## Fail-closed build behavior

`scripts/patches/background-effects/` contains only build inputs and their `SHA256SUMS` manifest. The helper and `components.json` are manifest-covered alongside the patches and expected post-patch identity files.

Before compilation, the build must satisfy all of these checks:

- The patch directory and complete manifest verify successfully.
- The component spec has the exact expected source commit.
- Every configured patch applies in order with RPM's `-p1` handling.
- Every changed production/test file matches the component's `validated-shell.sha256` or `validated-dock.sha256` at the start of `%build`.
- The spec receives the downstream `.bazzite1` release suffix.
- Every `components.json` entry is processed by the build loop and produces an RPM whose release has the configured suffix; a missing component or suffix fails the post-build check.

Any missing file, changed pin, patch-context mismatch, stale manifest, component omission, or identity mismatch stops the build. Unlike the conditional libinput compatibility patch, these fixes never fall back to an unpatched build.

No `Cargo.lock` or `Cargo.toml` changes are included, so the existing vendor locks remain unchanged. Other component specs and the default `TESSEL_REF=main` are not changed.

## CI and RPM reuse

The shared workflow (`build-shared-rpms.yml`) verifies the manifest, installs
GNU patch, clones upstream Tessel, and runs the complete source-export suite
with `TESSEL_SPEC_REF` matching the pinned `TESSEL_REF` before any build. It
mounts `scripts/patches/` read-only at `/build-patches` in the disposable
Fedora builder and builds the RPM artifact **once per manual dispatch** with
the selected variant overlay (`variant` input: `amd`/`nvidia-open`); variant
workflows (`build-amd.yml`, `build-nvidia-open.yml`) consume that artifact via
a required `rpm_run_id` input and verify its provenance (same repo, same
commit, shared workflow path, successful dispatch) and content (strict
checksums, commit pin, patch inputs/components and builder blobs identical to
the current reviewed files). Pull requests run verification only — no builds,
no publish.

In the pre-matrix flow, RPM reuse required the previous builder-script blob
and patch manifest blob to match; a patch-only, helper, configuration, or
validated-identity change therefore forced a fresh compile. The variant-matrix
flow keeps the same fail-closed property structurally: the artifact must match
the current commit's reviewed inputs byte-for-byte, so any input change
invalidates older artifacts. The build records `patch-inputs.sha256`,
`patch-components.json`, and `builder-blobs.txt` with its logs.

Reuse proves identical reviewed scripts and patch inputs, not bit-for-bit
reproducibility across the mutable Fedora image tag and live package
repositories. Release validation therefore still requires a fresh build.

All three workflows have `pull_request` triggers scoped to their own paths
(verification only). Merging to `main` does not publish: publication is a
separate manual-dispatch decision gated on the variant's open gates (see
[VARIANTS.md](VARIANTS.md)).

## Validation

Run the complete suite in an environment with Git and GNU patch (the host-only suite explicitly skips source exports when `TESSEL_SOURCE_REPO` is unset):

```bash
TESSEL_SOURCE_REPO=/path/to/tessel-desktop TESSEL_SPEC_REF=main \
  python3 -m unittest discover -s tests -v
bash -n scripts/build-rpms.sh
bash -n scripts/install-tessel-amd.sh
bash -n scripts/install-tessel-nvidia-open.sh
bash -n scripts/lib/tessel-common.sh
```

The source-export tests model the real spec/source split, dry-run every patch with GNU `patch -p1`, apply it with `git apply`, check changed-file scope, compare every patched file with its committed manifest-pinned identity, and exercise corrupted-input, changed-pin, duplicate-layout, incomplete-patch, and context-mismatch failures. Initial provenance was compared byte-for-byte with the documented upstream revisions during patch preparation. CI deliberately uses the committed hashes instead of resolving PR-head or local-only objects that a plain upstream clone may not contain.

Commit 1 result: **14 tests passed in a disposable Fedora 45 container**, including the shell source tests, GNU patch dry-runs, and mocked post-build component/suffix failure cases.

Commit 2 result: **15 tests passed in a disposable Fedora 45 container**, covering both shell and dock source pins, per-component incomplete-identity failures, GNU patch dry-runs, and mocked post-build checks for both RPMs. The suite also passed against a main-only bundle clone with PR head `ad4980eb…` and local dock commit `003df992…` confirmed absent, proving it does not depend on unpushed objects. A disposable RPM build and validation of the resulting binaries in a disposable VM are still required before any push or PR.

## Removal

Remove these downstream patches only when the integration repo's actual Fedora source pins contain the upstream fixes. An upstream merge alone is insufficient if the specs still pin older sources. Removal requires its own reviewed change, manifest update, fresh build, and VM smoke test.
