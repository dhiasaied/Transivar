# Installer le serveur Transivar

> **Non testé.** Ces fichiers Docker ont été écrits sans Docker à disposition. Faites un essai sur
> un serveur de test avant toute utilisation réelle, restauration comprise.

## Prérequis

- Un serveur Linux avec Docker Engine et Docker Compose
- Un nom de domaine qui pointe vers ce serveur, par exemple `transivar.masociete.tn`
- Les ports 80 et 443 ouverts vers les postes
- Un second disque ou un partage réseau pour les sauvegardes, si possible sur une autre machine

## Première installation

Dans le dossier du projet, sur le serveur :

```bash
bash deploy/preparer.sh
echo "TRANSIVAR_DOMAINE=transivar.masociete.tn" > deploy/.env
echo "TRANSIVAR_SAUVEGARDES=/mnt/sauvegardes/transivar" >> deploy/.env
sudo install -d -o 10001 -m 700 /mnt/sauvegardes/transivar
docker compose -f deploy/docker-compose.yml up -d --build
```

Contrôler le résultat :

```bash
docker compose -f deploy/docker-compose.yml ps
curl https://transivar.masociete.tn/api/v1/systeme/etat
```

La réponse doit contenir `"base":"disponible"` et `"structure":"a_jour"`.

Créer ensuite le premier administrateur :

```bash
docker compose -f deploy/docker-compose.yml exec api transivar-administrateur
```

### Clé maîtresse et documents

`preparer.sh` crée `deploy/secrets/transivar_cle_maitresse`. Cette clé chiffre les documents et les
coordonnées bancaires. **Gardez-en une copie hors du serveur** : sans elle, ces données sont perdues.
Les fichiers sont dans le volume `documents`, à sauvegarder avec la base.

### Sauvegardes

Le service `sauvegardes` travaille seul :

| Quoi | Quand |
|---|---|
| Changements de la base et nouveaux documents | Toutes les 5 minutes |
| Copie complète | Chaque nuit à 2 h, et au premier démarrage |
| Essai de restauration dans une base à part, avec contrôle de l'audit et des documents | Après la première copie, puis chaque semaine |

En cas de panne du serveur, la perte normale est donc de 5 minutes au plus. Tout est chiffré avec la
clé maîtresse. Les copies de plus de 30 jours sont effacées, sauf les trois dernières. Les documents
ne sont jamais effacés du dossier de sauvegarde.

Réglages possibles dans `deploy/.env` : `TRANSIVAR_SAUVEGARDES_HEURE`, `TRANSIVAR_SAUVEGARDES_JOURS`.

À savoir :

- **Sans la clé maîtresse, les sauvegardes sont inutilisables.** Gardez-la ailleurs que sur le serveur
  et ailleurs que dans le dossier des sauvegardes.
- Le volume `travail` reçoit une copie **non chiffrée** de la base pendant la copie et l'essai, effacée
  ensuite. Prévoyez deux fois la taille de la base.
- Une copie sur le même disque que la base ne protège pas d'une panne de ce disque.
- Une personne ayant accès au serveur peut effacer les sauvegardes. Gardez aussi une copie du dossier
  hors ligne ou sur un stockage qui interdit l'effacement.

Copier ou contrôler sans attendre :

```bash
docker compose -f deploy/docker-compose.yml exec sauvegardes transivar-sauvegardes liste
docker compose -f deploy/docker-compose.yml exec sauvegardes transivar-sauvegardes verifier
```

### Surveiller le serveur

L'administrateur voit l'état du serveur dans **Supervision** ; le menu indique le nombre de points à
regarder. Aucun message n'est envoyé : pour être averti, faites lancer cette commande par votre outil
de surveillance. Elle sort en erreur dès qu'un point est « À traiter ».

```bash
docker compose -f deploy/docker-compose.yml exec api transivar-controler
```

L'adresse `/api/v1/systeme/pret` répond 204 quand l'API et la base fonctionnent, 503 sinon.

### Pays

`TRANSIVAR_PAYS` choisit les règles douanières appliquées (`TN` par défaut). Seules des règles de
départ pour la Tunisie sont fournies.

Le serveur vérifie toutes les 60 secondes si des échéances sont à recalculer. Pour changer ce délai,
ajouter `TRANSIVAR_ECHEANCES_INTERVALLE` (en secondes) à la partie `environment` de l'API dans
`docker-compose.yml`. La valeur 0 arrête ce contrôle : les échéances ne suivent alors plus la date.

### Lecture des documents et IA

Les langues de l'OCR (français, arabe, anglais) sont installées à la construction de l'image. Le
serveur a donc besoin d'Internet à ce moment-là. Les documents sont lus sur votre serveur, sans envoi.

L'IA est livrée **désactivée**. Pour l'utiliser :

1. Faites valider par un juriste l'envoi de documents à l'étranger (loi tunisienne 2004-63, INPDP).
   Anthropic conserve les données 30 jours pour Claude Opus 5.6.
2. Créez une clé sur https://platform.claude.com. L'usage est facturé par Anthropic.
3. Dans Transivar, compte administrateur, ouvrez **Lecture et IA > Modifier les réglages**. Collez la
   clé, confirmez l'autorisation, choisissez le modèle et le nombre de documents permis par mois.
4. Cliquez sur **Essayer la clé** : cet essai n'envoie aucun document.

Le serveur doit pouvoir joindre `api.anthropic.com` (port 443). La clé est chiffrée dans la base et
n'est plus jamais affichée. Chaque envoi et chaque changement de réglage figurent dans l'audit.

Le serveur cherche des documents à lire toutes les 5 secondes.
`TRANSIVAR_EXTRACTION_INTERVALLE` change ce délai ; la valeur 0 arrête la lecture.

### Travail hors ligne

Chaque poste garde une copie chiffrée des dossiers de son utilisateur, utilisable 7 jours sans
contact avec le serveur. `TRANSIVAR_HORS_LIGNE_JOURS`, dans la partie `environment` de l'API, change
cette durée. La valeur 0 interdit le travail hors ligne et vide les copies à leur prochaine connexion.

À savoir avant de choisir la durée :

- la clé de la copie est protégée par la session Windows : le fichier ne s'ouvre pas sur un autre poste ;
- hors ligne, seul le mot de passe est demandé, pas le code du second facteur ;
- un compte désactivé peut encore lire sa copie jusqu'à la fin du délai s'il ne se reconnecte pas ;
- les comptes bancaires n'y figurent jamais en entier.

## Certificat HTTPS

| Situation | Réglage dans `deploy/.env` |
|---|---|
| Réseau interne (par défaut) | Rien à ajouter. Caddy crée sa propre autorité de certification. |
| Serveur accessible depuis Internet | `TRANSIVAR_TLS=admin@masociete.tn` pour utiliser Let's Encrypt |

En réseau interne, installez le certificat racine sur chaque poste, dans « Autorités de
certification racines de confiance » de Windows. Pour l'extraire :

```bash
docker compose -f deploy/docker-compose.yml cp \
  proxy:/data/caddy/pki/authorities/local/root.crt transivar-racine.crt
```

## Installer les postes

L'installateur Windows, l'installation sans fenêtre et les mises à jour sont décrits dans
[POSTE.md](POSTE.md). La mise en route et le suivi sont dans [ADMINISTRATION.md](ADMINISTRATION.md).

## Mettre à jour

```bash
git pull
docker compose -f deploy/docker-compose.yml up -d --build
```

La structure de la base est mise à jour avant le démarrage de l'API.

### Puissance

L'API utilise quatre processus. Réglez ce nombre avec `TRANSIVAR_PROCESSUS` dans `deploy/.env`, sans
dépasser le nombre de cœurs du serveur. Les mesures à 50 utilisateurs sont dans [CHARGE.md](CHARGE.md).

## Restaurer

La commande reconstruit la base et les documents dans un dossier **vide**. Elle ne touche pas à
l'installation en place.

1. Arrêtez l'application, sans effacer aucun volume :

   ```bash
   docker compose -f deploy/docker-compose.yml stop api sauvegardes
   ```

2. Reconstruisez les données. `--instant` est facultatif : il ramène à une heure précise, par exemple
   juste avant une erreur. Sans lui, tout ce qui a été archivé est repris.

   ```bash
   docker compose -f deploy/docker-compose.yml run --rm sauvegardes \
     transivar-sauvegardes restaurer --vers /travail/retour --instant 2026-12-30T14:30
   ```

3. Arrêtez la base. Gardez une copie de l'ancien volume `donnees`, puis remplacez son contenu par
   celui de `retour/postgres`, et celui du volume `documents` par `retour/documents`. L'image
   `postgres:18` range la base dans `18/docker` et ses fichiers appartiennent à l'utilisateur 999 ;
   les documents appartiennent à l'utilisateur 10001.
4. Redémarrez avec `docker compose up -d`. PostgreSQL termine la reprise au premier démarrage, puis le
   service de sauvegarde fait aussitôt une nouvelle copie complète.
5. Dans Transivar, ouvrez **Supervision**, puis **Administration > Journal d'audit > Vérifier l'intégrité**.

Les postes gardent les saisies qu'ils n'ont pas encore envoyées. Après un retour en arrière, ce qui
avait été envoyé entre l'instant choisi et la panne doit être saisi de nouveau.

Si un journal manque ou est abîmé, la commande s'arrête et le dit. `--copie-seule` restaure alors la
copie de la nuit, sans la suite. `--copie NOM` choisit une copie plus ancienne.

## En cas de problème

Chaque erreur affiche un code de suivi. Pour la retrouver dans les journaux :

```bash
docker compose -f deploy/docker-compose.yml logs api | grep CODE_DE_SUIVI
```

| Message sur le poste | Action |
|---|---|
| Serveur injoignable | Vérifier le réseau, l'adresse et le certificat |
| Copie de ce poste absente ou trop ancienne | Se connecter une fois avec le serveur |
| Base de données indisponible | Contrôler le service `base` |
| Mise à jour de la base à terminer | Consulter les journaux du service `migration` |
| Versions incompatibles | Mettre à jour l'élément indiqué, poste ou serveur |
