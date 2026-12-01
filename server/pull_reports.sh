#!/bin/sh
# Reports are written on the server – pull them into this checkout. Read-only, one direction.
# Host alias and slug from client.json (server.host_alias, client.slug); SSH alias "<host_alias>-<slug>".
cd "$(dirname "$0")/.." || exit 1
H=$(python3 -c "import json;c=json.load(open('client.json'));print(c['server']['host_alias']+'-'+c['client']['slug'])") || exit 1
rsync -a --exclude logs "$H:ppc/reports/" reports/ && ls -t reports/*.md 2>/dev/null | head -5
