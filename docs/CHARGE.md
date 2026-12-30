# Test de charge

Mesure du 30 décembre 2026 avec `outils/charge.py` : 50 utilisateurs en même temps, sur une base
remplie avec un an d'activité (24 000 dossiers, dont 2 400 en cours).

## Résultat

Quatre processus de l'API, comme en production, pendant une minute :

| Action | Demandes | Médiane | 95 % sous | 99 % sous | Erreurs |
|---|---:|---:|---:|---:|---:|
| Ouverture d'un dossier (par lecture, 8 à la fois) | 2 872 | 52 ms | 231 ms | 407 ms | 0 |
| Liste des dossiers | 359 | 57 ms | 216 ms | 622 ms | 0 |
| Recherche de dossier | 215 | 56 ms | 220 ms | 467 ms | 0 |
| Tableau de bord | 159 | 268 ms | 952 ms | 1 192 ms | 0 |
| Création de dossier | 84 | 172 ms | 582 ms | 948 ms | 0 |
| Ajout d'une marchandise | 84 | 160 ms | 626 ms | 1 146 ms | 0 |
| Liste des échéances | 85 | 87 ms | 300 ms | 758 ms | 0 |
| Liste des risques | 85 | 59 ms | 184 ms | 359 ms | 0 |
| Synchronisation d'un poste | 46 | 328 ms | 1 381 ms | 1 513 ms | 0 |
| Connexion | 50 | 2 760 ms | 4 507 ms | 4 660 ms | 0 |
| Premier lot de la copie d'un poste | 50 | 1 669 ms | 3 397 ms | 3 492 ms | 0 |
| **Ensemble** (avec contrôles et compteurs) | **4 691** | **58 ms** | **375 ms** | **2 118 ms** | **0** |

Soit 74 demandes par seconde. Les connexions sont lentes parce que les 50 personnes arrivent dans les
cinq mêmes secondes et que la vérification d'un mot de passe est volontairement coûteuse.

## Ce que la mesure a corrigé

| Essai | Demandes | Médiane | 95 % sous | Erreurs |
|---|---:|---:|---:|---:|
| Un processus, avant correction | 1 599 | 846 ms | 5 895 ms | 301 |
| Deux processus, règles lues une fois | 2 809 | 388 ms | 2 142 ms | 1 |
| Quatre processus, attente portée à 10 s | 4 691 | 58 ms | 375 ms | 0 |

- L'API fonctionnait avec un seul processus, donc sur un seul cœur. Docker en lance maintenant quatre
  (`TRANSIVAR_PROCESSUS` dans `deploy/.env`).
- Les règles douanières étaient relues jusqu'à 76 fois par demande. Elles le sont une fois.
- Une rafale attend une connexion à la base 10 secondes au lieu de 5.

Les trois essais n'ont pas eu lieu dans des conditions identiques : la charge des autres programmes de
la machine variait. L'écart entre eux est donc indicatif.

## Conditions et limites

- Tout tournait sur le même ordinateur portable (Core i7-10750H, 8 Go de mémoire, souvent moins de
  1 Go libre) : base, API, 50 utilisateurs simulés et un autre calcul lourd sans rapport. Un vrai
  serveur devrait faire mieux, mais cela reste à mesurer.
- Le réseau, le proxy HTTPS et Docker ne sont pas dans la mesure.
- Une personne fait un geste toutes les 1 à 4 secondes, ce qui est plus soutenu qu'un usage normal.
- Les dossiers simulés n'ont ni document, ni déclaration, ni facture. La lecture des documents (OCR)
  et les rapports ne sont pas mesurés.
- Une minute ne montre pas une dérive lente, par exemple de la mémoire.
- Seul le premier lot de 25 dossiers de la copie d'un poste est mesuré. Le jour du déploiement,
  installez les postes par groupes.

## Refaire la mesure

PostgreSQL doit être démarré. La base de développement n'est pas touchée : une base à part est créée,
puis effacée.

```powershell
uv run python outils/charge.py --serveurs 4
```

La commande sort en erreur si une demande échoue.
