# GTA London 1969 Checklist

Checklist de **Grand Theft Auto: London 1969** (extension de GTA 1, version DOS ou Windows), chapitre par chapitre, avec la carte de Londres.

**[⬇ Télécharger GTA1969_Checklist.exe](https://github.com/Lakio/GTA1969-Checklist/releases/latest/download/GTA1969_Checklist.exe)**. C'est un fichier unique qui fonctionne sans Python. Toutes les versions sont sur la [page des releases](https://github.com/Lakio/GTA1969-Checklist/releases). Le launcher [GTA Checklist](https://github.com/Lakio/GTA-Checklist-Launcher) peut aussi la télécharger et la mettre à jour.

## Ce qu'elle suit

Pour chacun des 4 chapitres (*Boys will be Thieves*, *Mods and Sods*, *Chelsea Smile*, *Dead Certainty*) :

- les missions, une par une, dans l'ordre du jeu, avec leur briefing ;
- les kill frenzies ;
- le score à atteindre ;
- si le chapitre est terminé ;
- les cabines et voitures piégées qui donnent des missions, et l'emplacement des kill frenzies trouvés, sur la carte.

Le détail des missions et la carte viennent de tes propres fichiers (`MISSUK.INI`, `UK.CMP`, `STYLE001.GRY`, `FREUK.FXT`).

## Lecture du jeu

- **Partie en cours** (version Windows, par exemple le pack Ready2Play, ou version DOS dans DOSBox) : l'appli lit en direct le score, le multiplicateur, les vies, les missions et kill frenzies réussis et ta position sur la carte.
  - Elle lit seulement, elle n'écrit jamais dans le jeu.
  - Elle garde le meilleur résultat vu pour chaque chapitre.
- **Sauvegarde `GTADATA\UK\PLAYER_A.DAT`** : chapitres terminés et meilleurs scores de chaque joueur.

Tu peux aussi cocher ou décocher une ligne à la main.

## Utilisation

Lance `GTA1969_Checklist.exe`. Au premier lancement, indique le dossier du jeu si l'appli ne le trouve pas seule (celui qui contient `GTADATA\UK` ou `Game\gtadata\uk` pour le pack Ready2Play, ou pour la version DOS AbandonwareFrance le dossier qui contient `C\GTA\GTADATA\UK`).

Depuis les sources : `pip install -r requirements.txt` puis `python main.py`. Pour construire l'exe, lance `build_exe.bat`.

Les réglages et la progression sont enregistrés dans `%APPDATA%\GTA1969_Checklist`.
