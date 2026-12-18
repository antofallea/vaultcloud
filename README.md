# VaultCloud — Cloud Personale Self-Hosted con VPN WireGuard & App Mobile

Cloud personale completo, modulare e **totalmente configurabile** per salvare **foto, video e file** scegliendo liberamente il disco di archiviazione, protetto da **autenticazione Email + Password (Argon2id + JWT)** e accessibile da telefono tramite **VPN WireGuard**, **App Flutter (Android & iOS)** e **Mobile PWA installabile subito**.

---

## Struttura del Progetto

```text
personal-cloud/
├── config.json                    # Configurazione centrale (creata automaticamente e modificabile da UI)
├── server/                        # Backend FastAPI + SQLite + Storage Engine + WireGuard Manager
│   ├── app/                       # API REST, auth Argon2/JWT, disk discovery, streaming video 206, VPN
│   ├── web/                       # Mobile PWA installabile + Pannello Admin Web
│   └── tests/                     # Suite di test automatici pytest
├── mobile_app/                    # App Mobile dedicata in Flutter (Android & iOS)
├── vpn/
│   ├── setup-wireguard.sh         # Installa e configura automaticamente la VPN WireGuard (wg0)
│   └── sync-wg-config.sh          # Sincronizza i dispositivi VPN a caldo senza disconnettere nessuno
└── scripts/
    ├── start-cloud.sh             # Avvia il server cloud
    ├── generate-tls-cert.sh       # Abilita HTTPS con certificato TLS locale (LAN + IP VPN)
    └── install-systemd.sh         # Installa VaultCloud come servizio all'avvio del PC
```

---

## 1. Avvio Rapido del Cloud

```bash
cd /home/antofallea/personal-cloud
./scripts/start-cloud.sh
```

Apri il browser su:
- Locale: `http://localhost:8443`
- Dalla rete Wi-Fi / telefono: `http://<IP-LOCALE-DEL-PC>:8443`

Al **primo avvio** si aprirà la **Configurazione Guidata**:
1. Scegli il nome del cloud e crea il tuo account **Admin (Email + Password)**.
2. **Scegli il disco** su cui salvare foto, video e file (rilevamento automatico di tutti i dischi e partizioni, es. `/run/media/antofallea/XOS`, dischi USB esterni, o percorso personalizzato).
3. Inserisci facoltativamente il tuo **Endpoint Pubblico VPN** (IP pubblico o dominio DDNS gratuito es. DuckDNS) per collegarti anche fuori casa in 4G/5G.

---

## 2. Configurazione VPN WireGuard

### Sul Server (questo PC):
```bash
sudo /home/antofallea/personal-cloud/vpn/setup-wireguard.sh
```
Questo script:
- installa `wireguard-tools` e `iptables` se mancanti,
- abilita IPv4 forwarding,
- installa `/etc/wireguard/wg0.conf` generato da VaultCloud,
- apre la porta UDP `51820` sul firewall UFW (se attivo),
- avvia e abilita `wg-quick@wg0` al boot.

### Per collegare il Telefono via VPN:
1. Apri VaultCloud → scheda **VPN WireGuard**.
2. Crea un nuovo dispositivo (es. *"Il mio Telefono"*) scegliendo **Split Tunnel** (solo traffico verso il cloud) o **Full Tunnel** (tutto il traffico protetto dalla VPN).
3. Applica il nuovo peer sul server con:
   ```bash
   sudo /home/antofallea/personal-cloud/vpn/sync-wg-config.sh
   ```
4. Installa l'app ufficiale **WireGuard** su Android/iOS → premi **+** → **Scansiona da codice QR** (oppure importa il file `.conf`).
5. Attiva la VPN e collegati al cloud all'indirizzo:
   **`http://10.88.0.1:8443`** (o `https://10.88.0.1:8443` se hai eseguito `./scripts/generate-tls-cert.sh`).

> **Accesso da fuori casa (4G/5G):** imposta sul router di casa un **Port Forwarding UDP 51820** verso l'IP locale di questo PC, e inserisci il tuo IP pubblico o dominio DDNS (es. `miocloud.duckdns.org`) nelle impostazioni VPN del cloud.

---

## 3. App Mobile da Telefono

Hai **due modalità** pronte all'uso:

### A) Installazione Immediata come App (Mobile PWA — Android & iOS)
1. Apri `http://10.88.0.1:8443` (via VPN) o `http://<IP-LAN>:8443` dal browser del telefono (Chrome su Android, Safari su iOS).
2. Tocca **"Aggiungi a schermata Home" / "Installa app"**.
3. Si apre a schermo intero come un'app nativa, con galleria foto/video, streaming video, upload a blocchi per video pesanti, gestione file, scelta disco e QR code VPN.

### B) App Nativa Flutter (`mobile_app/`) — Compilazione APK Android / iOS
Quando hai Flutter SDK installato:
```bash
cd /home/antofallea/personal-cloud/mobile_app
flutter pub get
flutter build apk --release
```
Troverai l'APK pronto da installare sul telefono in:
`mobile_app/build/app/outputs/flutter-apk/app-release.apk`

---

## 4. Avvio Automatico al Boot & HTTPS Opzionale

- **Abilita HTTPS locale (TLS):**
  ```bash
  /home/antofallea/personal-cloud/scripts/generate-tls-cert.sh
  ```
- **Avvio automatico del cloud come servizio Linux (systemd):**
  ```bash
  sudo /home/antofallea/personal-cloud/scripts/install-systemd.sh
  ```
