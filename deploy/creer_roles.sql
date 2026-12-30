-- Crée les comptes distincts du propriétaire de la base. Peut être relancé sans risque.
-- Variables psql attendues : mot_de_passe_app, mot_de_passe_sauvegarde, base.
SELECT format('CREATE ROLE transivar_app LOGIN PASSWORD %L', :'mot_de_passe_app')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'transivar_app') \gexec
SELECT format(
  'CREATE ROLE transivar_sauvegarde LOGIN REPLICATION PASSWORD %L', :'mot_de_passe_sauvegarde')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'transivar_sauvegarde') \gexec
REVOKE ALL ON DATABASE :"base" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"base" TO transivar_app, transivar_sauvegarde;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- Le service de sauvegarde ferme lui-même le journal en cours ; il ne lit aucune table.
GRANT EXECUTE ON FUNCTION pg_switch_wal() TO transivar_sauvegarde;
