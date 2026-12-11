#!/usr/bin/env bash
# What the app needs in a VM, on top of the official Ubuntu desktop image it is made from (sandbox/vm.py IMAGE):
# the desktop in X11, logged in by itself, VNC and noVNC, Firefox, the browser terminals, the desktop user and the
# demo service. sandbox/vm.py (VM.set_up_system) runs it once, as root, right after a new VM is launched; most of it
# counts from the next boot, which comes right after.
#
# Only official sources, and nothing big: Ubuntu's own packages, and Mozilla's repository for Firefox (Ubuntu's own
# firefox is a snap). A few minutes.
#
# In its environment (from sandbox/vm.py):
#   NOVNC_PORT     noVNC: the desktop in the browser (http://<vm>:<port>/vnc.html)
#   VNC_PORT       VNC, only on localhost (noVNC talks to it)
#   TERMINAL_PORT  ttyd: terminals in the browser (http://<vm>:<port>/?arg=<n>)
#
# The app itself masks fwupd and sets the kernel argument clearcpuid=user_shstk (VM.guard_shadow_stack), and sets up
# desktops 2 and up and the agents' browser at every start (VM.set_up_desktops, VM.set_up_browser).

set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

DEMO_DIR=/opt/demo

# A desktop image updates itself on first boot; wait for apt's lock instead of failing.
APT="apt-get -y -o DPkg::Lock::Timeout=900"

if command -v cloud-init > /dev/null; then
    cloud-init status --wait || true
fi

# --- The root filesystem fills the disk ----------------------------------------------------

# VMs get bigger disks than the image: grow the root partition and its filesystem now and at every boot.
$APT update
$APT install cloud-guest-utils
cat > /usr/local/bin/sandbox-grow-root <<'EOF'
#!/usr/bin/env bash
source=$(findmnt -no SOURCE / | sed 's/\[.*//')
disk=$(lsblk -no PKNAME "$source" | head -1)
part=$(cat "/sys/class/block/$(basename "$source")/partition")
# growpart exits 1 when there is nothing to grow.
growpart "/dev/$disk" "$part" || true
case "$(findmnt -no FSTYPE /)" in
    ext4) resize2fs "$source" ;;
    xfs) xfs_growfs / ;;
    btrfs) btrfs filesystem resize max / ;;
esac
EOF
chmod 755 /usr/local/bin/sandbox-grow-root
/usr/local/bin/sandbox-grow-root
cat > /etc/systemd/system/sandbox-grow-root.service <<'EOF'
[Unit]
Description=Grow the root filesystem to fill the disk

[Service]
Type=oneshot
ExecStart=/usr/local/bin/sandbox-grow-root

[Install]
WantedBy=multi-user.target
EOF
systemctl enable sandbox-grow-root.service

# --- Packages ---------------------------------------------------------------------

$APT install sudo curl ca-certificates gnupg git tmux python3 iptables iproute2 xz-utils ttyd
$APT install xserver-xorg x11-xserver-utils xdotool scrot x11vnc novnc python3-websockify

# The agents drive the desktop through X11 (xdotool, scrot), so it needs an X11 session, never Wayland.
if ! ls /usr/share/xsessions/*.desktop > /dev/null 2>&1; then
    echo "This image's desktop has no X11 session, which the agents need (xdotool, scrot)."
    exit 1
fi

# Firefox: Mozilla's own package (Ubuntu's firefox is only a snap).
install -d -m 0755 /etc/apt/keyrings
curl -fsSL https://packages.mozilla.org/apt/repo-signing-key.gpg -o /etc/apt/keyrings/packages.mozilla.org.asc
echo "deb [signed-by=/etc/apt/keyrings/packages.mozilla.org.asc] https://packages.mozilla.org/apt mozilla main" > /etc/apt/sources.list.d/mozilla.list
printf 'Package: *\nPin: origin packages.mozilla.org\nPin-Priority: 1000\n' > /etc/apt/preferences.d/mozilla
$APT update
# A desktop image installs its snaps on first boot: wait for that before looking.
if command -v snap > /dev/null; then
    timeout 600 snap wait system seed.loaded || true
fi
if command -v snap > /dev/null && snap list firefox > /dev/null 2>&1; then
    snap remove --purge firefox
fi
# Ubuntu's own firefox package (a stub that installs the snap) has a higher version than Mozilla's, so apt counts
# Mozilla's as a downgrade.
$APT install --allow-downgrades firefox

# --- The desktop user -----------------------------------------------------------------

# uid 1000 if the image has one, otherwise we make dev. The app runs everything as this user.
desktop_user=$(id -nu 1000 2>/dev/null || true)
if [[ -z "$desktop_user" ]]; then
    useradd --create-home --uid 1000 --shell /bin/bash dev
    desktop_user=dev
fi
desktop_home=$(getent passwd "$desktop_user" | cut -d: -f6)
echo "$desktop_user ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/90-desktop-user
chmod 440 /etc/sudoers.d/90-desktop-user

# Read at login (the desktop session, the browser terminals, the agents' commands): Ubuntu has one, but just in case.
if [[ ! -f /etc/environment ]]; then
    echo 'PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin"' > /etc/environment
fi

# --- Quiet: no welcome wizard, no update or crash popups, no package manager in the background ---

# Purging these also removes Ubuntu's desktop meta-package, which would let a later `apt autoremove` strip out the
# desktop. So first mark everything installed as wanted on its own.
apt-mark showauto | xargs -r apt-mark manual > /dev/null
systemctl mask apt-daily.timer apt-daily-upgrade.timer
for package in gnome-initial-setup update-notifier apport whoopsie unattended-upgrades; do
    if dpkg -s "$package" > /dev/null 2>&1; then
        $APT purge "$package"
    fi
done
systemctl mask packagekit.service

# A desktop's network is run by NetworkManager. systemd-networkd manages no link then, so its wait-online job only
# holds up every boot for its 2 minute timeout.
if command -v NetworkManager > /dev/null; then
    systemctl mask systemd-networkd-wait-online.service
fi

# --- The desktop: X11, logs in by itself, never locks or blanks ----------------------

printf '[daemon]\nWaylandEnable=false\nAutomaticLoginEnable=true\nAutomaticLogin=%s\n' "$desktop_user" > /etc/gdm3/custom.conf
mkdir -p /etc/dconf/profile /etc/dconf/db/local.d
printf 'user-db:user\nsystem-db:local\n' > /etc/dconf/profile/user
cat > /etc/dconf/db/local.d/00-sandbox <<'EOF'
[org/gnome/desktop/session]
idle-delay=uint32 0

[org/gnome/desktop/screensaver]
lock-enabled=false

[org/gnome/desktop/lockdown]
disable-lock-screen=true

[org/gnome/shell]
favorite-apps=['firefox.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Terminal.desktop', 'org.gnome.Console.desktop']
EOF
dconf update
# In case anything still looks for it: first-login setup is done.
mkdir -p "$desktop_home/.config"
echo yes > "$desktop_home/.config/gnome-initial-setup-done"
chown -R "$desktop_user:" "$desktop_home/.config"

systemctl set-default graphical.target
# No screen blanking, whatever the desktop's own settings say.
printf '[Desktop Entry]\nType=Application\nName=No screen blanking\nExec=sh -c "xset s off; xset s noblank; xset -dpms"\nNoDisplay=true\n' > /etc/xdg/autostart/sandbox-no-blank.desktop

# --- The desktop in the browser: x11vnc + noVNC ---------------------------------------

# x11vnc starts inside the desktop session, so it gets the right display. Only on localhost; noVNC is the way in.
cat > /etc/xdg/autostart/x11vnc.desktop <<EOF
[Desktop Entry]
Type=Application
Name=x11vnc
Exec=x11vnc -forever -shared -nopw -localhost -rfbport $VNC_PORT -noxdamage
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF
cat > /etc/systemd/system/novnc.service <<EOF
[Unit]
Description=noVNC: the desktop in the browser
After=network.target

[Service]
ExecStart=/usr/bin/websockify --web /usr/share/novnc $NOVNC_PORT localhost:$VNC_PORT
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
systemctl enable novnc.service

# --- Terminals in the browser: ttyd + tmux -----------------------------------------------

# Each terminal tab opens http://<vm>:<port>/?arg=<n> and gets tmux session <n> as the desktop user.
# Closing the browser tab leaves the session running; the backend kills it when the tab is closed in the app.
cat > /usr/local/bin/sandbox-terminal <<'EOF'
#!/usr/bin/env bash
name="${1:-1}"
if [[ ! "$name" =~ ^[0-9]{1,4}$ ]]; then
    echo "Terminal names are numbers."
    exit 1
fi
user=$(id -nu 1000)
exec runuser -l "$user" -c "set -a; . /etc/environment; set +a; exec tmux new-session -A -s $name"
EOF
chmod 755 /usr/local/bin/sandbox-terminal

# Mouse on: the wheel scrolls back through output (hold Shift to select text).
cat > /etc/tmux.conf <<'EOF'
set -g mouse on
set -g history-limit 50000
set -g default-terminal "tmux-256color"
# Size a terminal to the browser tab used last, not the smallest one attached.
set -g window-size latest
EOF

# Input is allowed (ttyd before 1.7 always allows it and has no --writable). --url-arg: ?arg=<n> picks the terminal.
# The help is read first: in a pipe, ttyd's own exit code (or grep -q closing it early) would decide under pipefail.
ttyd_help=$(ttyd --help 2>&1 || true)
writable=""
if [[ $ttyd_help == *--writable* ]]; then
    writable="--writable"
fi
cat > /etc/systemd/system/ttyd.service <<EOF
[Unit]
Description=ttyd: terminals in the browser
After=network.target

[Service]
ExecStart=/usr/bin/ttyd --port $TERMINAL_PORT $writable --url-arg -t disableLeaveAlert=true -t fontSize=14 /usr/local/bin/sandbox-terminal
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
systemctl enable ttyd.service

# --- The demo service -----------------------------------------------------------------------

# The main agents write the start command to DEMO_DIR/run.sh, then `sudo systemctl enable --now demo`.
# It survives the agent's shell ending and VM restarts. Logs: `journalctl -u demo`.
mkdir -p "$DEMO_DIR"
printf '#!/usr/bin/env bash\necho "No demo yet: the agent writes the start command here."\nexit 1\n' > "$DEMO_DIR/run.sh"
chmod 755 "$DEMO_DIR/run.sh"
chown -R "$desktop_user:" "$DEMO_DIR"
cat > /etc/systemd/system/demo.service <<EOF
[Unit]
Description=The repo's demo, started by the agent
After=network-online.target docker.service

[Service]
User=$desktop_user
WorkingDirectory=$desktop_home
EnvironmentFile=/etc/environment
ExecStart=$DEMO_DIR/run.sh
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

apt-get clean
