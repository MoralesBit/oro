"""
╔══════════════════════════════════════════════════════════════════╗
║              TRINITY BOT — Binance Futures Delta Volume          ║
║  Señal de COMPRA cuando Delta Acumulado > 50% Volumen anterior   ║
╚══════════════════════════════════════════════════════════════════╝
"""

import time
import requests
import logging
from datetime import datetime, timezone

# ══════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN
# ══════════════════════════════════════════════════════════════════

SYMBOL            = "XAUUSDT"       # ← Cambia por la moneda que quieras
BINANCE_FAPI      = "https://fapi.binance.com/fapi/v1"
INTERVAL          = "1m"
DELTA_LOOKBACK    = 20              # Velas para acumular el Delta
POLL_SECONDS      = 10              # Segundos entre chequeos (dentro del minuto)
COOLDOWN_SECONDS  = 60              # Tiempo mínimo entre alertas consecutivas

# --- TELEGRAM ---
TELEGRAM_BOT_TOKEN = "5028180661:AAHM9j4jxsU_bCLpxbNjOtP5DIAT_UgUs-s"
TELEGRAM_CHAT_ID   = "-1001721640586"

# --- FINANDY WEBHOOK ---
FINANDY_WEBHOOK_URL = "https://hook.finandy.com/x32lJwiifh0DI_OjrlUK"
FINANDY_SECRET      = "o1w4wnglouq"
FINANDY_NAME        = "TRINITY"

# ══════════════════════════════════════════════════════════════════
#  LOGGING
# ══════════════════════════════════════════════════════════════════

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("trinity_bot.log", encoding="utf-8"),
    ],
)
log = logging.getLogger("TRINITY")


# ══════════════════════════════════════════════════════════════════
#  BINANCE — OBTENER VELAS
# ══════════════════════════════════════════════════════════════════

def get_klines(symbol: str, interval: str, limit: int) -> list[dict]:
    """
    Devuelve las últimas `limit` velas CERRADAS de Binance Futures.
    Cada vela es un dict con: open, high, low, close, volume, delta
    """
    url = f"{BINANCE_FAPI}/klines"
    params = {
        "symbol":   symbol,
        "interval": interval,
        "limit":    limit + 1,   # +1 porque la última vela puede estar abierta
    }
    try:
        resp = requests.get(url, params=params, timeout=10)
        resp.raise_for_status()
        raw = resp.json()
    except Exception as e:
        log.error(f"Error obteniendo velas: {e}")
        return []

    candles = []
    # Binance devuelve: [open_time, open, high, low, close, volume, close_time, ...]
    for k in raw[:-1]:   # Descartamos la vela aún abierta
        o     = float(k[1])
        h     = float(k[2])
        lo    = float(k[3])
        c     = float(k[4])
        vol   = float(k[5])
        span  = h - lo

        # ── Delta aproximado por vela (método CVD clásico) ──────────
        # buy_vol  = vol × (close − low)  / (high − low)
        # sell_vol = vol × (high − close) / (high − low)
        # delta    = buy_vol − sell_vol
        if span > 0:
            delta = vol * ((c - lo) - (h - c)) / span
        else:
            # Vela doji: delta proporcional al cuerpo
            delta = vol if c >= o else -vol

        candles.append({
            "open_time": k[0],
            "open":  o,
            "high":  h,
            "low":   lo,
            "close": c,
            "volume": vol,
            "delta":  delta,
        })

    return candles


# ══════════════════════════════════════════════════════════════════
#  LÓGICA DE SEÑAL
# ══════════════════════════════════════════════════════════════════

def check_signal(candles: list[dict]) -> dict | None:
    """
    Reglas:
      • Vela anterior    = candles[-2]  (la penúltima vela cerrada)
      • Delta Acumulado  = suma de delta de las últimas DELTA_LOOKBACK velas cerradas
      • Threshold        = volumen_vela_anterior × 0.5

      Si  Delta_Acumulado  >  Threshold  → SEÑAL COMPRA
    """
    if len(candles) < max(DELTA_LOOKBACK, 2):
        log.warning("No hay suficientes velas todavía.")
        return None

    prev_candle  = candles[-1]          # Última vela cerrada = "anterior"
    look_candles = candles[-DELTA_LOOKBACK:]

    accumulated_delta = sum(c["delta"] for c in look_candles)
    threshold         = prev_candle["volume"] * 0.5

    log.info(
        f"{SYMBOL} | "
        f"VolPrev={prev_candle['volume']:.2f}  "
        f"Threshold(×0.5)={threshold:.2f}  "
        f"DeltaAcum={accumulated_delta:.2f}"
    )

    if accumulated_delta > threshold:
        return {
            "symbol":            SYMBOL,
            "accumulated_delta": accumulated_delta,
            "threshold":         threshold,
            "prev_volume":       prev_candle["volume"],
            "close":             prev_candle["close"],
            "timestamp":         datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        }
    return None


# ══════════════════════════════════════════════════════════════════
#  ALERTAS
# ══════════════════════════════════════════════════════════════════

def send_telegram(data: dict) -> bool:
    """Envía alerta de COMPRA a Telegram."""
    pct = (data["accumulated_delta"] / data["threshold"]) * 100
    text = (
        f"🟢 *TRINITY — SEÑAL COMPRA*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📌 *Par:*       `{data['symbol']}`\n"
        f"💰 *Precio:*    `{data['close']}`\n"
        f"📊 *Delta Ac:*  `{data['accumulated_delta']:.2f}`\n"
        f"🔵 *Umbral:*    `{data['threshold']:.2f}` (vol×0.5)\n"
        f"📈 *Ratio:*     `{pct:.1f}%`\n"
        f"🕐 *Hora:*      `{data['timestamp']}`"
    )
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id":    TELEGRAM_CHAT_ID,
        "text":       text,
        "parse_mode": "Markdown",
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        r.raise_for_status()
        log.info("✅ Telegram OK")
        return True
    except Exception as e:
        log.error(f"❌ Telegram error: {e}")
        return False


def send_finandy(data: dict) -> bool:
    """Envía señal de COMPRA al webhook de Finandy."""
    payload = {
        "secret": FINANDY_SECRET,
        "name":   FINANDY_NAME,
        "ticker": data["symbol"],
        "action": "buy",
        "price":  str(data["close"]),
        "comment": (
            f"DeltaAcum={data['accumulated_delta']:.2f} "
            f"Threshold={data['threshold']:.2f}"
        ),
    }
    try:
        r = requests.post(FINANDY_WEBHOOK_URL, json=payload, timeout=10)
        r.raise_for_status()
        log.info(f"✅ Finandy OK — respuesta: {r.text[:120]}")
        return True
    except Exception as e:
        log.error(f"❌ Finandy error: {e}")
        return False


def send_alerts(data: dict):
    """Dispara ambas alertas en paralelo (secuencial simple)."""
    log.info("🚨 SEÑAL COMPRA DETECTADA — enviando alertas...")
    send_telegram(data)
    send_finandy(data)


# ══════════════════════════════════════════════════════════════════
#  BUCLE PRINCIPAL
# ══════════════════════════════════════════════════════════════════

def main():
    log.info("═" * 60)
    log.info(f"  TRINITY BOT arrancando — {SYMBOL} | {INTERVAL}")
    log.info(f"  Delta Lookback: {DELTA_LOOKBACK} velas")
    log.info(f"  Cooldown entre alertas: {COOLDOWN_SECONDS}s")
    log.info("═" * 60)

    last_alert_ts   = 0.0   # Timestamp de la última alerta enviada
    last_signal_min = -1    # Minuto en que se envió la última señal (evita duplicados)

    while True:
        try:
            now = time.time()

            # ── Obtener velas ────────────────────────────────────────
            candles = get_klines(SYMBOL, INTERVAL, DELTA_LOOKBACK + 5)
            if not candles:
                time.sleep(POLL_SECONDS)
                continue

            # ── Comprobar señal ──────────────────────────────────────
            signal = check_signal(candles)

            if signal:
                # Número de minuto actual para no repetir en el mismo minuto
                current_minute = int(now // 60)
                cooldown_ok    = (now - last_alert_ts) >= COOLDOWN_SECONDS
                new_minute     = (current_minute != last_signal_min)

                if cooldown_ok and new_minute:
                    send_alerts(signal)
                    last_alert_ts   = now
                    last_signal_min = current_minute
                else:
                    log.info(
                        f"⏸  Señal activa pero en cooldown "
                        f"(espera {int(COOLDOWN_SECONDS - (now - last_alert_ts))}s)"
                    )

        except KeyboardInterrupt:
            log.info("Bot detenido por el usuario.")
            break
        except Exception as e:
            log.error(f"Error inesperado en el bucle principal: {e}")

        time.sleep(POLL_SECONDS)


# ══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    main()