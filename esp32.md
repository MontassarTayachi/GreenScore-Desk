# Système de Gestion de Poubelles Intelligentes — ESP32 + MQTT

## Description

Système embarqué sur **ESP32** permettant de :
- Surveiller le **niveau de remplissage** de 2 poubelles via des capteurs ultrason
- **Contrôler l'ouverture** des couvercles via des servomoteurs
- Envoyer des **alertes boutons** via MQTT
- Communiquer à travers Internet via le **broker public HiveMQ**

---

## Architecture du Système

```
+-----------+     WiFi + Internet     +------------------------+
|   ESP32   |  ──────────────────►   | broker.hivemq.com:1883 |
|           |  ◄──────────────────   | (Broker MQTT public)   |
| 2x HC-SR04|                        +------------------------+
| 2x Servo  |                                   │
| 2x Bouton |                         ┌─────────▼──────────┐
+-----------+                         │  PC Windows        │
                                      │  test_poubelles_   │
                                      │  gui.py (Python)   │
                                      │  MQTT Explorer     │
                                      └────────────────────┘
```

---

## Matériel Requis

| Composant                | Quantité |
|--------------------------|----------|
| ESP32 (DevKit)           | 1        |
| Capteur ultrason HC-SR04 | 2        |
| Servomoteur SG90         | 2        |
| Bouton poussoir          | 2        |
| Câbles Dupont            | —        |
| Alimentation USB 5V      | 1        |

---

## Câblage ESP32

### Capteurs Ultrason HC-SR04
| Signal  | Poubelle 1 | Poubelle 2 |
|---------|-----------|-----------|
| TRIG    | GPIO 5    | GPIO 17   |
| ECHO    | GPIO 4    | GPIO 16   |
| VCC     | 5V        | 5V        |
| GND     | GND       | GND       |

### Servomoteurs SG90
| Signal       | Broche  |
|--------------|---------|
| Servo 1      | GPIO 13 |
| Servo 2      | GPIO 14 |
| VCC          | 5V      |
| GND          | GND     |

> **Servo 2** est monté en **sens inversé** — les commandes OUVRIR/FERMER sont automatiquement inversées dans le code.

### Boutons Poussoirs
| Bouton   | Broche ESP32           |
|----------|------------------------|
| Bouton 1 | GPIO 18 (INPUT_PULLUP) |
| Bouton 2 | GPIO 19 (INPUT_PULLUP) |

---

## Configuration WiFi & MQTT

### Fichier `poubelles_mqtt.ino` — paramètres à modifier

```cpp
// === WiFi ===
const char* WIFI_SSID     = "NOM_DE_VOTRE_RESEAU";   // Réseau 2.4 GHz uniquement
const char* WIFI_PASSWORD = "MOT_DE_PASSE_WIFI";

// === Broker MQTT public ===
const char* MQTT_BROKER_IP = "broker.hivemq.com";
const int   MQTT_PORT      = 1883;
```

> **Important :** L'ESP32 ne supporte **que le WiFi 2.4 GHz**. Le 5 GHz n'est pas compatible.

### Bibliothèque Arduino requise
Dans l'IDE Arduino → Gestionnaire de bibliothèques → rechercher **PubSubClient** (by Nick O'Leary) → Installer

---

## Broker MQTT — HiveMQ Public

Le projet utilise le broker public gratuit **broker.hivemq.com**.

| Paramètre  | Valeur              |
|------------|---------------------|
| Host       | `broker.hivemq.com` |
| Port       | `1883`              |
| TLS/SSL    | Non (désactivé)     |
| Username   | *(vide)*            |
| Password   | *(vide)*            |

> **Attention :** Ce broker est public — n'y publiez pas de données sensibles. Pour un projet réel, utilisez un broker privé.

---

## Topics MQTT

### Publiés par l'ESP32 → reçus par le PC

| Topic                     | Valeur exemple | Description                  |
|---------------------------|----------------|------------------------------|
| `poubelle/1/remplissage`  | `"45%"`        | Niveau de remplissage bin 1  |
| `poubelle/2/remplissage`  | `"70%"`        | Niveau de remplissage bin 2  |
| `bouton/1`                | `"passe1"`     | Bouton 1 appuyé              |
| `bouton/2`                | `"passe2"`     | Bouton 2 appuyé              |

### Publiés par le PC → reçus par l'ESP32

| Topic     | Message    | Action                     |
|-----------|------------|----------------------------|
| `servo/1` | `OUVRIR`   | Ouvre le couvercle bin 1   |
| `servo/1` | `FERMER`   | Ferme le couvercle bin 1   |
| `servo/2` | `OUVRIR`   | Ouvre le couvercle bin 2   |
| `servo/2` | `FERMER`   | Ferme le couvercle bin 2   |

---

## Interface Graphique Python (`test_poubelles_gui.py`)

### Installation

```powershell
pip install paho-mqtt
```

### Lancement

```powershell
python test_poubelles_gui.py
```

### Utilisation

1. **Connexion** : l'adresse `broker.hivemq.com:1883` est pré-remplie → cliquer **Connecter**
2. **Données ESP32** : une fois l'ESP32 connecté, les barres de remplissage se mettent à jour toutes les 3 secondes
3. **Contrôle servos** : boutons **OUVRIR / FERMER** pour chaque poubelle
4. **Simulation** : bouton **▶ Simuler ESP32** pour tester l'interface sans matériel

### Codes couleur des barres de remplissage

| Couleur     | Niveau       |
|-------------|--------------|
| 🟢 Vert     | 0 % – 59 %   |
| 🟠 Orange   | 60 % – 84 %  |
| 🔴 Rouge    | 85 % – 100 % |

---

## Test avec MQTT Explorer (sans code)

1. Télécharger **MQTT Explorer** : https://mqtt-explorer.com
2. Créer une connexion :
   - Host : `broker.hivemq.com` | Port : `1883`
   - Encryption : OFF | Username/Password : vides
3. Cliquer **Connect**
4. S'abonner à `poubelle/#` et `bouton/#` pour voir les données
5. Publier sur `servo/1` → `OUVRIR` pour tester les servos

---

## Dépannage WiFi ESP32

| Symptôme dans le Moniteur Série | Cause probable | Solution |
|----------------------------------|---------------|----------|
| Points infinis `......`          | SSID/mdp incorrect | Vérifier `WIFI_SSID` et `WIFI_PASSWORD` |
| `ECHEC WiFi !`                   | Réseau 5 GHz   | Utiliser un réseau 2.4 GHz |
| `ECHEC WiFi !`                   | ESP32 trop loin | Rapprocher du routeur |
| Connexion OK mais pas de données | Broker injoignable | Vérifier la connexion Internet |

---

## Fichiers du Projet

| Fichier                   | Description                                        |
|---------------------------|----------------------------------------------------|
| `poubelles_mqtt.ino`      | Code ESP32 principal (WiFi + MQTT + capteurs)      |
| `poubelles_bluetooth.ino` | Version alternative communication Bluetooth        |
| `servo_esp32.ino`         | Test simple servomoteur                            |
| `test_poubelles_gui.py`   | Interface graphique Python de contrôle MQTT        |
| `rapport_greenscore.tex`  | Rapport LaTeX du projet                            |
| `README.md`               | Ce fichier                                         |

---

## Auteur

Projet ESP32 — Poubelles Intelligentes  
Date : Avril 2026

