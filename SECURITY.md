# Security policy

## Supported status

This is an unofficial, volunteer-run, local-proof experiment. It does not publish daily images or provide a supported release channel. Current `bring-up` images must not be used on daily-use machines.

## Integrity trust boundaries

- GHCR base/akmods/Brew inputs are digest-pinned and Cosign-verified with the reviewed Bazzite key in each CI image leg. The Fedora builder is digest-pinned but is not verified with that key. Rechunk canonicalizes the Chunkah pin, checks Podman's reported digest, and Cosign-verifies that exact digest with the reviewed CoreOS GitHub identity before use.
- Downloaded assets use tagged or full-commit URLs and independent SHA-256 pins in `build_files/download-pins.json`. The Steam bootstrap uses a tracked, structurally parsed manifest and verifies every package against its recorded size and SHA-256. ZIP extraction rejects traversal, special files, escaping links, and symlink pivots; generated metadata cannot overwrite a link.
- RPM `SHA256SUMS` and manifest files are adjacent integrity metadata, not a signature or independent trust root. Local package GPG checks are disabled only for locally produced Tessel RPMs; repository GPG checks remain enabled. Review the producer and artifact transfer channel rather than treating a coherent checksum replacement as impossible.
- Live Fedora, Terra, COPR, and other DNF repository content remains mutable. Exact input pins do not provide bit-for-bit reproducibility.
- Local-proof automation has no registry login, push, image signing, attachment, or moving-tag promotion path. Rechunk refuses existing output tags, canonicalizes local tag aliases including default `:latest`, serializes each output's check/tag/inspect sequence with a lock, resolves the input before scrubbing, and binds config and rootfs to Buildah's commit-time iidfile identity. Cleanup is verified and raw local inputs are preserved.

## Reporting a problem

- For defects in this fork's integration, scripts, variant manifests, or workflows, open an issue at https://github.com/ZachrielForever/bazzite-tessel/issues with the image digest, source commits, logs, and reproduction steps. Remove credentials, tokens, personal paths, and other sensitive information first.
- For defects in Tessel itself, report them to https://github.com/GloriousEggroll/tessel-desktop/issues with evidence that isolates the upstream behavior.
- For defects in Bazzite's imported build logic, report them to https://github.com/ublue-os/bazzite/issues when they are not specific to this fork's variant changes.
- For Fedora package vulnerabilities, follow Red Hat Product Security's confidential reporting process at https://access.redhat.com/security/team/contact.

Do not publish exploit details, credentials, signing material, or a vulnerable image digest before the relevant maintainers have had a reasonable opportunity to respond.

## License

The imported Bazzite source is primarily Apache License 2.0; see `LICENSE`. Individual imported components, firmware, Tessel packages, and other dependencies may have different licenses. Consult their respective repositories and package metadata.
