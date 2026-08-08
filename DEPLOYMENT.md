# CinemaSeat deployment

Production deployment is deliberately separated from source control. GitHub Actions creates a
release only from a revision that passed `CI`, transfers tracked files with `git archive`, writes
the production `.env` from a GitHub secret, and activates the release only after health checks.

## 1. Prepare the Poridhi VM

Create a non-root SSH deployment user with key authentication, copy
`scripts/provision-poridhi-vm.sh` to the VM, and run:

```bash
sudo sh provision-poridhi-vm.sh <deploy-user>
```

Reconnect afterward so Docker group membership takes effect. Configure the VM firewall/security
group for SSH and the application port. For a normal HTTP demo, set `APP_PORT=80` in the production
environment and allow TCP port 80. DNS and TLS can be placed in front of that port if available.

## 2. Configure GitHub

Create a protected GitHub environment named `production`. Add these repository or environment
secrets:

- `PORIDHI_HOST`: public VM hostname or IP.
- `PORIDHI_USER`: non-root deployment user.
- `PORIDHI_SSH_PRIVATE_KEY`: private key whose public half is authorized on the VM.
- `PORIDHI_KNOWN_HOSTS`: the VM's pinned SSH host-key line, verified out of band before it is
  added to GitHub.
- `PRODUCTION_ENV_FILE`: complete production `.env` contents. Start from `.env.example`, set a
  strong unique `POSTGRES_PASSWORD` and `GATEWAY_SECRET`, and set `APP_PORT` to the exposed port.

Under **Settings → Secrets and variables → Actions → Variables**, add these as **repository
variables** (not `production` environment variables and not secrets):

- `PORIDHI_DEPLOY_ENABLED=true` enables CD after the first manual VM check.
- `PORIDHI_PUBLIC_URL`, for example `http://demo.example.com`.
- `PORIDHI_SSH_PORT` (default `22`).
- `PORIDHI_DEPLOY_PATH` (default `/opt/cinemaseat`).
- `PORIDHI_APP_PORT` (default `8080`); it must match `APP_PORT` in `PRODUCTION_ENV_FILE`.

The enable flag must be repository-scoped because GitHub evaluates the Deploy job's `if` condition
before it loads variables from the `production` environment. Its value must be lowercase `true`
without quotes.

No `.env`, SSH key, or production secret belongs in Git. `.gitignore` excludes common environment
and private-key filenames, and the deployment bundle is generated from tracked files only.

## 3. Automatic deployment

Push to `main`. The CI workflow must pass backend unit/integration checks, frontend checks, and the
Compose image build. Only then does the Deploy workflow run, and only when
`PORIDHI_DEPLOY_ENABLED` is `true`.

The deployment keeps versioned releases under `/opt/cinemaseat/releases/<commit>`. It validates
Compose, pulls runtime images, builds application images, starts the stack, and checks `/health`
locally and through the public URL. GitHub performs a second public check from its own runner. A
failed check fails the deployment and requests rollback to the preceding healthy release.

If CI passes but Deploy is shown as `skipped`, confirm that `PORIDHI_DEPLOY_ENABLED` is a
repository variable with the exact value `true`, then run the CI workflow on `main` again. A
previously skipped Deploy run is not automatically retriggered when a variable changes.

## 4. Manual verification

From a machine outside the VM network:

```bash
curl --fail --show-error https://your-public-host/health
curl --fail --show-error https://your-public-host/api/v1/movies
```

Complete one browser booking through the public origin. Confirm the worker's gateway charge uses
the internal callback URL `http://backend:8000/api/v1/payments/callback`; the browser and public
gateway never need a separately exposed backend port.

## 5. Rollback and redeploy

The deployment script maintains `current` and `previous` release links. To roll back manually:

```bash
cd /opt/cinemaseat/current
DEPLOY_ROOT=/opt/cinemaseat \
LOCAL_HEALTH_URL=http://127.0.0.1:8080/health \
sh scripts/rollback.sh
```

Use the actual application port in `LOCAL_HEALTH_URL`. The rollback is considered successful only
after the restored release passes its health check. To redeploy the latest revision, re-run its
successful Deploy workflow after correcting the infrastructure or configuration issue.
