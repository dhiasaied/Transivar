; Installateur du poste : lancé par « outils/installateur.py emballer ».
#ifndef Version
  #error Lancez outils/installateur.py, qui indique la version.
#endif
#define Nom "Transivar"
#define Identifiant "{7C1E2B64-52D8-4E0B-9B53-6B1C5C0E7A41}"
#define Desinstallation "Software\Microsoft\Windows\CurrentVersion\Uninstall\" + Identifiant + "_is1"

[Setup]
AppId={{#Identifiant}
AppName={#Nom}
AppVersion={#Version}
AppPublisher={#Nom}
VersionInfoVersion={#Version}
DefaultDirName={autopf}\{#Nom}
DisableProgramGroupPage=yes
DisableDirPage=auto
; Dans « Program Files », un utilisateur ne peut pas modifier le programme.
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=yes
RestartApplications=no
SetupIconFile={#Construction}\transivar.ico
UninstallDisplayIcon={app}\Transivar.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
OutputDir={#Sortie}
OutputBaseFilename=Transivar-{#Version}-installation

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; Une mise à jour ne garde aucun ancien fichier du programme.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Programme}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Nom}"; Filename: "{app}\Transivar.exe"
Name: "{autoprograms}\Guide de {#Nom}"; Filename: "{app}\Guide de Transivar.pdf"
Name: "{autodesktop}\{#Nom}"; Filename: "{app}\Transivar.exe"; Tasks: bureau

[Run]
Filename: "{app}\Transivar.exe"; Description: "{cm:LaunchProgram,{#Nom}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\serveur.txt"

[Code]
var
  PageServeur: TInputQueryWizardPage;

procedure Refuser(Message: String);
begin
  Log(Message);
  if not WizardSilent then
    MsgBox(Message, mbError, MB_OK);
end;

function InitializeSetup: Boolean;
var
  Texte: String;
  Installee, Nouvelle: Int64;
begin
  Result := True;
  if RegQueryStringValue(HKA, '{#Desinstallation}', 'DisplayVersion', Texte)
    and StrToVersion(Texte, Installee) and StrToVersion('{#Version}', Nouvelle)
    and (ComparePackedVersion(Installee, Nouvelle) > 0) then
  begin
    { Une ancienne version ne saurait pas lire la copie locale d'une plus récente. }
    Result := False;
    Texte := 'La version ' + Texte + ', plus récente, est déjà installée.';
    SuppressibleMsgBox(Texte, mbError, MB_OK, IDOK);
  end;
end;

procedure InitializeWizard;
begin
  PageServeur := CreateInputQueryPage(wpSelectTasks, 'Adresse du serveur',
    'À quel serveur ce poste doit-il se connecter ?',
    'Votre administrateur vous donne cette adresse. Vous pouvez laisser le champ tel quel et la '
    + 'saisir plus tard dans l''application.');
  PageServeur.Add('Adresse, par exemple https://transivar.masociete.tn', False);
  PageServeur.Values[0] := Trim(ExpandConstant('{param:SERVEUR}'));
end;

procedure CurPageChanged(Page: Integer);
var
  Adresse: AnsiString;
begin
  if (Page = PageServeur.ID) and (PageServeur.Values[0] = '')
    and LoadStringFromFile(ExpandConstant('{app}\serveur.txt'), Adresse) then
    PageServeur.Values[0] := Trim(String(Adresse));
end;

function AdresseValable(Adresse: String): Boolean;
begin
  Adresse := Lowercase(Adresse);
  { L'application refait un contrôle complet à chaque lecture. }
  Result := (Pos(' ', Adresse) = 0) and (
    ((Pos('https://', Adresse) = 1) and (Length(Adresse) > 8))
    or (Pos('http://127.0.0.1', Adresse) = 1) or (Pos('http://localhost', Adresse) = 1));
end;

function NextButtonClick(Page: Integer): Boolean;
var
  Adresse: String;
begin
  Result := True;
  if Page = PageServeur.ID then
  begin
    Adresse := Trim(PageServeur.Values[0]);
    Result := (Adresse = '') or AdresseValable(Adresse);
    if not Result then
      Refuser('L''adresse doit commencer par https:// et ne contenir aucun espace.');
  end;
end;

procedure CurStepChanged(Etape: TSetupStep);
var
  Adresse: String;
begin
  Adresse := Trim(PageServeur.Values[0]);
  if (Etape = ssPostInstall) and (Adresse <> '') then
    if not SaveStringToFile(ExpandConstant('{app}\serveur.txt'), AnsiString(Adresse), False) then
      Refuser('L''adresse du serveur n''a pas pu être enregistrée.');
end;

function InitializeUninstall: Boolean;
begin
  Result := not CheckForMutexes('Global\Transivar-poste');
  if not Result then
    SuppressibleMsgBox('Fermez Transivar, puis recommencez la désinstallation.',
      mbError, MB_OK, IDOK);
end;
