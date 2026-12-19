#!/usr/bin/env bash
# Runs ON the server (Ubuntu 24.04) to install or update the app. Safe to run again after a git pull.
# Before the first run: put .env and models/photo_classifier.joblib in ~/winterhacks-app.
set -euo pipefail
cd /home/ubuntu/winterhacks-app

# why: 2 GB of swap (disk used as spare memory), so loading the classifier on a 2 GB server can't crash it
if [ ! -f /swapfile ]; then
  sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
fi

sudo apt-get update -q
sudo apt-get install -y -q nginx
# uv installs the same Python version as on the laptop (3.14), so the trained model loads the same way
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
uv venv --python 3.14 --allow-existing .venv
# why: --torch-backend cpu skips ~3 GB of graphics-card code the server can't use
uv pip install --python .venv/bin/python --torch-backend cpu -r requirements.txt gunicorn

.venv/bin/python manage.py collectstatic --noinput
.venv/bin/python manage.py check --deploy --fail-level ERROR

# HTTPS: PATTI_DOMAIN in .env (e.g. 54-66-67-4.sslip.io) gets a free Let's Encrypt certificate once.
# why: we keep writing our own nginx file on every deploy, so certbot only fetches the certificate (certonly)
DOMAIN=$(grep -E '^PATTI_DOMAIN=' .env | cut -d= -f2- || true)
if [ -n "$DOMAIN" ]; then
  sudo apt-get install -y -q certbot python3-certbot-nginx
  if [ ! -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
    sudo cp deploy/nginx.conf /etc/nginx/sites-available/default && sudo systemctl restart nginx
    sudo certbot certonly --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email
  fi
  sed "s/PATTI_DOMAIN/$DOMAIN/g" deploy/nginx-https.conf | sudo tee /etc/nginx/sites-available/default >/dev/null
else
  sudo cp deploy/nginx.conf /etc/nginx/sites-available/default
fi
sudo nginx -t
sudo cp deploy/winterhacks.service /etc/systemd/system/winterhacks.service
sudo systemctl daemon-reload
sudo systemctl enable --now winterhacks
sudo systemctl restart winterhacks nginx
echo "Deployed."
