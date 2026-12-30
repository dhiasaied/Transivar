# Guide de l'administrateur

Ce guide couvre la mise en route et le suivi courant. L'installation du serveur est décrite dans
[INSTALLATION.md](INSTALLATION.md), celle des postes dans [POSTE.md](POSTE.md), et l'utilisation dans
[GUIDE.md](GUIDE.md).

## Mise en route

Le premier administrateur se crée sur le serveur, une seule fois, avec `transivar-administrateur`.
Dans Transivar, faites ensuite dans l'ordre :

1. **Mon compte** : activez la double authentification.
2. **Agences** : créez chaque agence. Son code, par exemple `TUN`, commence tous ses numéros de
   dossiers et de factures.
3. **Utilisateurs** : créez un **second administrateur**. Si le seul administrateur perd son accès,
   personne ne peut le lui rendre dans l'application.
4. **Règles douanières** : faites vérifier par un déclarant les règles marquées « À vérifier », puis
   publiez votre version.
5. **Tarif douanier** : importez votre tarif. Aucun tarif officiel n'est fourni.
6. **Réglages de facturation** : remplissez-les avec votre comptable avant la première facture.
7. **Tarifs de conteneurs** et **Clients et partenaires** : saisissez-les ou importez un classeur.
8. **Utilisateurs** : créez les autres comptes.
9. **Supervision** : vérifiez que la copie complète, l'archivage continu et l'essai de restauration
   sont au vert.

## Comptes

- À la création, Transivar affiche un mot de passe provisoire **une seule fois**. L'utilisateur doit
  le changer à la première connexion (12 caractères au moins).
- **Mot de passe oublié ou téléphone perdu** : bouton **Nouveau mot de passe provisoire**. Il retire
  aussi la double authentification, que l'utilisateur devra réactiver, et ferme ses sessions.
- **Trop d'essais** : après cinq erreurs, le compte attend de une à quinze minutes.
- **Départ d'un collaborateur** : décochez **Compte actif**. Ses sessions se ferment. Un poste hors
  ligne garde sa copie lisible jusqu'à la fin du délai (7 jours sauf autre réglage) : récupérez-le.
- Donnez le rôle le plus limité qui suffit. Les droits de chaque rôle sont dans
  [GUIDE.md](GUIDE.md#rôles).

## Suivi

| Quand | À faire |
|---|---|
| Chaque jour | Ouvrir **Supervision** et traiter les points signalés |
| Chaque semaine | Vérifier que l'essai de restauration est récent et réussi |
| Chaque mois | **Journal d'audit > Vérifier l'intégrité** ; désactiver les comptes inutiles ; copier les sauvegardes hors ligne |
| Chaque année | Refaire une restauration complète sur un serveur de test ; revoir règles, taux et tarif |

Transivar n'envoie aucun message d'alerte.

## Mettre à jour Transivar

1. Lisez ce qui change et prévenez les utilisateurs.
2. **Supervision > Demander une copie**, et attendez qu'elle soit « Réussie ».
3. Mettez à jour le serveur : [INSTALLATION.md](INSTALLATION.md#mettre-à-jour).
4. Mettez à jour les postes : [POSTE.md](POSTE.md#mettre-à-jour).

## En cas d'incident

| Situation | Action |
|---|---|
| Les postes affichent « Serveur injoignable » | Les utilisateurs peuvent continuer hors ligne. Contrôlez le serveur, puis `docker compose ps` |
| Un message donne un code de suivi | Cherchez-le dans les journaux : [INSTALLATION.md](INSTALLATION.md#en-cas-de-problème) |
| Données effacées ou modifiées par erreur | Le **Journal d'audit** dit qui et quand. Restaurez à part, à l'instant d'avant, pour retrouver les valeurs |
| Serveur perdu ou chiffré par un pirate | N'utilisez plus la machine. Installez un nouveau serveur, puis suivez [Restaurer](INSTALLATION.md#restaurer) |
| Poste perdu ou volé | Désactivez le compte et donnez un nouveau mot de passe provisoire. La copie est chiffrée et liée à la session Windows |
| « Journal » signalé comme modifié | Gardez le serveur en l'état, comparez avec une sauvegarde et cherchez qui a accès à la base |

## À faire valider avant une utilisation réelle

- Les règles « À vérifier », par un déclarant en douane
- La TVA, le timbre, les débours et la retenue à la source, par un comptable
- La transmission des factures à El Fatoora, que Transivar ne fait pas
- La protection des données personnelles (loi tunisienne 2004-63, INPDP), par un juriste
- L'installation Docker et une restauration, sur un serveur de test
