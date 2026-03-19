import os
import sqlite3
from datetime import datetime, timedelta
import pytz
from dotenv import load_dotenv
from telegram import Update, Bot
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes, Application
from openai import OpenAI
import json
import asyncio

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

conversaciones = {}

def init_db():
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS usuarios (
            user_id INTEGER PRIMARY KEY,
            timezone TEXT DEFAULT 'America/Costa_Rica'
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS recordatorios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            tarea TEXT,
            fecha_hora TEXT,
            enviado INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()

def guardar_usuario(user_id, timezone):
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO usuarios (user_id, timezone) VALUES (?, ?)", (user_id, timezone))
    conn.commit()
    conn.close()

def obtener_timezone(user_id):
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("SELECT timezone FROM usuarios WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    return row[0] if row else "America/Costa_Rica"

def guardar_recordatorio(user_id, tarea, fecha_hora):
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("INSERT INTO recordatorios (user_id, tarea, fecha_hora) VALUES (?, ?, ?)",
              (user_id, tarea, fecha_hora))
    conn.commit()
    conn.close()

def obtener_recordatorios(user_id):
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("SELECT id, tarea, fecha_hora FROM recordatorios WHERE user_id = ? AND enviado = 0 ORDER BY fecha_hora", (user_id,))
    rows = c.fetchall()
    conn.close()
    return rows

def borrar_recordatorio(recordatorio_id, user_id):
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("DELETE FROM recordatorios WHERE id = ? AND user_id = ?", (recordatorio_id, user_id))
    conn.commit()
    conn.close()

def obtener_recordatorios_pendientes():
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("""
        SELECT r.id, r.user_id, r.tarea, r.fecha_hora, u.timezone 
        FROM recordatorios r
        JOIN usuarios u ON r.user_id = u.user_id
        WHERE r.enviado = 0
    """)
    rows = c.fetchall()
    conn.close()
    return rows

def marcar_enviado(recordatorio_id):
    conn = sqlite3.connect("nexmind.db")
    c = conn.cursor()
    c.execute("UPDATE recordatorios SET enviado = 1 WHERE id = ?", (recordatorio_id,))
    conn.commit()
    conn.close()

async def scheduler(bot: Bot):
    while True:
        try:
            pendientes = obtener_recordatorios_pendientes()
            for rid, user_id, tarea, fecha_hora, tz in pendientes:
                zona = pytz.timezone(tz)
                ahora_local = datetime.now(zona).strftime("%Y-%m-%d %H:%M")
                if ahora_local >= fecha_hora:
                    await bot.send_message(
                        chat_id=user_id,
                        text=f"🔔 Recordatorio:\n📌 {tarea}\n📅 {fecha_hora}"
                    )
                    marcar_enviado(rid)
        except Exception as e:
            print(f"Error en scheduler: {e}")
        await asyncio.sleep(60)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    guardar_usuario(user_id, "America/Costa_Rica")
    conversaciones[user_id] = []
    await update.message.reply_text(
        "Hola, soy NexMind, tu asistente personal 🧠\n\n"
        "Puedo ayudarte a:\n"
        "- Recordarte cosas en fechas específicas\n"
        "- Transcribir tus audios\n"
        "- Responder tus preguntas\n\n"
        "Comandos disponibles:\n"
        "/recordatorios — ver y gestionar tus recordatorios activos\n"
        "/zona — cambiar tu zona horaria\n\n"
        "Por defecto estoy configurado en zona horaria de Costa Rica.\n"
        "Si estás en otro país escribe /zona seguido de tu ciudad, por ejemplo:\n"
        "/zona America/New_York"
    )

async def zona(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    if not context.args:
        await update.message.reply_text("Por favor indica tu zona horaria, ejemplo:\n/zona America/New_York")
        return

    tz_input = context.args[0]
    try:
        pytz.timezone(tz_input)
        guardar_usuario(user_id, tz_input)
        await update.message.reply_text(f"✅ Zona horaria actualizada a {tz_input}")
    except:
        await update.message.reply_text("Zona horaria no reconocida. Usa formato como America/Costa_Rica o America/New_York")

async def ver_recordatorios(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    recordatorios = obtener_recordatorios(user_id)

    if not recordatorios:
        await update.message.reply_text("No tienes recordatorios activos.")
        return

    mensaje = "📋 Tus recordatorios activos:\n\n"
    for i, (rid, tarea, fecha_hora) in enumerate(recordatorios, 1):
        mensaje += f"{i}. 📌 {tarea}\n   📅 {fecha_hora}\n\n"

    mensaje += "Para borrar uno responde con el número, por ejemplo: borrar 1"

    context.user_data["recordatorios"] = recordatorios
    await update.message.reply_text(mensaje)

async def procesar_mensaje(user_id, texto, update, context):
    if texto.lower().startswith("borrar") and "recordatorios" in context.user_data:
        try:
            numero = int(texto.lower().replace("borrar", "").strip())
            recordatorios = context.user_data["recordatorios"]
            if 1 <= numero <= len(recordatorios):
                rid, tarea, fecha_hora = recordatorios[numero - 1]
                borrar_recordatorio(rid, user_id)
                context.user_data.pop("recordatorios", None)
                await update.message.reply_text(f"✅ Recordatorio eliminado:\n📌 {tarea}\n📅 {fecha_hora}")
                return
            else:
                await update.message.reply_text("Número inválido. Escribe /recordatorios para ver la lista.")
                return
        except:
            pass

    tz = obtener_timezone(user_id)
    ahora_dt = datetime.now(pytz.timezone(tz))
    ahora = ahora_dt.strftime("%Y-%m-%d %H:%M %Z")
    proximos_dias = []
    for i in range(7):
        dia = ahora_dt + timedelta(days=i)
        proximos_dias.append(dia.strftime("%Y-%m-%d %A"))

    if user_id not in conversaciones:
        conversaciones[user_id] = []

    conversaciones[user_id].append({"role": "user", "content": texto})

    if len(conversaciones[user_id]) > 10:
        conversaciones[user_id] = conversaciones[user_id][-10:]

    system_prompt = f"""Eres NexMind, un asistente personal inteligente.
Hoy es exactamente: {ahora}
Los próximos 7 días son: {proximos_dias}

Usa siempre esta lista para calcular fechas relativas como "mañana", "el viernes", "la próxima semana". Nunca calcules fechas por tu cuenta.

Si el usuario quiere crear un recordatorio:
1. NUNCA guardes un recordatorio sin confirmar primero con el usuario
2. Busca el día exacto en la lista de los próximos 7 días y muéstraselo al usuario para que confirme
3. Por ejemplo si dice "el viernes" y en la lista el viernes es 2026-03-20, responde: "Perfecto, confirmo el recordatorio para el viernes 20 de marzo a las 3:00 PM. ¿Es correcto?"
4. Solo cuando el usuario diga "sí", "correcto" o confirme explícitamente, guarda con confirmado: true
5. Si falta AM/PM, día exacto, o cualquier dato, pregunta antes de confirmar
6. Responde en formato JSON así: {{"tipo": "recordatorio", "tarea": "descripción", "fecha_hora": "YYYY-MM-DD HH:MM", "confirmado": true, "pregunta": ""}}
7. Si esperando confirmación o falta info: {{"tipo": "recordatorio", "confirmado": false, "pregunta": "tu mensaje aquí"}}

Si es conversación normal responde: {{"tipo": "mensaje", "respuesta": "tu respuesta aquí"}}"""

    mensajes = [{"role": "system", "content": system_prompt}] + conversaciones[user_id]

    respuesta = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=mensajes
    )

    raw = respuesta.choices[0].message.content
    conversaciones[user_id].append({"role": "assistant", "content": raw})

    try:
        data = json.loads(raw)
        if data["tipo"] == "recordatorio":
            if data.get("confirmado"):
                guardar_recordatorio(user_id, data["tarea"], data["fecha_hora"])
                await update.message.reply_text(f"✅ Recordatorio guardado:\n📌 {data['tarea']}\n📅 {data['fecha_hora']}")
            else:
                await update.message.reply_text(data["pregunta"])
        else:
            await update.message.reply_text(data["respuesta"])
    except:
        await update.message.reply_text(raw)

async def mensaje(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    texto = update.message.text
    await procesar_mensaje(user_id, texto, update, context)

async def audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    archivo = await update.message.voice.get_file()
    await archivo.download_to_drive("audio.ogg")

    with open("audio.ogg", "rb") as f:
        transcripcion = client.audio.transcriptions.create(
            model="whisper-1",
            file=f
        )

    texto = transcripcion.text
    await update.message.reply_text(f"Entendí: {texto}")
    await procesar_mensaje(user_id, texto, update, context)

async def post_init(application: Application):
    asyncio.ensure_future(scheduler(application.bot))

init_db()
app = (
    ApplicationBuilder()
    .token(TELEGRAM_TOKEN)
    .post_init(post_init)
    .build()
)

app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("zona", zona))
app.add_handler(CommandHandler("recordatorios", ver_recordatorios))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, mensaje))
app.add_handler(MessageHandler(filters.VOICE, audio))

print("NexMind corriendo...")
app.run_polling()