#!/bin/sh
# OSCR Journals online, in one go, run by the owner in their own Terminal (journals/README.md, "Online"):
#
#   1. the pages built (journals/ui: npm ci, then the build);
#   2. the database oscr_journals created if missing (Western Europe), its id written into
#      journals/wrangler.toml, its tables made (migrations/d1-journals/);
#   3. the Worker "oscr-journals" deployed (first, so that the secrets below have a Worker to go to);
#   4. the server key SESSION_KEY, made here and never shown;
#   5. the ORCID sign-in: the client id and secret pasted without being shown (the registry's own ORCID
#      application may serve, once its list of redirect addresses has the journals' one, printed below);
#      ORCID_ISSUER says sandbox or production;
#   6. the editors' ORCID iDs (EDITOR_ORCIDS). A secret takes effect at once, without a new deployment.
#   The registry's Worker, its site and its nightly are never touched.
#
#   cd ~/OSCR && sh tools/setup_journals.sh
#
# It runs again safely: what exists is kept, and an empty answer keeps the current value. It uses
# wrangler's own login (the one the nightly deployment uses): no API token. Free plans of Workers and D1.
set -eu
cd "$(dirname "$0")/.."
ROOT=$(pwd)
J="$ROOT/journals"
CONFIG="$J/wrangler.toml"
# The registry's own wrangler (website/node_modules), the same login as the nightly's deployment.
if [ -x "$ROOT/website/node_modules/.bin/wrangler" ]; then W="$ROOT/website/node_modules/.bin/wrangler"; else W="npx wrangler"; fi

say() { printf '\n== %s\n' "$1"; }
wr() { (cd "$J" && $W "$@"); }

ask_secret() {
  name=$1
  printf '%s: ' "$name"
  stty -echo 2>/dev/null || true
  IFS= read -r value || value=""
  stty echo 2>/dev/null || true
  printf '\n'
  value=$(printf '%s' "$value" | tr -d '[:space:]')
  if [ -z "$value" ]; then
    echo "  kept"
  else
    printf '%s' "$value" | wr secret put "$name" >/dev/null
    echo "  stored"
  fi
  value=""
}

say "1/6 Cloudflare login and the pages"
if ! wr whoami </dev/null >/dev/null 2>&1; then
  echo "Not logged in to Cloudflare. Run:  cd $ROOT/website && npx wrangler login"
  echo "then run this script again."
  exit 1
fi
(cd "$J/ui" && npm ci --silent && node build.js >/dev/null 2>&1)
echo "pages built in journals/ui/dist"

say "2/6 The database"
if grep -q 'database_id = "SET-BY-tools/setup_journals.sh"' "$CONFIG"; then
  id=$(wr d1 list --json </dev/null 2>/dev/null | python3 -c 'import json,sys; print(next((d["uuid"] for d in json.load(sys.stdin) if d.get("name")=="oscr_journals"), ""))')
  if [ -z "$id" ]; then
    wr d1 create oscr_journals --location weur </dev/null >/dev/null
    id=$(wr d1 list --json </dev/null 2>/dev/null | python3 -c 'import json,sys; print(next((d["uuid"] for d in json.load(sys.stdin) if d.get("name")=="oscr_journals"), ""))')
    echo "oscr_journals: created (Western Europe)"
  else
    echo "oscr_journals: exists"
  fi
  [ -n "$id" ] || { echo "The database's id could not be read: run the script again."; exit 1; }
  sed -i '' "s/SET-BY-tools\/setup_journals.sh/$id/" "$CONFIG" 2>/dev/null || sed -i "s/SET-BY-tools\/setup_journals.sh/$id/" "$CONFIG"
  echo "its id is written in journals/wrangler.toml (commit it with the next change)"
else
  echo "oscr_journals: already bound in journals/wrangler.toml"
fi
wr d1 migrations apply oscr_journals --remote </dev/null | tail -n 2

say "3/6 Online"
url=$(wr deploy </dev/null 2>&1 | grep -o 'https://[^ ]*workers.dev' | head -n 1 || true)
echo "deployed: ${url:-(the address is in Cloudflare's dashboard)}"

say "4/6 The server key"
if wr secret list </dev/null 2>/dev/null | grep -qw SESSION_KEY; then
  echo "SESSION_KEY: already set, kept"
else
  openssl rand -base64 48 | tr -d '\n' | wr secret put SESSION_KEY >/dev/null
  echo "SESSION_KEY: made and stored (never shown)"
fi

say "5/6 ORCID sign-in"
echo "In ORCID's developer tools, the application's redirect addresses must include:"
echo "  ${url:-https://oscr-journals.<your-account>.workers.dev}/api/auth/orcid/callback"
echo "Paste each value (Enter alone keeps the current one; nothing is shown):"
ask_secret ORCID_CLIENT_ID
ask_secret ORCID_CLIENT_SECRET
printf 'ORCID_ISSUER (Enter = keep; "https://orcid.org" for real ORCID, "https://sandbox.orcid.org" for tests): '
IFS= read -r issuer || issuer=""
if [ -n "$issuer" ]; then printf '%s' "$issuer" | wr secret put ORCID_ISSUER >/dev/null; echo "  stored"; else echo "  kept"; fi

say "6/6 The editors"
printf 'EDITOR_ORCIDS, comma separated (Enter = keep): '
IFS= read -r editors || editors=""
if [ -n "$editors" ]; then printf '%s' "$editors" | wr secret put EDITOR_ORCIDS >/dev/null; echo "  stored"; else echo "  kept"; fi

echo
echo "Done. The journals answer at the address above. Sign in there with your ORCID iD: the editor's desk is /editor.html."
