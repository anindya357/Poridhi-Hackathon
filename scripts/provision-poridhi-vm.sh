#!/usr/bin/env sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "Run this script as root on the Poridhi Ubuntu VM." >&2
  exit 1
fi

DEPLOY_USER=${1:-}
if [ -z "$DEPLOY_USER" ] || ! id "$DEPLOY_USER" >/dev/null 2>&1; then
  echo "Usage: sudo sh scripts/provision-poridhi-vm.sh <existing-deploy-user>" >&2
  exit 1
fi

. /etc/os-release
case "$ID" in
  ubuntu|debian) ;;
  *) echo "Only Ubuntu or Debian is supported by this provisioning script." >&2; exit 1 ;;
esac

apt-get update
apt-get install -y ca-certificates curl gnupg
install -m 0755 -d /etc/apt/keyrings
curl -fsSL "https://download.docker.com/linux/$ID/gpg" | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
chmod a+r /etc/apt/keyrings/docker.gpg

architecture=$(dpkg --print-architecture)
codename=${VERSION_CODENAME:?VERSION_CODENAME is missing from os-release}
printf '%s\n' \
  "deb [arch=$architecture signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/$ID $codename stable" \
  > /etc/apt/sources.list.d/docker.list

apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
usermod -aG docker "$DEPLOY_USER"
install -d -o "$DEPLOY_USER" -g "$DEPLOY_USER" /opt/cinemaseat /opt/cinemaseat/releases

docker version
docker compose version
echo "VM provisioning complete. Reconnect the deploy user's SSH session to apply docker group membership."
