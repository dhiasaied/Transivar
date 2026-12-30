# Installer Transivar sur les postes

## Prérequis

- Windows 10 (version 1809 ou plus récente) ou Windows 11, 64 bits
- Le serveur installé et joignable : voir [INSTALLATION.md](INSTALLATION.md)
- En réseau interne, le certificat racine du serveur dans les « Autorités de certification racines de
  confiance » du poste : voir [Certificat HTTPS](INSTALLATION.md#certificat-https)

Python et PostgreSQL ne sont pas nécessaires sur les postes.

## Installer à la main

1. Lancez `Transivar-0.1.0-installation.exe`.
2. Choisissez l'installation **pour tous les utilisateurs** (conseillée, demande un administrateur) ou
   **pour vous seulement**.
3. Saisissez l'adresse du serveur, par exemple `https://transivar.masociete.tn`. Elle doit commencer
   par `https://`.
4. Ouvrez Transivar depuis le menu Démarrer. Le guide d'utilisation y est aussi.

> **L'installateur n'est pas signé.** Windows peut afficher « Windows a protégé votre ordinateur ».
> Pour éviter ce message, faites signer les fichiers : voir [Préparer l'installateur](#préparer-linstallateur).

## Installer sur beaucoup de postes

L'installation se fait sans aucune fenêtre, par exemple avec Intune ou un script d'ouverture de
session lancé par un administrateur :

```powershell
.\Transivar-0.1.0-installation.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /ALLUSERS /SERVEUR=https://transivar.masociete.tn
```

| Option | Effet |
|---|---|
| `/ALLUSERS` | Installe dans `C:\Program Files\Transivar` ; droits d'administrateur nécessaires |
| `/CURRENTUSER` | Installe pour l'utilisateur seul, sans droits d'administrateur |
| `/SERVEUR=…` | Enregistre l'adresse du serveur |
| `/TASKS=bureau` | Ajoute une icône sur le bureau |
| `/LOG=fichier.txt` | Écrit le détail de l'installation |

Le code de sortie est 0 si tout s'est bien passé.

Le jour du déploiement, procédez par groupes : chaque poste télécharge sa copie des dossiers à la
première connexion.

## Contrôler un poste

Cette commande vérifie l'interface, la copie chiffrée, les certificats et le contact avec le serveur :

```powershell
Start-Process -Wait "C:\Program Files\Transivar\Transivar.exe" "--controle `"$env:TEMP\transivar.txt`""
Get-Content -Encoding UTF8 "$env:TEMP\transivar.txt"
```

« DÉFAUT » signale un problème du poste. « À VOIR » signale seulement que le serveur ne répond pas
normalement.

## Mettre à jour

Lancez le nouvel installateur, à la main ou sans fenêtre. L'adresse du serveur, les réglages et les
saisies en attente sont gardés. Si Transivar est ouvert, l'installateur demande de le fermer ; sans
fenêtre, il le ferme lui-même. Une version plus ancienne que celle installée est refusée.

Mettez à jour le serveur d'abord. Si les deux versions ne peuvent pas travailler ensemble, Transivar
affiche « Versions incompatibles » et dit lequel mettre à jour.

## Désinstaller

Passez par **Paramètres > Applications**. Les données de l'utilisateur restent sur le poste, car elles
peuvent contenir des saisies non envoyées :

| Dossier | Contenu |
|---|---|
| `%LOCALAPPDATA%\Transivar` | Copie chiffrée des dossiers, saisies en attente, journal du poste |
| `%APPDATA%\Transivar` | Adresse du serveur saisie par l'utilisateur |

Avant de donner ou de jeter un poste, vérifiez que l'écran **Synchronisation** est vide, puis effacez
ces deux dossiers pour chaque utilisateur.

## Où l'adresse du serveur est gardée

L'adresse de l'installation est dans `serveur.txt`, à côté du programme. Une adresse saisie dans
Transivar la remplace, pour cet utilisateur seulement.

## Préparer l'installateur

Sur un poste de développement Windows, avec [uv](https://docs.astral.sh/uv/) et
[Inno Setup 7](https://jrsoftware.org/isdl.php) :

```powershell
uv run --group installateur python outils/installateur.py construire
uv run --group installateur python outils/installateur.py emballer
```

La première commande crée l'application dans `dist\Transivar`. La seconde crée l'installateur dans
`dist` et affiche son empreinte SHA-256.
Le numéro de version est dans `shared/src/transivar_shared/__init__.py`.

- **Signature** : signez `dist\Transivar\Transivar.exe` entre les deux commandes, puis l'installateur,
  avec le certificat de votre société.
- **Licences** : le dossier `Licences`, livré avec l'application, réunit celles des logiciels
  utilisés. Lisez aussi les conditions d'Inno Setup pour un usage commercial.
