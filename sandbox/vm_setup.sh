#!/usr/bin/env bash
# The little the app needs in a VM on top of the official Ubuntu desktop image it is made from (sandbox/vm.py IMAGE):
# a root filesystem that fills the disk, the desktop in X11, logged in by itself and never locked, that desktop in the
# browser (x11vnc, noVNC), what the agents drive it with (xdotool, scrot), and git. Everything else a job needs, its
# agent installs. sandbox/vm.py (VM.set_up_system) runs it once, as root, right after a new VM is launched; most of it
# counts from the next boot, which comes right after.
#
# Only Ubuntu's own packages. A minute or two.
#
# In its environment (from sandbox/vm.py):
#   NOVNC_PORT  noVNC: the desktop in the browser (http://<vm>:<port>/vnc.html)
#   VNC_PORT    VNC, only on localhost (noVNC talks to it)
#
# The app itself masks fwupd and sets the kernel argument clearcpuid=user_shstk (VM.guard_shadow_stack), and sets up
# desktops 2 and up and the agents' browser at every start (VM.set_up_desktops, VM.set_up_browser).

set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive

# A desktop image updates itself on first boot; wait for apt's lock instead of failing.
APT="apt-get -y -o DPkg::Lock::Timeout=900"

if command -v cloud-init > /dev/null; then
    cloud-init status --wait || true
fi

# --- Packages ---------------------------------------------------------------------

# growpart (cloud-guest-utils) for the disk, iptables for the VM's internet numbers (sandbox/vms.py), the rest for the
# desktop. The agents drive the desktop through X11 (xdotool, scrot), so it needs an X11 session, never Wayland.
$APT update
$APT install cloud-guest-utils iptables git curl xserver-xorg x11-xserver-utils xdotool scrot x11vnc novnc python3-websockify
if ! ls /usr/share/xsessions/*.desktop > /dev/null 2>&1; then
    echo "This image's desktop has no X11 session, which the agents need (xdotool, scrot)."
    exit 1
fi

# --- The root filesystem fills the disk ----------------------------------------------------

# VMs get bigger disks than the image: grow the root partition and its filesystem now and at every boot.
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

# --- Quiet: no welcome wizard, no update or crash popups, no package manager in the background ---

# The agents install packages themselves: nothing else may hold apt's lock, and no popup may sit on their screenshots.
# Purging these also removes Ubuntu's desktop meta-package, which would let a later `apt autoremove` strip out the
# desktop. So first mark everything installed as wanted on its own.
apt-mark showauto | xargs -r apt-mark manual > /dev/null
systemctl mask apt-daily.timer apt-daily-upgrade.timer packagekit.service
for package in gnome-initial-setup update-notifier apport whoopsie unattended-upgrades; do
    if dpkg -s "$package" > /dev/null 2>&1; then
        $APT purge "$package"
    fi
done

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

apt-get clean
