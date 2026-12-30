# Transivar : proposition d'architecture, modèle de données et plan

Version du 29 décembre 2026, validée. Modules 0 à 12 réalisés ; Docker reste à tester.

## 1. Cadre retenu

| Sujet | Décision |
|---|---|
| Premier pays | Tunisie, montants en TND à 3 décimales |
| Volume | Plus de 50 utilisateurs ou plus de 2 000 dossiers par mois, plusieurs agences |
| IA | OCR sur le serveur, puis analyse par l'API Claude, fournisseur modifiable |
| Douane | Saisie manuelle du numéro, du couloir et du statut après dépôt sur TTN/SINDA |

## 2. Architecture

```text
Poste Windows                                Serveur (Docker Compose)
+-----------------------------+   HTTPS     +--------------------------------------+
| Interface PySide6           | ----------> | Proxy TLS (Caddy)                    |
| Services applicatifs        |             |   -> API FastAPI (plusieurs copies)  |
| Moteur de synchronisation   | <---------- |        -> PostgreSQL                 |
| SQLite chiffré (cache,      |             |        -> stockage des documents     |
|   file d'opérations)        |             | Workers : OCR, IA, alertes, rapports |
+-----------------------------+             | Sauvegardes planifiées               |
                                            +--------------------------------------+
```

### Choix techniques

| Élément | Choix | Raison |
|---|---|---|
| API | FastAPI, SQLAlchemy 2, Alembic, Pydantic 2 | Contrats typés, migrations versionnées |
| File de tâches | Table PostgreSQL lue avec `SKIP LOCKED` | Suffit à ce volume, évite un serveur Redis à exploiter |
| Documents | Volume chiffré, ou stockage compatible S3 | S3 devient utile dès qu'il y a plusieurs serveurs |
| OCR | Texte natif du PDF s'il existe, sinon Tesseract (français, arabe, anglais) | Plus rapide et plus fiable qu'un OCR systématique |
| Rapports | ReportLab (PDF), openpyxl (Excel) | Aucune dépendance à Office |
| Interface | PySide6, tableaux paginés côté serveur | L'interface reste fluide avec beaucoup de dossiers |
| Tests | pytest, pytest-qt, PostgreSQL réel | Les verrous et contraintes ne se testent pas sur SQLite |

### Organisation du code

```text
transivar/
  shared/    schémas Pydantic, énumérations, calculs purs communs
  server/    API, modules métier, migrations, workers, tests
  desktop/   interface, cache local, synchronisation, tests
  rules/tn/  règles tunisiennes versionnées
  deploy/    Docker Compose, proxy, sauvegarde et restauration
  docs/      installation, administration, guide utilisateur
```

Chaque module métier du serveur suit le même découpage : routes, service, dépôt de données, modèles. Un module n'accède pas aux tables d'un autre, il passe par son service.

## 3. Travail hors ligne

1. Chaque enregistrement synchronisé a un UUID créé sur le poste, un numéro de version et une marque de suppression.
2. Hors ligne, chaque modification entre dans une file locale avec la version de départ et une clé qui empêche un double envoi.
3. À la reconnexion, le poste envoie sa file, puis reçoit les changements depuis son dernier repère.
4. Deux personnes ont modifié des champs différents : fusion automatique, tracée dans l'audit.
5. Elles ont modifié le même champ : un conflit est créé et un écran montre les deux valeurs. Rien n'est écrasé en silence.

**Possible hors ligne** : consulter les dossiers récents, créer ou modifier un dossier, un tiers, une marchandise ou un conteneur, ajouter un document.

**Connexion obligatoire** : numéroter une facture, valider des droits ou des données extraites, gérer les utilisateurs et les règles. Ces actions exigent un état unique et certain.

Un dossier créé hors ligne porte une référence provisoire ; le serveur donne le numéro définitif.

## 4. Documents, OCR et IA

```text
Dépôt -> contrôle du fichier -> OCR -> classement -> extraction
      -> contrôles -> PROPOSITION -> vérification humaine -> enregistrement
```

- Les données extraites vont dans une table de propositions. Seule la validation d'un utilisateur autorisé les copie dans le dossier. Une contrainte de base de données l'impose, pas seulement l'écran.
- **Le score de confiance est calculé par Transivar**, pas demandé au modèle, dont l'auto-évaluation n'est pas fiable. Il combine la qualité de l'OCR, la présence de la valeur dans le texte, les contrôles de format (chiffre-clé des conteneurs, dates, totaux) et l'accord entre documents.
- Le texte d'un document est traité comme une donnée : une phrase du type « ignorez les consignes » dans une facture ne peut déclencher aucune action.
- Sans clé, sans réseau ou en cas d'échec : classement par règles locales et saisie manuelle.

### Modèle et coût

Modèle proposé : `claude-opus-5-6`, à 4 $ par million de jetons en entrée et 20 $ en sortie. Anthropic impose une conservation des données de 30 jours pour ce modèle.

Estimation avec 2 000 dossiers par mois, 6 documents par dossier, 6 000 jetons en entrée et 1 500 en sortie par document : environ 0,054 $ par document, soit **650 $ par mois**. Avec les mêmes hypothèses, `claude-haiku-5-5` (0,10 $ / 0,50 $) coûterait environ 16 $ par mois. Le choix se fera en mesurant les deux sur vos documents.

### Point juridique à traiter

La loi tunisienne de 2004 soumet à autorisation le transfert de données personnelles à l'étranger, et une réforme était en examen au Parlement en 2026. L'envoi de documents à une API étrangère est donc concerné. Transivar livrera l'IA externe **désactivée** ; un administrateur l'activera, et l'action sera auditée. Faites confirmer vos obligations par un juriste ou l'INPDP.

## 5. Règles douanières tunisiennes

Les règles sont des données versionnées avec dates d'effet, modifiables par un administrateur. Un ancien dossier garde les règles de sa date de déclaration. Les formules passent par un évaluateur limité, jamais par du code Python libre.

### Déroulement d'un dossier d'importation

Ouverture → domiciliation du titre → contrôle technique si exigé → arrivée → déclaration en détail (DDM) → couloir vert, orange ou rouge → paiement → bon à enlever (BAE) → bon à délivrer et bon de sortie → enlèvement → retour du conteneur vide → apurement → clôture.

### Échéances proposées

| Échéance | Valeur initiale | Origine |
|---|---|---|
| Validité de la facture domiciliée | 6 mois | Manuel des procédures |
| Validité de l'autorisation d'importation | 12 mois | Manuel des procédures |
| Régularisation d'une demande d'enlèvement (DAE) | 8 jours | Manuel des procédures |
| Présentation à la banque après imputation douanière | 1 mois | Manuel des procédures |
| Surestaries et détention | Franchise et tranches par transporteur | Vos contrats |

### Droits et taxes, valeurs à faire vérifier

| Élément | Valeur initiale | État |
|---|---|---|
| Droit de douane | Par code NGP, origine et accord | À saisir ou importer |
| Droit de consommation | Par produit | À saisir ou importer |
| TVA | 19 %, 13 % ou 7 % | Taux confirmés par PwC, novembre 2026 |
| Majoration de TVA, importateur non assujetti | 25 % | Sources anciennes |
| FODEC | 1 % sur les produits concernés | Sources anciennes |
| Redevance de prestations douanières | 3 % des droits et taxes, minimum 10 TND | Source secondaire, minimum par article à confirmer |
| Avance sur impôt | 10 % sur certains biens de consommation | Sources anciennes |

Je n'ai pas trouvé de texte officiel de 2026 pour les quatre dernières lignes. Elles porteront la mention « à vérifier » dans l'application jusqu'à validation par votre déclarant. Le tarif NGP complet n'est pas fourni ; un import Excel est prévu.

## 6. Modèle de données

Colonnes communes : `id` (UUID), `agence_id`, `version`, `cree_le`, `modifie_le`, `supprime_le`.

| Domaine | Tables | Contenu principal |
|---|---|---|
| Accès | `utilisateur`, `role`, `permission`, `session`, `agence` | Compte, rôle, agences autorisées, jetons |
| Tiers | `tiers`, `tiers_role`, `contact`, `adresse` | Un tiers peut être client, fournisseur et transporteur |
| Dossier | `dossier`, `dossier_evenement` | Numéro, sens, régime, client, fournisseur, incoterm, devise, statut |
| Marchandise | `marchandise` | Code NGP, origine, quantité, poids, valeur |
| Transport | `expedition`, `conteneur`, `conteneur_mouvement` | Mode, navire/vol/camion, titre, dates, numéro ISO |
| Douane | `declaration`, `declaration_ligne`, `declaration_historique` | Numéro DDM, bureau, couloir, statut, dates |
| Liquidation | `calcul_droits`, `calcul_ligne` | Base, taux, montant, règle appliquée, validation |
| Finance | `frais`, `facture`, `facture_ligne`, `paiement` | Débours, honoraires, TVA, soldes |
| Documents | `document`, `document_version` | Type, empreinte SHA-256, clé de stockage |
| Extraction | `analyse_document`, `champ_propose` | Moteur, valeur, score, décision, validateur |
| Échéances | `echeance`, `alerte`, `tarif_transporteur` | Date limite, gravité, responsable, tranches |
| Risque | `evaluation_risque`, `facteur_risque` | Score, cause, poids, action recommandée |
| Règles | `pays`, `jeu_regles`, `regle_taxe`, `exigence_document`, `etape_modele` | Version, dates d'effet, conditions |
| Technique | `audit`, `tache`, `operation_sync`, `changement`, `parametre` | Traçabilité, file de tâches, synchronisation |

Relations principales :

```text
tiers 1--n dossier 1--n marchandise n--n conteneur
dossier 1--n expedition 1--n conteneur
dossier 1--n declaration 1--n declaration_ligne n--1 marchandise
declaration 1--n calcul_droits 1--n calcul_ligne n--1 regle_taxe
dossier 1--n document 1--n analyse_document 1--n champ_propose
dossier 1--n echeance, alerte, frais, facture, evaluation_risque
```

Les montants sont des décimaux exacts. Une facture émise ne se modifie plus : la correction passe par un avoir.

## 7. Risque de retard

Le score vient de règles lisibles : pièce manquante, arrivée proche sans déclaration, couloir rouge, contrôle technique en attente, franchise bientôt dépassée, étape plus longue que d'habitude. Chaque facteur affiche son poids, sa cause et l'action conseillée. L'IA peut reformuler l'explication, elle ne décide pas du score.

## 8. Rôles

| Action | Administrateur | Agent de transit | Déclarant | Comptable | Consultation |
|---|:-:|:-:|:-:|:-:|:-:|
| Utilisateurs, règles, paramètres | oui | | | | |
| Tiers et dossiers : modifier | oui | oui | | | |
| Marchandises et codes NGP | oui | oui | oui | | |
| Documents : ajouter et valider l'extraction | oui | oui | oui | | |
| Déclarations et droits : modifier et valider | oui | | oui | | |
| Frais : saisir | oui | oui | | oui | |
| Factures et paiements | oui | | | oui | |
| Lecture et rapports | oui | oui | oui | oui | oui |
| Journal d'audit | oui | | | | |

Les permissions sont vérifiées par l'API, agence par agence. L'interface ne fait que masquer ce qui est interdit.

## 9. Sécurité et exploitation

- **Connexion** : mots de passe Argon2id, jeton d'accès court, jeton de renouvellement à usage unique, blocage progressif, double authentification disponible.
- **Chiffrement** : TLS en transit, AES-256-GCM pour les documents et les champs sensibles (matricule fiscal, coordonnées bancaires, clés API). Clé maîtresse hors de la base.
- **Poste** : base SQLite chiffrée, clé protégée par Windows. SQLCipher est disponible pour Python 3.13 sous Windows (paquet `sqlcipher3`, vérifié au module 7).
- **Audit** : ajout seul, avant/après, auteur, poste, date. Chaque ligne est liée à la précédente par une empreinte, ce qui rend une altération détectable.
- **Sauvegardes** : copie chiffrée chaque nuit, archivage continu de PostgreSQL, script de restauration testé.
- **Erreurs** : message clair en français avec un code de suivi, détail technique uniquement dans les journaux, sans données sensibles.

## 10. Plan de développement

Chaque module se termine par du code complet, ses tests, ses données de démonstration et sa documentation.

### MVP

| N° | Module | Terminé quand |
|---|---|---|
| 0 | Socle : projet, base, migrations, Docker, fenêtre principale | L'interface affiche l'état du serveur |
| 1 | Connexion, rôles, agences, audit | Chaque rôle est testé, refus compris |
| 2 | Clients, fournisseurs, transporteurs | Recherche, filtres, import Excel |
| 3 | Dossiers, marchandises, expéditions, conteneurs | Un dossier import et un export se créent de bout en bout |
| 4 | Documents et pièces manquantes, par règles | La liste exigée varie selon dossier, marchandise et transport |
| 5 | Déclarations, étapes, droits et taxes | Un calcul détaillé est validé et historisé |
| 6 | Échéances, alertes, tableau de bord, rapports | Alertes de surestaries, export PDF et Excel |

**Avancement au 30 décembre 2026** : modules 0 à 12 réalisés. Les modules 0 à 6 forment le MVP. Écarts avec cette proposition :

- Les droits de chaque rôle sont fixés dans le code partagé, sans tables `role` et `permission`.
- Un jeu de règles est un document versionné unique (`jeu_regles.contenu`), au lieu des tables `regle_taxe`, `exigence_document` et `etape_modele`. Une version publiée ne peut ainsi pas changer en partie.
- Un tiers a un seul contact et une seule adresse, enregistrés dans sa fiche.
- Le détail d'un calcul est enregistré avec lui, sans table `calcul_ligne`.
- Les documents sont chiffrés dans un dossier du serveur. Le stockage S3 est reporté.
- Les échéances se calculent dans la transaction qui modifie le dossier. Un fil du serveur reprend les autres cas (nouveau jour, nouvelles règles, nouveau tarif), sans table `tache` ni programme séparé.
- Les alertes sont affichées dans l'application, sans courriel.
- Un conflit reste dans la file du poste qui l'a causé jusqu'au choix de l'utilisateur, sans table `conflit_sync`. La fusion ou le choix est inscrit dans l'audit du serveur.
- La table `changement` donne à chaque modification un repère croissant, qui sert à envoyer aux postes les seules nouveautés.
- Hors ligne, la connexion vérifie le mot de passe mais pas le second facteur, et la copie s'utilise 7 jours au plus.
- L'OCR est inclus dans le serveur par le paquet `tesserocr`, sans programme Tesseract à installer. Chaque fichier est lu dans un processus séparé, sans accès aux secrets.
- Trois protections dans la base gardent les propositions : une décision exige un validateur, une valeur décidée ne change plus, et la session de lecture automatique ne peut écrire dans aucun dossier. Cette dernière vaut pour les transactions du programme de lecture, qui se déclare comme tel ; elle ne protège pas d'un programme malveillant ayant le mot de passe de la base.
- Si Claude refuse un document, le service essaie de lui-même un autre modèle (option de repli d'Anthropic), sauf avec Haiku. Ensuite, les règles locales prennent la suite.
- L'IA a été testée avec un faux service local. L'API réelle n'a pas encore été appelée, et les modèles n'ont pas été comparés sur de vrais documents.
- Le score de risque compte aussi les litiges et les délais réglementaires. Ses points sont fixés dans le code partagé (`risques.py`) et affichés à l'utilisateur ; un administrateur ne peut pas les changer à l'écran. Ce barème est une proposition, à ajuster avec de vrais dossiers.
- Seule la dernière évaluation d'un dossier est gardée, sans historique du score. La base refuse un facteur sans cause ou sans action.
- La reformulation de l'explication par l'IA n'est pas faite : les phrases viennent des règles et rien n'est envoyé à l'extérieur.
- Les factures n'ont pas d'état brouillon : les frais du dossier en tiennent lieu, et le numéro est pris à l'émission. Une table `reglage_facturation` garde les mentions de la société.
- Les numéros se suivent par agence et par année. Un compteur verrouillé les attribue, et la base refuse un doublon, un trou, une date en arrière, une modification et une suppression.
- Un paiement porte sur une seule facture, en dinars. Il n'y a ni acompte avant facture, ni règlement groupé.
- La sauvegarde copie PostgreSQL lui-même et son journal, ce qui permet de revenir à un instant précis. Un essai de restauration complet a lieu chaque semaine, dans un serveur à part.
- La supervision est un écran de l'application et une commande, sans outil externe ni envoi de message.
- Le service de sauvegarde dans Docker est écrit mais n'a pas été essayé. Le même code est testé sous Windows.
- Un débours est refacturé sans TVA. Ce traitement, les taux, le timbre et la retenue à la source restent à vérifier par un comptable.
- Les factures ne sont pas transmises à El Fatoora (voir les sources) : ce raccordement reste à décider.
- L'installateur a été essayé sur ce poste de développement, dans un environnement sans Python. **Il reste à l'essayer sur un poste vierge**, critère prévu pour ce module, et l'installation pour tous les utilisateurs n'a pas été essayée.
- L'installateur n'est pas signé : il faut un certificat au nom de la société.

### Après le MVP

| N° | Module | Terminé quand |
|---|---|---|
| 7 | Hors ligne et conflits | Coupure, reprise et conflit passent en test automatique |
| 8 | OCR et IA | Aucune donnée extraite n'est enregistrée sans validation |
| 9 | Risques de retard | Chaque score montre causes et actions |
| 10 | Factures, paiements, avoirs | Numérotation continue sous accès simultanés |
| 11 | Sauvegardes, supervision, test de charge | Restauration réussie, charge de 50 utilisateurs mesurée |
| 12 | Installateur Windows et guides | Installation sur un poste vierge |

Le hors-ligne arrive au module 7, mais UUID, versions et suppressions marquées existent dès le module 0. On évite ainsi une refonte.

## 11. Contraintes de cette machine

Docker, WSL, PostgreSQL et Tesseract ne sont pas installés, et la mémoire est de 7,8 Go. Le développement et les tests peuvent se faire avec un PostgreSQL portable. Les fichiers Docker seront écrits dès le module 0, mais **resteront non testés** tant que Docker Desktop n'est pas installé ici ou qu'un serveur n'est pas disponible.

## 12. Hors périmètre initial

Connexion directe à TTN ou SINDA, tarif NGP complet, comptabilité générale, application mobile, règles d'un second pays. Un point d'extension est prévu pour les connecteurs douaniers et les pays.

## Sources

- [Manuel des procédures à l'importation](https://www.ccicentre.org.tn/wp-content/uploads/2025/07/Manuel-des-procedures-a-limportation.pdf) : documents, couloirs, délais
- [PwC, Tunisia, Other taxes](https://taxsummaries.pwc.com/tunisia/corporate/other-taxes) : droits de douane et TVA
- [Sellami Transit, calcul des droits de douane](https://sellami-transit.com/comment-sont-calcules-les-droits-de-douane-en-tunisie/) et [Profiscal](http://www.profiscal.com/impot_en_tunisie/digest.pdf) : résultats de recherche sur les redevances et avances, pages non relues en entier
- [Business News, audition à l'ARP](https://businessnews.com.tn/2026/02/18/arp-audition-autour-du-projet-de-loi-sur-la-protection-des-donnees-personnelles/1388983/) : réforme des données personnelles
- [Business News, facture électronique au 1er janvier 2026](https://businessnews.com.tn/2025/12/30/facture-electronique-ce-qui-va-reellement-changer-a-partir-du-1er-janvier-2026/1380856/), [KPMG, circulaire de février 2026](https://assets.kpmg.com/content/dam/kpmgsites/tn/pdf/circulaires-fiscales/Circulaire%20fiscale%20f%C3%A9vrier%202026%20final.pdf.coredownload.inline.pdf) et [Business News, amendes](https://businessnews.com.tn/2026/01/08/facture-electronique-en-tunisie-prison-et-lourdes-amendes-les-details/1381917/) : facturation électronique et numérotation, sans lecture du texte officiel
- [Tarifs de l'API Claude](https://platform.claude.com/docs/en/about-claude/pricing)
