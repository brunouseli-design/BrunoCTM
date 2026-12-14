#!/usr/bin/env bash
# Installa le dipendenze Python e il programma rclone (binario ufficiale) nella cartella bin del progetto.
set -euo pipefail
pip install -r requirements.txt
mkdir -p bin
curl -sSfL https://downloads.rclone.org/rclone-current-linux-amd64.zip -o /tmp/rclone.zip
python3 - <<'PY'
import zipfile, os
z = zipfile.ZipFile('/tmp/rclone.zip')
n = next(x for x in z.namelist() if x.endswith('/rclone'))
open('bin/rclone', 'wb').write(z.read(n)); os.chmod('bin/rclone', 0o755)
PY
bin/rclone version | head -1
