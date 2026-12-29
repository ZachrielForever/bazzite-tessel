# Tessel-only graphical authentication helpers.  The openssh-askpass package
# retains its upstream gnome-ssh-askpass filename; it is not a GNOME session.
if [[ -x /usr/libexec/bazzite-tessel-session-choice ]]; then
    if [[ -n "${WAYLAND_DISPLAY:-}" || -n "${DISPLAY:-}" ]]; then
        if [[ -x /usr/bin/pinentry-qt ]]; then
            export PINENTRY_BINARY=/usr/bin/pinentry-qt
        fi
        export SSH_ASKPASS=/usr/libexec/openssh/gnome-ssh-askpass
        export SUDO_ASKPASS=/usr/libexec/openssh/gnome-ssh-askpass
        export SSH_ASKPASS_REQUIRE=prefer
    else
        if [[ -x /usr/bin/pinentry-curses ]]; then
            export PINENTRY_BINARY=/usr/bin/pinentry-curses
        fi
        unset SSH_ASKPASS_REQUIRE 2>/dev/null || true
    fi
fi
