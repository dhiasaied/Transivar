# Guide d'utilisation de Transivar

## Rôles

| Rôle | Peut modifier |
|---|---|
| Administrateur | Tout, y compris les utilisateurs, les agences et les règles douanières |
| Agent de transit | Partenaires, dossiers, transport, marchandises, documents, étapes, échéances, frais, tarifs de conteneurs |
| Déclarant | Marchandises, documents, étapes, échéances, déclarations, tarif douanier |
| Comptable | Frais, factures, avoirs et paiements ; consulte aussi les coordonnées bancaires |
| Consultation | Rien ; édite les rapports |

Chacun ne voit que les dossiers de ses agences. L'administrateur voit tout, et lui seul ouvre le
journal d'audit. La double authentification s'active dans **Mon compte**.

## Commencer

1. Ouvrez Transivar depuis le menu Démarrer. Si l'application demande l'**Adresse du serveur**, votre
   administrateur vous la donne.
2. Connectez-vous avec votre adresse électronique et le mot de passe provisoire reçu, puis choisissez
   le vôtre (12 caractères au moins).
3. Dans **Mon compte**, activez la double authentification.

| Vous êtes | Lisez d'abord |
|---|---|
| Agent de transit | Traiter une importation, Suivre les échéances, Travailler hors ligne |
| Déclarant | Vérifier les données lues, Ce que Transivar contrôle, Calcul des droits et taxes |
| Comptable | Facturer et encaisser, Tableau de bord et rapports |
| Consultation | Tableau de bord et rapports |
| Administrateur | Le guide de l'administrateur, fourni avec l'installation du serveur |

Mot de passe oublié : demandez un mot de passe provisoire à votre administrateur. Après cinq erreurs,
le compte attend de une à quinze minutes.

## Traiter une importation

1. **Clients et partenaires** : créer le client et le fournisseur, ou importer un classeur Excel.
2. **Dossiers > Nouveau dossier** : le numéro est attribué automatiquement.
3. **Marchandises** : saisir le code NGP, l'origine, la valeur et les poids. Les cases « contrôle
   technique », « autorisation » et « dangereuse » changent la liste des pièces attendues.
4. **Transport** : ajouter l'expédition et les conteneurs. Le numéro du conteneur est vérifié.
5. **Documents** : double-cliquer une pièce attendue pour déposer son fichier (PDF, JPEG, PNG, XLSX
   ou DOCX, 25 Mo au plus). Les fichiers sont chiffrés sur le serveur.
6. **Déclarations > Nouvelle déclaration** : choisir le régime, la date et le taux de change. Les
   marchandises sont copiées avec les taux du tarif.
7. **Calculer**, contrôler les montants, puis **Valider le calcul**.
8. **Changer le statut** à chaque avancée : déposée, liquidée, payée, bon à enlever, enlevée.
9. **Étapes** : marquer celles qui se font à la main. Les autres suivent les dates et les statuts.
10. **Changer le statut** du dossier pour le clôturer.

## Vérifier les données lues

Chaque fichier déposé est lu automatiquement. La colonne **Données lues** de l'onglet **Documents**
montre l'avancement, et l'écran **Données à vérifier** regroupe ce qui attend une décision.

**Aucune valeur lue n'entre dans un dossier sans votre choix.** Dans la fenêtre de vérification :

1. Comparez chaque valeur avec la page affichée à gauche.
2. Cliquez sur **Retenir**, corrigez la valeur, ou cliquez sur **Écarter**. Rien n'est choisi d'avance.
3. Pour un conteneur ou une marchandise, choisissez d'en ajouter un ou de compléter un existant.
4. Cliquez sur **Enregistrer mes choix**. Une partie commencée doit être terminée ; les autres peuvent
   attendre, ou être vérifiées par un collègue si votre rôle ne le permet pas.

La confiance est calculée par Transivar : valeur retrouvée dans le texte, format correct, qualité du
scan, accord avec les autres documents. Une confiance élevée ne remplace pas votre contrôle.

- **Relire le fichier** relance la lecture. Une nouvelle version du fichier est relue d'office.
- Si rien n'est trouvé, saisissez les données à la main, comme avant.
- Seules les 20 premières pages sont lues. Les écritures manuscrites le sont mal.
- Dans un scan en arabe, des lignes courtes et isolées peuvent être sautées.
- La vérification demande une connexion au serveur.

## Ce que Transivar contrôle

- Une déclaration se dépose seulement avec un calcul validé et à jour, un bureau et un numéro.
- Si une pièce obligatoire manque, le dépôt demande un motif. Il est inscrit dans le suivi du dossier.
- Un calcul devient périmé dès qu'une donnée utilisée change : il faut le relancer.
- Après le dépôt, la déclaration ne change plus.
- La clôture signale les étapes et les pièces restantes. Un motif permet de passer outre.
- Si deux personnes modifient la même fiche, la seconde est avertie et rien n'est écrasé.

## Suivre les échéances

L'écran **Échéances** montre ce qui est dépassé ou proche, du plus urgent au plus lointain. Le nombre
affiché dans le menu se met à jour toutes les cinq minutes. Double-cliquer une ligne ouvre le dossier.

Les échéances viennent de quatre sources :

- les délais des **Règles douanières**, comptés à partir d'une étape, d'un document ou d'une date ;
- la date limite de restitution des conteneurs ;
- la fin de validité des documents ;
- celles que vous ajoutez dans l'onglet **Échéances** du dossier.

Les trois premières se recalculent quand le dossier change, et disparaissent de la liste quand elles
sont faites. On peut seulement leur donner un responsable et une remarque. Après un changement de
tarif ou de règles, le recalcul des dossiers ouverts se fait en arrière-plan.

Les alertes s'affichent dans l'application. Aucun courriel n'est envoyé.

## Prévenir les retards

L'écran **Risques de retard** classe les dossiers ouverts, du score le plus haut au plus bas. Le menu
compte les risques élevés. Sélectionnez un dossier pour voir ses causes ; le même détail est dans
l'onglet **Résumé** du dossier.

Chaque cause affiche ses points, le fait constaté, l'action à faire et un lien vers l'onglet où agir.
Le score est la somme des points, limitée à 100 : moyen à partir de 25, élevé à partir de 50.

| Cause | Points |
|---|---|
| Pièce obligatoire absente avant le dépôt, trois au plus | 5 chacune, 10 si l'arrivée ou le départ est à 14 jours ou moins |
| Aucune déclaration déposée | 15 si l'arrivée ou le départ est à 7 jours ou moins, 30 après cette date |
| Déclaration en litige | 40 |
| Couloir de contrôle, jusqu'au bon à enlever | 10 en orange, 25 en rouge |
| Contrôle technique non terminé | 20 |
| Franchise de conteneur | 20 si elle se termine bientôt, 35 si elle est dépassée |
| Délai réglementaire ou validité d'un document | 10 s'il se termine bientôt, 20 s'il est dépassé |
| Déclaration bloquée dans le même état plus longtemps que d'habitude | 15 |

La durée habituelle est la médiane des douze derniers mois, toutes agences confondues. Elle sert
seulement à partir de cinq passages connus dans cet état.

Le score change dès que le dossier change, et chaque jour quand les dates approchent. Il aide à choisir
quoi traiter d'abord : ce n'est pas une prévision, et l'IA n'y participe pas. Les échéances saisies à la
main n'ajoutent pas de points.

## Travailler hors ligne

Après une première connexion, Transivar garde sur le poste une copie chiffrée des dossiers et des
partenaires auxquels vous avez accès. Si le serveur ne répond plus, un bandeau l'indique et vous
continuez sur cette copie.

| Possible hors ligne | Connexion nécessaire |
|---|---|
| Consulter les dossiers, leur risque, leur liste de documents et les partenaires | Tableau de bord, listes générales d'échéances et de risques, rapports, frais, factures et paiements |
| Créer ou modifier un dossier, un partenaire, une marchandise, une expédition ou un conteneur | Changer un statut, supprimer |
| Ajouter une note ou un document | Ouvrir un fichier déjà envoyé au serveur, déclarations, étapes, calcul et validation des droits |
| | Coordonnées bancaires, utilisateurs, règles et tarifs |

Un dossier créé hors ligne porte un numéro provisoire, par exemple « Provisoire-015EF0 ». Le bandeau
donne le numéro définitif après l'envoi.

Au retour du serveur, vos saisies partent seules. Si vous aviez ouvert l'application hors ligne, elle
vous demande d'abord votre mot de passe. L'écran **Synchronisation** montre ce qui n'est pas encore
enregistré sur le serveur :

- **À envoyer** : partira dès que possible.
- **Conflit à régler** : quelqu'un a changé la même information. **Régler le conflit** montre les deux
  valeurs, et vous choisissez laquelle garder. Des champs différents sont réunis automatiquement.
- **Refusée** : le serveur n'accepte pas la saisie, par exemple parce que le dossier est clôturé. Le
  motif est affiché. Vous pouvez réessayer ou abandonner la saisie.
- **Attend une autre saisie** : dépend d'une saisie refusée ou en conflit.

La copie s'utilise 7 jours sans contact avec le serveur, sauf autre réglage. Les saisies en attente ne
sont pas effacées passé ce délai : elles partent à la connexion suivante.

## Frais de conteneurs

Dans **Tarifs de conteneurs**, enregistrer pour chaque transporteur la franchise et le prix par jour,
en une à trois tranches. Transivar en déduit la date de restitution et estime les frais dus. La
franchise saisie sur un conteneur remplace celle du tarif. Sans tarif, aucun montant n'est affiché.

> Ces montants sont des estimations : seule la facture du transporteur fait foi.

## Facturer et encaisser

> **Transivar ne transmet pas les factures à El Fatoora**, la plateforme de Tunisie TradeNet. D'après
> la presse et une circulaire de cabinet, la facturation électronique s'étend aux prestations de
> services depuis le 1er janvier 2026, avec une amende par facture papier. Voyez avec votre comptable
> comment transmettre vos factures. Faites aussi valider les taux de TVA, le timbre, les débours sans
> TVA et la retenue à la source : aucun de ces points n'a été vérifié dans un texte officiel.

**Une seule fois**, l'administrateur remplit les **Réglages de facturation** : société, matricule fiscal,
RIB, timbre, TVA proposée et délai de paiement.

1. Dans l'onglet **Facturation** du dossier, cliquer sur **Ajouter un frais**. Un **débours** est une
   somme avancée pour le client, refacturée à l'identique et sans TVA. Les **honoraires** portent la TVA.
2. **Facturer…** : cocher les frais, contrôler le total, puis **Émettre la facture**. Le client doit
   avoir une adresse, une ville et, s'il est tunisien et assujetti, un matricule fiscal.
3. Double-cliquer la facture pour l'enregistrer en **PDF**, saisir un paiement ou faire un avoir.

- Le numéro est attribué à l'émission. Chaque agence a sa suite, qui repart à 1 chaque année :
  `TUN-FAC-2026-00001` pour une facture, `TUN-AVO-2026-00001` pour un avoir.
- **Une facture émise ne change plus**, même si la fiche du client change. Elle se corrige par un avoir,
  pour tout ou partie de chaque ligne. Un frais repris en entier peut être facturé de nouveau.
- Un paiement concerne une facture. Il peut être partiel, mais ne dépasse pas le reste dû. La retenue
  à la source se saisit comme un paiement, avec le numéro du certificat.
- Un paiement saisi par erreur s'annule avec un motif et reste visible.
- Si un avoir dépasse ce qui reste dû, la facture passe **À rembourser**.
- Des frais peuvent être ajoutés et facturés après la clôture du dossier. La clôture signale ceux qui
  restent à facturer.

L'écran **Factures** réunit celles de vos agences. Pour le comptable et l'administrateur, le menu compte
les factures en retard. Tous les montants sont en dinars.

## Tableau de bord et rapports

Le **Tableau de bord** s'ouvre à la connexion. Il porte sur vos agences, ou sur une seule au choix.
Cliquer un chiffre ouvre l'écran correspondant.

| Rapport | Où | Format |
|---|---|---|
| Dossiers, Échéances, Droits et taxes, Conteneurs et surestaries, Factures et avoirs, Paiements, Créances clients | **Rapports** | PDF ou Excel |
| Fiche d'un dossier | Bouton **Fiche PDF** du dossier | PDF |
| Détail des droits d'une déclaration | Onglet **Déclarations** | PDF |
| Facture ou avoir | Fenêtre de la facture | PDF |

Un rapport est limité à 2 000 lignes en PDF et 20 000 en Excel. Au-delà, il est refusé plutôt que
rendu incomplet : réduisez la période, ou choisissez une agence ou un client. Chaque édition est
inscrite au journal d'audit. Les noms en arabe ne s'affichent pas correctement dans les PDF ; ils
sont corrects dans Excel.

## Calcul des droits et taxes

La valeur en douane est la valeur des articles convertie en dinars, plus le fret, l'assurance et les
autres frais répartis selon la valeur. Les taxes suivent les formules de l'écran **Règles
douanières**, dans l'ordre affiché, avec un arrondi au millime. L'exportation et les régimes
suspensifs ne donnent aucun droit.

> **À faire vérifier avant toute utilisation réelle.** Les règles marquées « À vérifier » n'ont pas
> été confirmées par un texte officiel récent : FODEC, majoration de TVA, redevance de prestations
> douanières, avance sur impôt, délai de présentation à la banque et plusieurs
> documents. Le résultat est une estimation ; seule la
> liquidation de la douane fait foi.

Le tarif officiel n'est pas fourni. Il s'importe par classeur dans **Tarif douanier** ; un code
précis l'emporte sur un code plus court, et le taux d'un pays sur le taux général.

## Changer les règles

Une version publiée ne change plus. L'administrateur clique sur **Nouvelle version**, modifie le
brouillon, puis le publie. Un calcul utilise la version en vigueur à la date de référence de la
déclaration. Les pièces et les étapes d'un dossier suivent la version en vigueur aujourd'hui.

## Surveiller le serveur

L'écran **Supervision** est réservé à l'administrateur. Le nombre affiché dans le menu est celui des
points à regarder : copie de la base, archivage continu, essai de restauration, place sur les disques,
base de données, réponses du serveur, lecture des documents, calcul des échéances. Chaque point en
défaut est suivi de ce qu'il faut faire.

**Demander une copie** lance une sauvegarde complète sans attendre la nuit, par exemple avant une mise
à jour. Le service de sauvegarde la commence dans les cinq minutes.

Transivar n'envoie pas de message en cas de problème : ouvrez cet écran chaque jour, ou faites
surveiller la commande `transivar-controler`. La restauration est décrite dans
[INSTALLATION.md](INSTALLATION.md#restaurer).
