#!/bin/bash
# Crée les mots de passe du serveur. À lancer une fois, avant le premier démarrage.
set -euo pipefail
cd "$(dirname "$0")"
if [ -e secrets ]; then
  echo "Le dossier deploy/secrets existe déjà : rien n'a été modifié." >&2
  exit 1
fi
# Dossier fermé sur l'hôte ; fichiers lisibles pour l'utilisateur sans droits du conteneur.
umask 077
temporaire=$(mktemp -d ./secrets.XXXXXX)
trap 'rm -rf "$temporaire"' EXIT
proprietaire=$(openssl rand -hex 32)
app=$(openssl rand -hex 32)
sauvegarde=$(openssl rand -hex 32)
printf %s "$proprietaire" > "$temporaire"/mot_de_passe_proprietaire
printf %s "$app" > "$temporaire"/mot_de_passe_app
printf %s "$sauvegarde" > "$temporaire"/mot_de_passe_sauvegarde
printf %s "postgresql+psycopg://transivar_app:$app@base:5432/transivar" > "$temporaire"/transivar_base_url
printf %s "postgresql+psycopg://transivar_sauvegarde:$sauvegarde@base:5432/transivar" > "$temporaire"/transivar_base_sauvegarde_url
printf %s "postgresql+psycopg://transivar:$proprietaire@base:5432/transivar" > "$temporaire"/transivar_base_migration_url
openssl rand -base64 32 | tr -d '\n' > "$temporaire"/transivar_cle_maitresse
chmod 444 "$temporaire"/*
mv "$temporaire" secrets
trap - EXIT
echo "Secrets créés dans deploy/secrets. Conservez-en une copie en lieu sûr :"
echo "sans la clé maîtresse, les documents, données chiffrées et sauvegardes sont perdus."
