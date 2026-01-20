import discord
from discord.ext import commands
import sqlite3
import time
import os
from discord.ui import View, Button, Modal, TextInput

# ======== CONFIG ========
TOKEN = os.getenv("TOKEN")
RUOLO_DIPENDENTE = 1148941189953900574  # Dipendente
RUOLO_CAPO = 1148941643966328934  # Capo / Titolare

# ======== DB ========
db = sqlite3.connect("lsc.db", check_same_thread=False)
cur = db.cursor()

# Dipendenti
cur.execute("""
CREATE TABLE IF NOT EXISTS dipendenti (
    discord_id INTEGER PRIMARY KEY,
    nome TEXT,
    grado TEXT,
    paga INTEGER
)
""")

# Turni / ore
cur.execute("""
CREATE TABLE IF NOT EXISTS timbri (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    discord_id INTEGER,
    entrata INTEGER,
    uscita INTEGER,
    minuti INTEGER
)
""")

# Fatture
cur.execute("""
CREATE TABLE IF NOT EXISTS fatture (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    emittente INTEGER,
    cliente TEXT,
    importo INTEGER,
    motivo TEXT,
    timestamp INTEGER
)
""")

# Veicoli
cur.execute("""
CREATE TABLE IF NOT EXISTS veicoli (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proprietario TEXT,
    modello TEXT,
    modifiche TEXT,
    timestamp INTEGER
)
""")

db.commit()

# ======== BOT ========
intents = discord.Intents.default()
intents.members = True
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)


# ======== UTILITY ========
def ha_ruolo(member, ruolo_id):
    return discord.utils.get(member.roles, id=ruolo_id) is not None


def minuti_lavorati(discord_id):
    cur.execute("SELECT SUM(minuti) FROM timbri WHERE discord_id=?",
                (discord_id, ))
    return cur.fetchone()[0] or 0


def dipendenti_in_servizio():
    cur.execute("SELECT discord_id FROM timbri WHERE uscita IS NULL")
    return [bot.get_user(r[0]) for r in cur.fetchall() if bot.get_user(r[0])]


# ======== MODAL ========
class FatturaModal(Modal, title="Nuova Fattura"):
    importo = TextInput(label="Importo")
    motivo = TextInput(label="Motivo")

    async def on_submit(self, interaction: discord.Interaction):
        cur.execute(
            "INSERT INTO fatture VALUES (NULL, ?, ?, ?, ?, ?)",
            (interaction.user.id, self.cliente.value, int(
                self.importo.value), self.motivo.value, int(time.time())))
        db.commit()
        await interaction.response.send_message(
            f"💰 Fattura emessa a {self.cliente.value} per {self.importo.value}$",
            ephemeral=True)


class VeicoloModal(Modal, title="Registra Veicolo"):
    proprietario = TextInput(label="Proprietario")
    modello = TextInput(label="Modello")
    modifiche = TextInput(label="Modifiche")

    async def on_submit(self, interaction: discord.Interaction):
        cur.execute("INSERT INTO veicoli VALUES (NULL, ?, ?, ?, ?)",
                    (self.proprietario.value, self.modello.value,
                     self.modifiche.value, int(time.time())))
        db.commit()
        await interaction.response.send_message(
            f"🚗 Veicolo di {self.proprietario.value} registrato.",
            ephemeral=True)


# ======== VIEWS ========
class LSCView(View):

    def __init__(self):
        super().__init__(timeout=None)  # Bottoni permanenti

    @discord.ui.button(label="📄 Fattura", style=discord.ButtonStyle.primary)
    async def fattura(self, interaction: discord.Interaction, button: Button):
        if not ha_ruolo(interaction.user, RUOLO_DIPENDENTE):
            return await interaction.response.send_message(
                "❌ Non sei un dipendente.", ephemeral=True)
        await interaction.response.send_modal(FatturaModal())

    @discord.ui.button(label="⏱️ Cartellino",
                       style=discord.ButtonStyle.secondary)
    async def cartellino(self, interaction: discord.Interaction,
                         button: Button):
        if not ha_ruolo(interaction.user, RUOLO_DIPENDENTE):
            return await interaction.response.send_message(
                "❌ Non sei un dipendente.", ephemeral=True)
        cur.execute(
            "SELECT id, entrata FROM timbri WHERE discord_id=? AND uscita IS NULL",
            (interaction.user.id, ))
        attivo = cur.fetchone()
        now = int(time.time())
        if attivo:
            timbro_id, entrata = attivo
            minuti = int((now - entrata) / 60)
            cur.execute("UPDATE timbri SET uscita=?, minuti=? WHERE id=?",
                        (now, minuti, timbro_id))
            db.commit()
            await interaction.response.send_message(
                f"🔴 Uscita timbrata. Ore: {minuti/60:.2f}", ephemeral=True)
        else:
            cur.execute(
                "INSERT INTO timbri (discord_id, entrata) VALUES (?, ?)",
                (interaction.user.id, now))
            db.commit()
            await interaction.response.send_message("🟢 Entrata timbrata.",
                                                    ephemeral=True)

    @discord.ui.button(label="⏱️ Ore Totali",
                       style=discord.ButtonStyle.success)
    async def ore_totali(self, interaction: discord.Interaction,
                         button: Button):
        if not ha_ruolo(interaction.user, RUOLO_DIPENDENTE):
            return await interaction.response.send_message(
                "❌ Non sei un dipendente.", ephemeral=True)
        ore = minuti_lavorati(interaction.user.id) / 60
        servizio = dipendenti_in_servizio()
        elenco = "\n".join([f"- {m.mention}" for m in servizio])
        await interaction.response.send_message(
            f"⏱ Ore totali tue: {ore:.2f}\nDipendenti in servizio:\n{elenco}",
            ephemeral=True)

    @discord.ui.button(label="🚗 Veicolo", style=discord.ButtonStyle.primary)
    async def veicolo(self, interaction: discord.Interaction, button: Button):
        if not ha_ruolo(interaction.user, RUOLO_DIPENDENTE):
            return await interaction.response.send_message(
                "❌ Non sei un dipendente.", ephemeral=True)
        await interaction.response.send_modal(VeicoloModal())

    @discord.ui.button(label="📊 Report", style=discord.ButtonStyle.danger)
    async def report(self, interaction: discord.Interaction, button: Button):
        if not ha_ruolo(interaction.user, RUOLO_CAPO):
            return await interaction.response.send_message(
                "❌ Solo capo può vedere i report.", ephemeral=True)
        cur.execute(
            "SELECT nome, SUM(minuti) FROM dipendenti LEFT JOIN timbri ON dipendenti.discord_id = timbri.discord_id GROUP BY dipendenti.discord_id"
        )
        report = "\n".join(
            [f"{r[0]}: {r[1]//60:.2f} ore" for r in cur.fetchall()])
        await interaction.response.send_message(
            f"📊 Report ore dipendenti:\n{report}", ephemeral=True)


# ======== COMANDO START PANEL ========
@bot.tree.command(name="startpanel",
                  description="Invia messaggio con i bottoni LSC")
async def startpanel(interaction: discord.Interaction):
    if not ha_ruolo(interaction.user, RUOLO_CAPO):
        return await interaction.response.send_message(
            "❌ Solo capo può inviare il pannello.", ephemeral=True)
    embed = discord.Embed(
        title="🏎️ Los Santos Customs - Pannello",
        description="Usa i bottoni per gestire fatture, turni e veicoli.",
        color=discord.Color.blue())
    await interaction.response.send_message(embed=embed, view=LSCView())


# ======== READY ========
@bot.event
async def on_ready():
    await bot.tree.sync()
    print(f"✅ Bot online come {bot.user}")


# ======== AVVIO ========
bot.run(TOKEN)
