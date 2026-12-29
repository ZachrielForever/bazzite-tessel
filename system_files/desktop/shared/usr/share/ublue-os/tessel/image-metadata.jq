# Shared strict image-metadata parser for Bazzite-Tessel setup scripts.
# Invoke with: jq -er -s -f /usr/share/ublue-os/tessel/image-metadata.jq
# The caller supplies the fixed image-info.json path on stdin.

def string_field($name):
  if (.[$name] | type) == "string" and .[$name] != "" then .[$name]
  else error("invalid nonempty string metadata field: \($name)")
  end;

if length != 1 then error("expected exactly one JSON document") else .[0] end
| if type != "object" then error("image metadata root must be an object") else . end
| {
    image_name: string_field("image-name"),
    base_image_name: string_field("base-image-name"),
    image_branch: string_field("image-branch"),
    build_deck: string_field("build-deck"),
    build_nvidia: string_field("build-nvidia"),
    build_tessel: string_field("build-tessel"),
    session_mode: string_field("tessel-session-mode"),
    proof_mode: string_field("tessel-proof-mode"),
    desktop_environment: string_field("desktop-environment"),
    desktop_session: string_field("desktop-session"),
    fedora_version: string_field("fedora-version"),
    image_ref: string_field("image-ref"),
    image_tag: string_field("image-tag"),
    tessel_commit: string_field("tessel-commit"),
    image_vendor: string_field("image-vendor"),
    version: string_field("version"),
    version_pretty: string_field("version-pretty")
  }
| if (.build_deck == "TRUE" or .build_deck == "FALSE")
     and (.build_nvidia == "TRUE" or .build_nvidia == "FALSE")
     and (.build_tessel == "TRUE" or .build_tessel == "FALSE")
  then .
  else error("invalid boolean build-flag metadata")
  end
| if .proof_mode == "no-fallback-static"
     and (.tessel_commit | test("^[0-9a-f]{40}$") | not)
  then error("invalid no-fallback Tessel commit metadata")
  else .
  end
| if .proof_mode == "no-fallback-static"
     and (.image_vendor != "ZachrielForever"
          or (.version | test("^45\\.[A-Za-z0-9._-]+$") | not)
          or (.version_pretty | startswith("Local proof") | not))
  then error("invalid no-fallback producer identity metadata")
  else .
  end
| if .proof_mode == "no-fallback-static"
     and (.image_ref != "containers-storage:localhost/\(.image_name):\(.image_tag)"
          or (.image_tag | test("^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$") | not))
  then error("invalid no-fallback local image reference metadata")
  else .
  end
| if .proof_mode == "bring-up" then .
  elif .proof_mode == "no-fallback-static" then
    if .image_name == "bazzite-tessel-mesa" then
      if .base_image_name == "kinoite"
         and .build_deck == "TRUE"
         and .build_nvidia == "FALSE"
         and .build_tessel == "TRUE"
         and .session_mode == "deck"
         and .desktop_environment == "tessel"
         and .desktop_session == "tessel.desktop"
         and .fedora_version == "45"
      then .
      else error("inconsistent no-fallback Mesa metadata")
      end
    elif .image_name == "bazzite-tessel-nvidia-open" then
      if .base_image_name == "kinoite"
         and .build_deck == "FALSE"
         and .build_nvidia == "TRUE"
         and .build_tessel == "TRUE"
         and .session_mode == "desktop"
         and .desktop_environment == "tessel"
         and .desktop_session == "tessel.desktop"
         and .fedora_version == "45"
      then .
      else error("inconsistent no-fallback NVIDIA metadata")
      end
    else error("unsupported no-fallback image identity")
    end
  else error("unsupported Tessel proof mode")
  end
| [
    .image_name, .base_image_name, .image_branch,
    .build_deck, .build_nvidia, .build_tessel,
    .session_mode, .proof_mode, .desktop_environment,
    .desktop_session, .fedora_version, .image_ref, .image_tag,
    .tessel_commit, .image_vendor, .version, .version_pretty
  ]
| @tsv
