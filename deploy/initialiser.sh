#!/bin/bash
# Exécuté une seule fois par PostgreSQL, à la création de la base.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -v mot_de_passe_app="$(cat /run/secrets/mot_de_passe_app)" \
  -v mot_de_passe_sauvegarde="$(cat /run/secrets/mot_de_passe_sauvegarde)" \
  -v base="$POSTGRES_DB" \
  -f /opt/transivar/creer_roles.sql
# « all » ne couvre pas la réplication, dont le service de sauvegarde a besoin.
echo "host replication transivar_sauvegarde all scram-sha-256" >> "$PGDATA/pg_hba.conf"
