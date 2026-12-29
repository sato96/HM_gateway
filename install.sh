#!/bin/bash
set -e

echo "[*] Updating packages..."
sudo apt-get update && sudo apt-get install -y python3 python3-venv python3-pip git logrotate

echo "[*] Creating virtualenv..."
python3 -m venv venv

echo "[*] Installing dependecies..."
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt

echo "[*] Creating log files..."
sudo touch /var/log/HM_gateway.log
sudo chown sato96:sato96 /var/log/HM_gateway.log

echo "[*] Installing configuration of logrotate..."
sudo cp logrotate.conf /etc/logrotate.d/HM_gateway
sudo chown root:root /etc/logrotate.d/HM_gateway
sudo chmod 644 /etc/logrotate.d/HM_gateway

echo "[*] Installation complete!"

echo "[!] Remember to set env variables in the service file"
