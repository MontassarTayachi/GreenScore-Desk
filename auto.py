"""
GreenScore Desktop — Application multi-pages
  Page 1 : Authentification automatique par QR code (caméra auto)
  Page 2 : Dashboard — Profil utilisateur + Détection IA
"""

import os

import customtkinter as ctk
import cv2
import requests
import torch
import torch.nn as nn
import torchvision.models as models
from PIL import Image, ImageTk
from pyzbar.pyzbar import decode
from torchvision import transforms
import uuid
import threading

import paho.mqtt.client as mqtt

# ─── Constantes ───────────────────────────────────────────────────────────────

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
API_URL      = "http://localhost:3000/api/users/profile"
API_FILL_URL = "http://localhost:3000/api/poubelles/fill"
TOKEN_FILE = os.path.join(BASE_DIR, ".greenscore_token")
MODEL_FILE = os.path.join(BASE_DIR, "renset50_model.pth")

CLASSES = [
    "battery", "biological", "cardboard", "clothes", "glass",
    "metal", "paper", "plastic", "shoes", "trash",
]

GREEN     = "#1a7a3a"
GREEN_D   = "#145c2c"
DARK_BG   = "#1a1b1f"
CARD_BG   = "#1e2028"

MQTT_BROKER     = "broker.hivemq.com"
MQTT_PORT       = 1883
MQTT_TOPIC_BTN1 = "bouton/1"
MQTT_TOPIC_BTN2 = "bouton/2"
MQTT_TOPIC_SRV1   = "servo/1"
MQTT_TOPIC_SRV2   = "servo/2"
MQTT_TOPIC_FILL1  = "poubelle/1/remplissage"
MQTT_TOPIC_FILL2  = "poubelle/2/remplissage"


# ─── Modèle IA ────────────────────────────────────────────────────────────────

class GarbageModel(nn.Module):
    def __init__(self, num_classes: int = 10):
        super().__init__()
        self.model = models.resnet50(weights=None)
        self.model.fc = nn.Sequential(
            nn.Dropout(0.3),
            nn.Linear(self.model.fc.in_features, 256),
            nn.ReLU(inplace=True),
            nn.Linear(256, num_classes),
        )

    def forward(self, x):
        return self.model(x)


# ═══════════════════════════════════════════════════════════════════════════════
#  PAGE 1 — Login (scan QR automatique)
# ═══════════════════════════════════════════════════════════════════════════════

class LoginPage(ctk.CTkFrame):
    """Page plein écran : caméra QR qui démarre automatiquement, aucun bouton."""

    def __init__(self, master, on_authenticated):
        super().__init__(master, fg_color="transparent")
        self._on_authenticated = on_authenticated
        self.cap = None
        self.camera_running = False
        self.camera_after_id = None
        self.camera_image_ref = None

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build()

    def _build(self):
        # ── Header ──
        header = ctk.CTkFrame(self, corner_radius=0, fg_color=(GREEN, GREEN_D))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header, text="GreenScore Desktop",
            font=ctk.CTkFont(size=30, weight="bold"), text_color="white",
        ).grid(row=0, column=0, padx=0, pady=(28, 4))

        ctk.CTkLabel(
            header, text="Scannez votre QR code pour vous connecter",
            font=ctk.CTkFont(size=15), text_color="#c8e6d0",
        ).grid(row=1, column=0, padx=0, pady=(0, 24))

        # ── Corps centré ──
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(body, corner_radius=20, width=640, height=520)
        card.grid(row=0, column=0)
        card.grid_propagate(False)
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card, text="Placez le QR code devant la caméra",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).grid(row=0, column=0, pady=(18, 8))

        self.camera_label = ctk.CTkLabel(
            card, text="Démarrage de la caméra…",
            font=ctk.CTkFont(size=14), fg_color=DARK_BG, corner_radius=14,
            justify="center",
        )
        self.camera_label.grid(row=1, column=0, sticky="nsew", padx=18, pady=(4, 8))

        self.status_label = ctk.CTkLabel(
            card, text="Initialisation…",
            font=ctk.CTkFont(size=13), text_color="#7bcf9f",
        )
        self.status_label.grid(row=2, column=0, pady=(4, 16))

    # ── Caméra ──

    def start(self):
        """Appelée quand la page est affichée."""
        self._release()
        self.cap = self._open_capture()
        if self.cap is None:
            self.status_label.configure(
                text="Caméra indisponible — vérifiez votre webcam", text_color="#ff7f7f"
            )
            return
        self.camera_running = True
        self.status_label.configure(text="Recherche de QR code en cours…", text_color="#7bcf9f")
        self._loop()

    def stop(self):
        self.camera_running = False
        if self.camera_after_id is not None:
            self.after_cancel(self.camera_after_id)
            self.camera_after_id = None
        self._release()
        self.camera_image_ref = None

    def _open_capture(self):
        for backend in (cv2.CAP_DSHOW, cv2.CAP_ANY):
            cap = cv2.VideoCapture(0, backend)
            if cap is not None and cap.isOpened():
                return cap
            if cap is not None:
                cap.release()
        return None

    def _release(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def _loop(self):
        if not self.camera_running or self.cap is None:
            return

        ok, frame = self.cap.read()
        if not ok:
            self.camera_after_id = self.after(100, self._loop)
            return

        # Tenter de décoder un QR
        token = self._try_decode_qr(frame)
        if token:
            self.status_label.configure(text="QR détecté ! Connexion…", text_color="#5ee58b")
            self.stop()
            self._on_authenticated(token)
            return

        # Afficher le frame
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)
        w = max(self.camera_label.winfo_width(), 580)
        h = max(self.camera_label.winfo_height(), 400)
        img.thumbnail((w, h))
        tk_img = ImageTk.PhotoImage(image=img)
        self.camera_image_ref = tk_img
        self.camera_label.configure(image=tk_img, text="")

        self.camera_after_id = self.after(15, self._loop)

    def _try_decode_qr(self, frame):
        try:
            items = decode(frame)
        except Exception:
            return None
        for item in items:
            try:
                return item.data.decode("utf-8").strip()
            except (UnicodeDecodeError, AttributeError):
                continue
        return None


# ═══════════════════════════════════════════════════════════════════════════════
#  PAGE 2 — Dashboard (profil + détection IA + historique)
# ═══════════════════════════════════════════════════════════════════════════════

class DashboardPage(ctk.CTkFrame):
    """Page principale après authentification."""

    def __init__(self, master, on_logout):
        super().__init__(master, fg_color="transparent")
        self._on_logout = on_logout
        self.cap = None
        self.camera_running = False
        self.camera_after_id = None
        self.camera_image_ref = None

        self.user_data = None
        self.last_frame = None

        self.mqtt_client = None
        self.mqtt_state = "IDLE"  # IDLE | WAITING_CLOSE_S1 | WAITING_CLOSE_S2
        self._auth_token = None

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.ai_model = None
        self.ai_transform = transforms.Compose([
            transforms.Resize((256, 256)),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406],
                                 std=[0.229, 0.224, 0.225]),
        ])

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build()

    # ── Construction UI ──

    def _build(self):
        # Header
        header = ctk.CTkFrame(self, corner_radius=0, fg_color=(GREEN, GREEN_D))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header, text="GreenScore Desktop",
            font=ctk.CTkFont(size=24, weight="bold"), text_color="white",
        ).grid(row=0, column=0, sticky="w", padx=24, pady=(12, 4))

        self.header_sub = ctk.CTkLabel(
            header, text="Bienvenue",
            font=ctk.CTkFont(size=13), text_color="#c8e6d0",
        )
        self.header_sub.grid(row=1, column=0, sticky="w", padx=24, pady=(0, 10))

        # Corps
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=14, pady=10)
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=3)
        body.grid_columnconfigure(1, weight=2)

        self._build_left(body)
        self._build_right(body)

        # Status bar
        self.status_bar = ctk.CTkLabel(
            self, text="", anchor="w", height=26, corner_radius=0,
            font=ctk.CTkFont(size=12),
        )
        self.status_bar.grid(row=2, column=0, sticky="ew")

    def _build_left(self, parent):
        card = ctk.CTkFrame(parent, corner_radius=14)
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        self.cam_title = ctk.CTkLabel(
            card, text="Caméra — Détection IA",
            font=ctk.CTkFont(size=17, weight="bold"),
        )
        self.cam_title.grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        self.camera_label = ctk.CTkLabel(
            card, text="Chargement de la caméra…",
            font=ctk.CTkFont(size=14), fg_color=DARK_BG, corner_radius=12,
            justify="center",
        )
        self.camera_label.grid(row=1, column=0, sticky="nsew", padx=14, pady=6)

        self.detection_bar = ctk.CTkLabel(
            card, text="", font=ctk.CTkFont(size=13, weight="bold"),
            height=28, anchor="w",
        )
        self.detection_bar.grid(row=2, column=0, sticky="ew", padx=16, pady=(2, 4))

        self.mqtt_status_label = ctk.CTkLabel(
            card, text="MQTT: Déconnecté", font=ctk.CTkFont(size=12, weight="bold"),
            height=40, anchor="center", text_color="#a0a8b8",
        )
        self.mqtt_status_label.grid(row=3, column=0, sticky="ew", padx=14, pady=(4, 14))

    def _build_right(self, parent):
        right = ctk.CTkFrame(parent, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)

        # ── Card profil ──
        pcard = ctk.CTkFrame(right, corner_radius=14)
        pcard.grid(row=0, column=0, sticky="nsew")
        pcard.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            pcard, text="Profil utilisateur",
            font=ctk.CTkFont(size=17, weight="bold"),
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        self.badge = ctk.CTkLabel(
            pcard, text="Connecté", font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#5ee58b",
        )
        self.badge.grid(row=1, column=0, sticky="w", padx=16, pady=(0, 10))

        self.user_fields = {}
        for idx, label in enumerate(("Nom", "Email", "Téléphone", "Points"), start=2):
            row = ctk.CTkFrame(pcard, fg_color=CARD_BG, corner_radius=10)
            row.grid(row=idx, column=0, sticky="ew", padx=14, pady=5)
            row.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                row, text=f"{label} :", width=100, anchor="w",
                font=ctk.CTkFont(size=13, weight="bold"),
            ).grid(row=0, column=0, sticky="w", padx=12, pady=8)

            val = ctk.CTkLabel(
                row, text="-", anchor="w",
                font=ctk.CTkFont(size=13), text_color="#dce4ee",
            )
            val.grid(row=0, column=1, sticky="ew", padx=(0, 12), pady=8)
            self.user_fields[label] = val

        self.profile_msg = ctk.CTkLabel(
            pcard, text="", wraplength=320, anchor="w", justify="left",
            font=ctk.CTkFont(size=12), text_color="#a0a8b8",
        )
        self.profile_msg.grid(row=6, column=0, sticky="ew", padx=16, pady=(6, 14))

    # ── Affichage profil ──

    def show_user(self, user: dict, token: str = None):
        self.user_data = user
        if token:
            self._auth_token = token
        self.user_fields["Nom"].configure(
            text=str(user.get("name") or user.get("fullName") or "-"))
        self.user_fields["Email"].configure(
            text=str(user.get("email") or user.get("identifier") or "-"))
        self.user_fields["Téléphone"].configure(
            text=str(user.get("phone") or user.get("phoneNumber") or "-"))
        self.user_fields["Points"].configure(
            text=str(user.get("points", "-")))

        name = user.get("name") or user.get("fullName") or "Utilisateur"
        self.header_sub.configure(text=f"Bienvenue, {name}")
        self.profile_msg.configure(
            text="Appuyez sur le bouton ESP32 pour classifier un objet.", text_color="#6ed19f")
        self._set_status("Utilisateur authentifié")
        self._start_live_camera()
        self._start_mqtt()

    # ── Caméra ──

    def _open_capture(self):
        for backend in (cv2.CAP_DSHOW, cv2.CAP_ANY):
            cap = cv2.VideoCapture(0, backend)
            if cap is not None and cap.isOpened():
                return cap
            if cap is not None:
                cap.release()
        return None

    def _release(self):
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def _start_live_camera(self):
        """Démarre le flux vidéo en direct (aperçu uniquement, sans inférence)."""
        if self.camera_running:
            return
        self._release()
        self.cap = self._open_capture()
        if self.cap is None:
            self._set_status("Caméra indisponible")
            self.profile_msg.configure(
                text="Impossible d'ouvrir la caméra.", text_color="#ff7f7f")
            return
        self.camera_running = True
        self.cam_title.configure(text="Caméra — Aperçu en direct")
        self.detection_bar.configure(text="")
        self._set_status("Caméra active — appuyez sur Détecter")
        self._preview_loop()

    def stop_camera(self):
        self.camera_running = False
        if self.camera_after_id is not None:
            self.after_cancel(self.camera_after_id)
            self.camera_after_id = None
        self._release()
        self.camera_image_ref = None
        self.camera_label.configure(image="", text="Caméra arrêtée")
        self.detection_bar.configure(text="")
        self.cam_title.configure(text="Caméra — Détection IA")
        self._set_status("Caméra arrêtée")
        self._stop_mqtt()

    def _preview_loop(self):
        """Boucle d'aperçu vidéo sans inférence."""
        if not self.camera_running or self.cap is None:
            return
        ok, frame = self.cap.read()
        if ok:
            self.last_frame = frame
            self._draw_frame(frame)
        self.camera_after_id = self.after(15, self._preview_loop)

    def _draw_frame(self, frame):
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)
        w = max(self.camera_label.winfo_width(), 400)
        h = max(self.camera_label.winfo_height(), 300)
        img.thumbnail((w, h))
        tk_img = ImageTk.PhotoImage(image=img)
        self.camera_image_ref = tk_img
        self.camera_label.configure(image=tk_img, text="")

    # ── IA ──

    def _ensure_model_loaded(self):
        if self.ai_model is not None:
            return
        if not os.path.exists(MODEL_FILE):
            self._set_status("Modèle introuvable")
            self.profile_msg.configure(
                text=f"Fichier modèle introuvable : {MODEL_FILE}", text_color="#ff7f7f")
            return
        self._set_status("Chargement du modèle IA…")
        model = GarbageModel(num_classes=len(CLASSES)).to(self.device)
        state = torch.load(MODEL_FILE, map_location=self.device)
        model.load_state_dict(state)
        model.eval()
        self.ai_model = model
        self._set_status("Modèle chargé")

    def _run_inference(self, frame) -> str:
        if self.ai_model is None:
            return ""

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb)
        tensor = self.ai_transform(pil).unsqueeze(0).to(self.device)

        with torch.no_grad():
            logits = self.ai_model(tensor)
            probs = torch.softmax(logits, dim=1)
            idx = int(torch.argmax(probs, dim=1).item())
            conf = float(probs[0, idx].item()) * 100

        pred_class = CLASSES[idx]

        color = "#5ee58b" if conf > 60 else "#f0c040" if conf > 35 else "#ff7f7f"
        self.detection_bar.configure(
            text=f"  {pred_class}  —  {conf:.1f}%",
            text_color=color,
        )

        h_f, w_f = frame.shape[:2]
        m = 30
        cv2.rectangle(frame, (m, m), (w_f - m, h_f - m), (0, 255, 0), 3)
        cv2.putText(frame, f"{pred_class} {conf:.1f}%", (m + 8, m + 32),
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2, cv2.LINE_AA)

        return pred_class

    # ── MQTT ──

    def _start_mqtt(self):
        """Connexion au broker MQTT et abonnement aux topics boutons."""
        if self.mqtt_client is not None:
            return
        client_id = f"greenscore-{uuid.uuid4().hex[:8]}"
        try:
            # paho-mqtt >= 2.0 : utiliser VERSION2 (API actuelle)
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=client_id,
            )
        except AttributeError:
            # paho-mqtt < 2.0
            client = mqtt.Client(client_id=client_id)
        client.on_connect = self._on_mqtt_connect
        client.on_message = self._on_mqtt_message
        self.mqtt_client = client
        self.mqtt_status_label.configure(text="MQTT: Connexion…", text_color="#a0a8b8")
        try:
            client.connect_async(MQTT_BROKER, MQTT_PORT, keepalive=60)
            client.loop_start()
        except Exception as exc:
            self.mqtt_client = None
            self.mqtt_status_label.configure(
                text=f"MQTT: échec — {exc}", text_color="#ff7f7f")
            self._set_status(f"MQTT: connexion échouée — {exc}")

    def _stop_mqtt(self):
        """Arrêt propre du client MQTT."""
        if self.mqtt_client is not None:
            try:
                self.mqtt_client.loop_stop()
                self.mqtt_client.disconnect()
            except Exception:
                pass
            self.mqtt_client = None
        self.mqtt_state = "IDLE"

    def _on_mqtt_connect(self, client, userdata, connect_flags, reason_code, *args):
        """Callback paho v2 — appelé depuis le thread réseau MQTT."""
        # reason_code est un ReasonCode (v2) ou un int (v1)
        if hasattr(reason_code, 'is_failure'):
            success = not reason_code.is_failure
        else:
            success = (reason_code == 0)
        if success:
            client.subscribe([
                (MQTT_TOPIC_BTN1, 0),
                (MQTT_TOPIC_BTN2, 0),
                (MQTT_TOPIC_FILL1, 0),
                (MQTT_TOPIC_FILL2, 0),
            ])
            self.after(0, self._on_mqtt_connected_ui)
        else:
            self.after(0, lambda: self.mqtt_status_label.configure(
                text=f"MQTT: échec ({reason_code})", text_color="#ff7f7f"))

    def _on_mqtt_connected_ui(self):
        """Mise à jour UI après connexion MQTT réussie (thread principal)."""
        self.mqtt_status_label.configure(
            text="MQTT: Connecté ✓ — appuyez sur le bouton ESP32",
            text_color="#5ee58b")
        self._set_status("MQTT connecté — en attente d'un appui ESP32")

    def _on_mqtt_message(self, client, userdata, msg):
        """Callback paho — délègue au thread principal via after()."""
        topic = msg.topic
        try:
            payload = msg.payload.decode("utf-8", errors="ignore").strip()
        except Exception:
            return
        self.after(0, lambda: self._dispatch_mqtt(topic, payload))

    def _dispatch_mqtt(self, topic: str, payload: str):
        """Traitement des messages MQTT (thread principal)."""
        if topic == MQTT_TOPIC_BTN1 and payload == "passe1":
            self._handle_passe1()
        elif topic == MQTT_TOPIC_BTN2 and payload == "passe2":
            self._handle_passe2()
        elif topic == MQTT_TOPIC_FILL1:
            self._handle_fill(payload, waste_type="paper")
        elif topic == MQTT_TOPIC_FILL2:
            self._handle_fill(payload, waste_type="plastic")

    def _handle_passe1(self):
        """passe1 reçu : détection ou fermeture de poubelle selon l'état."""
        if self.mqtt_state == "IDLE":
            self._ensure_model_loaded()
            if self.ai_model is None:
                self._set_status("Modèle IA non disponible")
                return
            if not self.camera_running or self.last_frame is None:
                self._set_status("Aucun frame caméra disponible")
                return
            frame = self.last_frame.copy()
            self.cam_title.configure(text="Caméra — Analyse en cours…")
            self._set_status("Analyse de l'image…")
            pred_class = self._run_inference(frame)
            self._draw_frame(frame)
            self.cam_title.configure(text="Caméra — Aperçu en direct")
            if pred_class == "paper":
                self._publish_servo(1, "OUVRIR")
                self.mqtt_state = "WAITING_CLOSE_S1"
                self._set_status("Papier détecté — Poubelle 1 ouverte")
                self.mqtt_status_label.configure(
                    text="Poubelle 1 ouverte — appuyez sur ESP32 pour fermer",
                    text_color="#f0c040")
            elif pred_class in ("cardboard", "plastic"):
                self._publish_servo(2, "OUVRIR")
                self.mqtt_state = "WAITING_CLOSE_S2"
                label = "Carton" if pred_class == "cardboard" else "Plastique"
                self._set_status(f"{label} détecté — Poubelle 2 ouverte")
                self.mqtt_status_label.configure(
                    text="Poubelle 2 ouverte — appuyez sur ESP32 pour fermer",
                    text_color="#f0c040")
            else:
                self._set_status(f"Détecté : {pred_class} — aucune poubelle assignée")
        elif self.mqtt_state == "WAITING_CLOSE_S1":
            self._publish_servo(1, "FERMER")
            self.mqtt_state = "IDLE"
            self._set_status("Poubelle 1 fermée")
            self.mqtt_status_label.configure(
                text="MQTT: Connecté ✓ — appuyez sur le bouton ESP32",
                text_color="#5ee58b")
        elif self.mqtt_state == "WAITING_CLOSE_S2":
            self._publish_servo(2, "FERMER")
            self.mqtt_state = "IDLE"
            self._set_status("Poubelle 2 fermée")
            self.mqtt_status_label.configure(
                text="MQTT: Connecté ✓ — appuyez sur le bouton ESP32",
                text_color="#5ee58b")

    def _handle_passe2(self):
        """passe2 reçu : déconnexion de l'utilisateur."""
        self._handle_logout()

    def _handle_fill(self, payload: str, waste_type: str):
        """Reçu poubelle/N/remplissage — envoie le niveau à l'API."""
        try:
            pct = int(payload.strip().rstrip("%"))
        except ValueError:
            self._set_status(f"Remplissage invalide reçu : {payload!r}")
            return
        self._send_fill_to_api(waste_type, pct)

    def _send_fill_to_api(self, waste_type: str, fill_pct: int):
        """POST /api/poubelles/fill dans un thread dédié (non bloquant)."""
        if not self._auth_token:
            self._set_status("API remplissage : token manquant")
            return
        token = self._auth_token

        def _post():
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            body = {"type": waste_type, "fillPercentage": fill_pct}
            try:
                resp = requests.patch(API_FILL_URL, json=body, headers=headers, timeout=8)
                if resp.status_code in (200, 201):
                    msg = f"Remplissage mis à jour : {waste_type} = {fill_pct}%"
                else:
                    msg = f"API remplissage : erreur {resp.status_code} — {resp.text[:80]}"
            except requests.RequestException as exc:
                msg = f"API remplissage : {exc}"
            self.after(0, lambda: self._set_status(msg))

        threading.Thread(target=_post, daemon=True).start()

    def _publish_servo(self, servo_num: int, command: str):
        """Publie une commande OUVRIR/FERMER sur servo/<n>."""
        if self.mqtt_client is None:
            self._set_status("MQTT: client non connecté")
            return
        topic = f"servo/{servo_num}"
        try:
            self.mqtt_client.publish(topic, command)
        except Exception as exc:
            self._set_status(f"MQTT: erreur publication — {exc}")

    # ── Helpers ──

    def _set_status(self, msg):
        self.status_bar.configure(text=f"  {msg}")

    def _handle_logout(self):
        self.stop_camera()
        self._on_logout()


# ═══════════════════════════════════════════════════════════════════════════════
#  APPLICATION PRINCIPALE — Routeur de pages
# ═══════════════════════════════════════════════════════════════════════════════

class GreenScoreDesktopApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("GreenScore Desktop")
        self.geometry("1280x780")
        self.minsize(1050, 660)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("green")

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.detected_token = None
        self.current_page = None

        # Créer les deux pages
        self.login_page = LoginPage(self, on_authenticated=self._on_qr_scanned)
        self.dashboard_page = DashboardPage(self, on_logout=self._on_logout)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Essayer auto-login, sinon afficher login
        token = self._load_token()
        if token:
            self.detected_token = token
            self._authenticate_with_token(token)
        else:
            self._show_login()

    # ── Navigation ──

    def _show_login(self):
        if self.current_page == "login":
            return
        self.dashboard_page.stop_camera()
        self.dashboard_page.grid_forget()
        self.login_page.grid(row=0, column=0, sticky="nsew")
        self.current_page = "login"
        self.login_page.start()

    def _show_dashboard(self, user: dict):
        if self.current_page == "dashboard":
            return
        self.login_page.stop()
        self.login_page.grid_forget()
        self.dashboard_page.grid(row=0, column=0, sticky="nsew")
        self.current_page = "dashboard"
        self.dashboard_page.show_user(user, token=self.detected_token)

    # ── Auth ──

    def _on_qr_scanned(self, token: str):
        self.detected_token = token
        self._save_token(token)
        self._authenticate_with_token(token)

    def _authenticate_with_token(self, token: str):
        headers = {"Authorization": f"Bearer {token}"}
        try:
            resp = requests.get(API_URL, headers=headers, timeout=8)
        except requests.RequestException:
            self._delete_token()
            self.detected_token = None
            self._show_login()
            self.login_page.status_label.configure(
                text="API inaccessible — réessayez", text_color="#ff7f7f")
            return

        if resp.status_code != 200:
            self._delete_token()
            self.detected_token = None
            self._show_login()
            self.login_page.status_label.configure(
                text="Token invalide ou expiré", text_color="#ff7f7f")
            return

        try:
            payload = resp.json()
        except ValueError:
            self._show_login()
            return

        user = payload.get("user", payload)
        self._show_dashboard(user)

    def _on_logout(self):
        self._delete_token()
        self.detected_token = None
        self._show_login()

    # ── Token persistant ──

    def _save_token(self, token: str):
        try:
            with open(TOKEN_FILE, "w", encoding="utf-8") as f:
                f.write(token)
        except OSError:
            pass

    def _load_token(self):
        try:
            with open(TOKEN_FILE, "r", encoding="utf-8") as f:
                t = f.read().strip()
                return t if t else None
        except OSError:
            return None

    def _delete_token(self):
        try:
            os.remove(TOKEN_FILE)
        except OSError:
            pass

    def _on_close(self):
        self.login_page.stop()
        self.dashboard_page.stop_camera()
        self.destroy()


# ─── Point d'entrée ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = GreenScoreDesktopApp()
    app.mainloop()