#!/usr/bin/env bash
# Sets a plain Debian computer (12 or 13) up to run Seraph: everything it needs, the vault, the latest release and the
# service that runs it with the computer. Running it again is safe: what is there already stays as it is.
#
# From a clone, copy it to the server, then run it there as the user Seraph runs as (it asks for sudo itself):
#     scp deploy/setup-server.sh you@server:
#     ssh -t you@server bash setup-server.sh
# It installs shu-chen-dot-ca/seraph; another copy of it on GitHub: bash setup-server.sh owner/name
#
# It asks for the AWS access key and region (only when ~/.aws has no [seraph] profile yet), then for each token the
# vault doesn't have yet (github_searcher/secret_vault.py setup()). docs/setup.md says where each one comes from.
#
# After it: ~/seraph/current -> releases/<tag>, ~/seraph/data, and the user service seraph (deploy/seraph.service) on
# http://127.0.0.1:8001, started with the computer, installing new releases by itself (github_searcher/updates.py).
set -euo pipefail
REPO="${1:-shu-chen-dot-ca/seraph}"
LIVE="$HOME/seraph"
PORT=8001
export PATH="$HOME/.local/bin:$PATH"

if [[ "$(id -u)" == "0" ]]; then
    echo "Run it as the user Seraph runs as, not as root: it asks for sudo itself."
    exit 1
fi
if [[ ! -e /dev/kvm ]]; then
    echo "There is no /dev/kvm: turn on virtualization (VT-x or AMD-V) in the BIOS. Seraph's VMs need it."
    exit 1
fi

echo "== Packages"
sudo apt-get update
# openssh-server: the page is opened from another computer through SSH (the end of this script).
sudo apt-get install -y ca-certificates curl git gnupg lsof openssh-server python3 tar

# Incus from Zabbly's repository: Debian's own is older than the one Seraph is made with.
if ! command -v incus > /dev/null; then
    sudo mkdir -p /etc/apt/keyrings
    sudo curl -fsSL https://pkgs.zabbly.com/key.asc -o /etc/apt/keyrings/zabbly.asc
    CODENAME=$(. /etc/os-release && echo "$VERSION_CODENAME")
    ARCH=$(dpkg --print-architecture)
    printf 'Enabled: yes\nTypes: deb\nURIs: https://pkgs.zabbly.com/incus/stable\nSuites: %s\nComponents: main\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/zabbly.asc\n' "$CODENAME" "$ARCH" \
        | sudo tee /etc/apt/sources.list.d/zabbly-incus-stable.sources > /dev/null
    sudo apt-get update
    sudo apt-get install -y incus
fi

# Node.js 22 or later, for Fix all's checks (npm ci, npm run build): Debian's own is older.
NODE_MAJOR=0
if command -v node > /dev/null; then
    NODE_MAJOR=$(node -p 'process.versions.node.split(".")[0]')
fi
if [[ "$NODE_MAJOR" -lt 22 ]]; then
    curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
    sudo apt-get install -y nodejs
fi

# uv, which brings the Python Seraph runs on.
if ! command -v uv > /dev/null; then
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi

echo "== Incus"
sudo usermod -aG incus-admin "$USER"
if ! sudo incus storage show default > /dev/null 2>&1; then
    sudo incus admin init --minimal
fi
# The VMs' network: the internet, but never this computer or the local network (docs/sandbox.md).
if ! sudo incus network acl show sandbox-egress > /dev/null 2>&1; then
    sudo incus network acl create sandbox-egress
    sudo incus network acl rule add sandbox-egress egress action=reject \
        destination=10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,169.254.0.0/16,100.64.0.0/10,0.0.0.0/8,127.0.0.0/8,224.0.0.0/4,240.0.0.0/4
fi
if ! sudo incus network show sandboxbr0 > /dev/null 2>&1; then
    sudo incus network create sandboxbr0 ipv4.nat=true ipv6.address=none \
        security.acls=sandbox-egress \
        security.acls.default.egress.action=allow \
        security.acls.default.ingress.action=allow
fi
if ! sudo incus profile show sandbox > /dev/null 2>&1; then
    sudo incus profile create sandbox
    sudo incus profile device add sandbox eth0 nic network=sandboxbr0 name=eth0
    sudo incus profile device add sandbox root disk pool=default path=/
fi

# The latest release, the first time: its code, its built page (CI attaches it) and its Python packages. Later ones come
# by themselves (github_searcher/updates.py).
if [[ ! -e "$LIVE/current" ]]; then
    echo "== Seraph"
    if ! RELEASE=$(curl -fsSL "https://api.github.com/repos/$REPO/releases/latest"); then
        echo "GitHub shows no release of $REPO: push to main once, and CI makes one."
        exit 1
    fi
    TAG=$(echo "$RELEASE" | python3 -c 'import json, sys; print(json.load(sys.stdin)["tag_name"])')
    FOLDER="$LIVE/releases/$TAG"
    rm -rf "$FOLDER"
    mkdir -p "$FOLDER/frontend/dist" "$LIVE/data"
    curl -fsSL "https://github.com/$REPO/archive/refs/tags/$TAG.tar.gz" | tar -xz --strip-components=1 -C "$FOLDER"
    if ! curl -fsSL -o "$FOLDER/frontend-dist.tar.gz" "https://github.com/$REPO/releases/download/$TAG/frontend-dist.tar.gz"; then
        echo "Release $TAG has no frontend-dist.tar.gz: it is older than CI's release job. A push to main that passes CI makes one."
        exit 1
    fi
    tar -xzf "$FOLDER/frontend-dist.tar.gz" -C "$FOLDER/frontend/dist"
    rm "$FOLDER/frontend-dist.tar.gz"
    (cd "$FOLDER" && uv sync --frozen --no-dev)
    echo "$TAG" > "$FOLDER/VERSION"
    ln -sfn "releases/$TAG" "$LIVE/current"
fi

echo "== Secrets"
(cd "$LIVE/current" && SERAPH_REPO="$REPO" .venv/bin/python -m github_searcher.secret_vault)

echo "== Service"
mkdir -p "$HOME/.config/systemd/user"
cp "$LIVE/current/deploy/seraph.service" "$HOME/.config/systemd/user/seraph.service"
# The user's services run without anyone logged in, from the start of the computer.
sudo loginctl enable-linger "$USER"
# A group counts from the next login: without incus-admin in this shell yet, the user's services start again to get it.
if ! id -nG | grep -qw incus-admin; then
    sudo systemctl restart "user@$(id -u).service"
fi
systemctl --user daemon-reload
systemctl --user enable seraph
systemctl --user restart seraph

for i in $(seq 120); do
    if curl -sf "http://127.0.0.1:$PORT/api/health" > /dev/null; then
        echo
        echo "Seraph $(cat "$LIVE/current/VERSION") runs on this computer at http://127.0.0.1:$PORT."
        # This computer's address on its network: the one its traffic to the internet leaves from.
        ADDRESS=$(ip -4 route get 1.1.1.1 | grep -oP 'src \K\S+')
        echo "From your own computer: ssh -N -L 23817:127.0.0.1:$PORT $USER@$ADDRESS, then open http://127.0.0.1:23817"
        echo "Its log: journalctl --user -u seraph -f"
        exit 0
    fi
    sleep 1
done
echo "Seraph didn't answer within 2 minutes. Its log: journalctl --user -u seraph -n 100"
exit 1
