# NVIDIA-open repository artwork

`logo.png` is the official Bazzite logo, copied unmodified from the Bazzite
repository (`repo_content/logo.png` in <https://github.com/ublue-os/bazzite>,
SHA256 `985a91e2b98f0d82958eb1846ae8d22e9dfd18efc52e32ad85453d06cff8d06d`).
The Bazzite press kit asks that artwork not be distorted or modified,
including spacing, color, elements, and scaling.

The file is referenced by the `io.artifacthub.package.logo-url` OCI label in
`Containerfile.nvidia-open`. Artifact Hub accepts PNG logos up to 2 MiB; this
file is 54 981 bytes. The label URL is derived from the `IMAGE_SOURCE` build
arg so overriding the source repository also overrides the logo/readme URLs
consistently.

The dock application menu icon under
`system_files/nvidia-open/usr/share/tessel/dock/icons/` is likewise the
official Bazzite color mark, unmodified
(`system_files/overrides/usr/share/icons/hicolor/scalable/places/distributor-logo.svg`
in the Bazzite repository, SHA256
`7996f592b8a943114314c15f92bdffacf245a2dc201d525244dcb0a4ad2238d9`), shipped
under both dock icon names because the color mark reads correctly on dark and
light bars.
