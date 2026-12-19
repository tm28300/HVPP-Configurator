# AVR High Voltage Parallel Programmer (HVPP) Configurator GUI - Python Version

Application Python multi-plateforme pour configurer les microcontrôleurs AVR via un programmateur HVPP.

## Compatibilité

Cette application est compatible avec :
- **Linux x86_64** (PC standard)
- **Linux ARM64** (Raspberry Pi 3/4/5)
- **Windows 10/11** (x86_64)

## Prérequis

- Python 3.6 ou supérieur
- Accès au port série (USB/UART)

## Installation

### Sur Linux (x86_64 ou ARM64)

```bash
# Installer Python et pip si nécessaire
sudo apt update
sudo apt install python3 python3-pip python3-tk

# Installer les dépendances Python
pip3 install -r requirements.txt

# Ajouter l'utilisateur au groupe dialout pour accéder au port série
sudo usermod -a -G dialout $USER
# Déconnexion/reconnexion nécessaire pour que les changements prennent effet

# Rendre le script exécutable (optionnel)
chmod +x hvpp_gui.py
```

### Sur Windows 10/11

```batch
# Installer Python depuis python.org (version 3.6+)
# Puis dans une invite de commandes :

pip install -r requirements.txt
```

## Utilisation

### Lancer l'application

**Linux :**
```bash
python3 hvpp_gui.py
```

ou si le script est exécutable :
```bash
./hvpp_gui.py
```

**Windows :**
```batch
python hvpp_gui.py
```

ou double-cliquer sur le fichier `hvpp_gui.py`

### Utilisation de l'interface

1. **Sélectionner la puce cible** : Choisir le microcontrôleur AVR dans la liste déroulante
2. **Sélectionner le port série** : Choisir le port COM (Windows) ou /dev/ttyUSB* (Linux)
3. **Connecter** : Cliquer sur "Connect" pour établir la connexion
4. **Opérations disponibles** :
   - Lire la signature du circuit
   - Lire/écrire les fuses (Low, High, Extended)
   - Lire l'octet de calibration
   - Effacer la puce
   - Écrire l'octet de verrouillage

### Langue de l'application

L'interface est disponible en **anglais** et en **français**. La langue du système
est utilisée au démarrage : français pour une locale `fr_*` / `fr-*`, anglais
pour toute autre langue. Sous Linux, la priorité est `LC_ALL`, `LC_MESSAGES`,
puis `LANG` ; sous Windows, la locale système Python est utilisée en l'absence
de ces variables.

Tous les textes applicatifs ont une source anglaise. Les traductions françaises
sont regroupées dans `translations_fr.json`, y compris les descriptions des
fuses. Les messages et journaux bruts reçus du firmware, les noms de fichiers
et les détails d'erreurs fournis par le système restent inchangés.

Les boîtes de dialogue natives utilisent les traductions fournies par Tcl/Tk
ou le système d'exploitation.

La version affichée dans le titre et la fenêtre « À propos » est définie par
la constante `APP_VERSION` dans `hvpp_gui.py`.

### Écriture de la mémoire Flash

La case **Auto Erase**, située sous **Read Flash Memory**, est cochée par défaut
à chaque démarrage. Avec cette option, **Write Flash Memory** efface la puce avant
d'écrire le fichier HEX, puis vérifie l'écriture. Si l'effacement échoue,
l'écriture est annulée et une erreur est affichée.

Décochez cette case pour écrire sans effacement préalable : les bits déjà à 0
ne peuvent alors pas repasser à 1. Cette option ne modifie pas l'écriture EEPROM.

**Attention :** l'effacement utilise la commande **Erase Chip** ; il efface toute
la Flash (pas seulement les adresses du fichier HEX) et peut également effacer
l'EEPROM selon la configuration des fuses, notamment EESAVE.

## Puces supportées

- ATMEGA8(A)(L)
- ATMEGA48
- ATMEGA168(P)(PA)
- ATMEGA328(P)
- ATTINY2313(V)
- ATMEGA1284(P)

## Structure du projet

```
.
├── hvpp_gui.py           # Interface graphique principale
├── hvpp_programmer.py    # Module de communication avec le programmateur
├── i18n.py               # Sélection de la langue et traduction des messages
├── translations_fr.json # Catalogue français (à conserver avec l'application)
├── requirements.txt      # Dépendances Python
└── README.md            # Ce fichier
```

## Dépannage

### Problème d'accès au port série sous Linux

Si vous obtenez une erreur "Permission denied" :
```bash
sudo chmod 666 /dev/ttyUSB0  # Remplacer par le bon port
# OU mieux, ajouter l'utilisateur au groupe dialout (voir Installation)
```

### Port série non détecté

- Vérifier que le câble USB est bien connecté
- Sous Linux, vérifier avec `ls /dev/ttyUSB*` ou `ls /dev/ttyACM*`
- Sous Windows, vérifier dans le Gestionnaire de périphériques

### L'application ne se lance pas

- Vérifier la version de Python : `python3 --version` (doit être >= 3.6)
- Vérifier que tkinter est installé : `python3 -m tkinter`
- Réinstaller les dépendances : `pip3 install --force-reinstall -r requirements.txt`

## Développement

Cette application est un portage Python de l'application C# originale pour améliorer la compatibilité multi-plateforme.

**Technologies utilisées :**
- Python 3
- tkinter (interface graphique)
- pyserial (communication série)

Les séquences mémoire sont exécutées par le programmeur, et non par la GUI :
`WRITE_VERIFY_MEMORY` (écrire puis vérifier), `ERASE_WRITE_MEMORY` (effacer puis
écrire) et `ERASE_WRITE_VERIFY_MEMORY` (effacer, écrire puis vérifier).
Ce sont des commandes Python composites utilisant les commandes existantes du
firmware ; aucune modification du protocole série n'est nécessaire.
Chaque séquence s'arrête dès qu'une étape échoue ou qu'un arrêt est demandé.
La GUI choisit la commande, lance le traitement et affiche son résultat.
Le répartiteur `programmer_communicate` appelle directement les fonctions
d'effacement, d'écriture et de vérification, sans se rappeler récursivement.

**Tests ciblés :**
```bash
python3 -m unittest -v test_hvpp_gui
```
Les tests d'interface nécessitent un affichage graphique ; les autres tests
s'exécutent sans matériel ni écran.

## Licence

Développé par Shichang Zhuo (version C# originale)
Porté en Python par Thierry (2025)
