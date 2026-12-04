import os
import json
import time
import hmac
import hashlib
import sqlite3
import threading
from urllib.parse import parse_qsl
from datetime import datetime

import telebot
from telebot import types

from flask import Flask, request, jsonify, render_template_string


# ==========================================
# CONFIGURATION
# ==========================================

BOT_TOKEN = os.environ.get("9094234387:AAHXaM-EgXFl9FW9GnMvzXS6jZK9VZbHmxg", "")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "")
CHANNEL = os.environ.get("CHANNEL_USERNAME", "@FrogCoin2")

DB = "frogcoin.db"

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is missing")

if not WEBAPP_URL.startswith("https://"):
    raise RuntimeError("WEBAPP_URL must be a public HTTPS URL")

bot = telebot.TeleBot(BOT_TOKEN)
app = Flask(__name__)


# ==========================================
# DATABASE
# ==========================================

def db():
    con = sqlite3.connect(DB, timeout=30)
    con.row_factory = sqlite3.Row
    return con


def init_db():

    con = db()
    cur = con.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        user_id INTEGER PRIMARY KEY,
        username TEXT DEFAULT '',
        coins INTEGER DEFAULT 0,
        energy INTEGER DEFAULT 500,
        max_energy INTEGER DEFAULT 500,
        tap_power INTEGER DEFAULT 1,
        upgrade_cost INTEGER DEFAULT 100,
        energy_cost INTEGER DEFAULT 300,
        boost_until INTEGER DEFAULT 0,
        exchange TEXT DEFAULT 'None',
        last_energy INTEGER DEFAULT 0,
        last_slow_tap INTEGER DEFAULT 0,
        created INTEGER
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        coins INTEGER,
        created INTEGER
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS tasks (
        user_id INTEGER,
        task_name TEXT,
        claimed INTEGER DEFAULT 0,
        PRIMARY KEY(user_id, task_name)
    )
    """)

    con.commit()
    con.close()


init_db()


# ==========================================
# TELEGRAM AUTHENTICATION
# ==========================================

def verify_init_data(init_data):

    if not init_data:
        return None

    try:

        values = dict(parse_qsl(init_data))

        received_hash = values.pop("hash", None)

        if not received_hash:
            return None

        data_check_string = "\n".join(
            f"{k}={v}"
            for k, v in sorted(values.items())
        )

        secret_key = hmac.new(
            b"WebAppData",
            BOT_TOKEN.encode(),
            hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            data_check_string.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(
            calculated_hash,
            received_hash
        ):
            return None

        auth_date = int(values.get("auth_date", 0))

        if time.time() - auth_date > 86400:
            return None

        user = json.loads(values["user"])

        return user

    except Exception:
        return None


def authenticated_user():

    init_data = request.headers.get(
        "X-Telegram-Init-Data", ""
    )

    return verify_init_data(init_data)


# ==========================================
# USER MANAGEMENT
# ==========================================

def create_user(user):

    uid = int(user["id"])
    username = user.get("username", "")

    con = db()
    cur = con.cursor()

    cur.execute("""
    INSERT OR IGNORE INTO users
    (user_id, username, created, last_energy)
    VALUES (?, ?, ?, ?)
    """, (
        uid,
        username,
        int(time.time()),
        int(time.time())
    ))

    cur.execute("""
    UPDATE users SET username=?
    WHERE user_id=?
    """, (username, uid))

    con.commit()
    con.close()

    return uid


def get_user(uid):

    con = db()

    row = con.execute("""
    SELECT * FROM users WHERE user_id=?
    """, (uid,)).fetchone()

    con.close()

    return row


def add_history(uid, coins):

    con = db()

    con.execute("""
    INSERT INTO history(user_id, coins, created)
    VALUES (?, ?, ?)
    """, (uid, coins, int(time.time())))

    con.commit()
    con.close()


def update_energy(uid):

    con = db()

    user = con.execute("""
    SELECT energy, max_energy, last_energy
    FROM users WHERE user_id=?
    """, (uid,)).fetchone()

    if not user:
        con.close()
        return

    now = int(time.time())

    elapsed = max(0, now - user["last_energy"])

    recovered = elapsed // 10

    energy = min(
        user["max_energy"],
        user["energy"] + recovered
    )

    if recovered:

        con.execute("""
        UPDATE users
        SET energy=?, last_energy=?
        WHERE user_id=?
        """, (energy, now, uid))

    con.commit()
    con.close()


def user_data(uid):

    update_energy(uid)

    u = get_user(uid)

    return {
        "id": u["user_id"],
        "username": u["username"],
        "coins": u["coins"],
        "energy": u["energy"],
        "max_energy": u["max_energy"],
        "tap_power": u["tap_power"],
        "upgrade_cost": u["upgrade_cost"],
        "energy_cost": u["energy_cost"],
        "boost_until": u["boost_until"],
        "exchange": u["exchange"],
        "boost_active": u["boost_until"] > int(time.time())
    }


# ==========================================
# MINI APP HTML
# ==========================================

HTML = r"""
<!DOCTYPE html>
<html>
<head>

<meta charset="UTF-8">

<meta name="viewport"
content="width=device-width, initial-scale=1">

<title>FROG COIN</title>

<script src="https://telegram.org/js/telegram-web-app.js"></script>

<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>

<style>

* {
    box-sizing: border-box;
}

body {
    margin: 0;
    background: #080e0b;
    color: white;
    font-family: Arial, sans-serif;
    text-align: center;
}

header {
    padding: 20px;
    font-size: 25px;
    font-weight: bold;
    color: #baff64;
}

.container {
    max-width: 500px;
    margin: auto;
    padding: 12px;
}

.card {
    background: #142019;
    border: 1px solid #293d30;
    border-radius: 18px;
    padding: 18px;
    margin-bottom: 15px;
}

.title {
    color: #baff64;
    font-size: 14px;
}

.balance {
    color: #c9ff73;
    font-size: 35px;
    font-weight: bold;
    margin: 12px;
}

.frog {
    width: 205px;
    height: 205px;
    margin: 20px auto;
    border-radius: 50%;
    background: radial-gradient(circle, #315c32, #14251b);
    border: 4px solid #baff64;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 120px;
    cursor: pointer;
    user-select: none;
    transition: .08s;
}

.frog:active {
    transform: scale(.91);
}

button {
    border: none;
    border-radius: 12px;
    background: #baff64;
    color: #102015;
    font-weight: bold;
    padding: 13px;
    cursor: pointer;
    margin: 5px;
}

button:disabled {
    opacity: .4;
}

.progress {
    width: 100%;
    height: 13px;
    background: #293d30;
    border-radius: 20px;
    overflow: hidden;
}

.bar {
    height: 100%;
    background: #baff64;
    width: 100%;
}

.small {
    color: #9eafa3;
    font-size: 12px;
}

.nav {
    position: fixed;
    bottom: 0;
    left: 0;
    width: 100%;
    display: grid;
    grid-template-columns: repeat(5,1fr);
    background: #101a14;
    border-top: 1px solid #293d30;
    padding: 7px 2px;
}

.nav button {
    background: transparent;
    color: white;
    font-size: 11px;
    padding: 9px 2px;
}

.page {
    display: none;
    padding-bottom: 75px;
}

.page.active {
    display: block;
}

.item {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #1d2c22;
    padding: 13px;
    border-radius: 12px;
    margin: 10px 0;
    text-align: left;
}

select {
    width: 100%;
    padding: 13px;
    background: #1d2c22;
    color: white;
    border: 1px solid #526b55;
    border-radius: 10px;
    margin: 12px 0;
}

h2 {
    color: #baff64;
}

#chart {
    width: 100%;
    max-height: 260px;
}

</style>

</head>

<body>

<header>🐸 FROG COIN</header>

<div class="container">


<!-- HOME -->

<div id="home" class="page active">

<div class="card">

<div class="title">YOUR BALANCE</div>

<div class="balance" id="coins">0 FROG</div>

<div class="small" id="level">LEVEL 1</div>

</div>


<div class="card">

<div class="title">TAP TO EARN</div>

<div class="frog" onclick="tap()">
🐸
</div>

<div id="tapPower">+1 FROG PER TAP</div>

<br>

<div class="progress">

<div class="bar" id="energyBar"></div>

</div>

<p id="energyText">500 / 500 ENERGY</p>

<p class="small" id="recovery">
Energy regenerates over time
</p>

</div>


<div class="card">

<h2>YOUR PROGRESS</h2>

<canvas id="chart"></canvas>

</div>

</div>


<!-- UPGRADES -->

<div id="upgrades" class="page">

<div class="card">

<h2>UPGRADES</h2>

<div class="item">

<div>
<b>Tap Power</b>
<br>
<span class="small">Increase coins per tap</span>
</div>

<button onclick="buy('power')">
UPGRADE
</button>

</div>


<div class="item">

<div>
<b>Energy Capacity</b>
<br>
<span class="small">Increase maximum energy</span>
</div>

<button onclick="buy('energy')">
UPGRADE
</button>

</div>


<div class="item">

<div>
<b>5X BOOST - 24 HOURS</b>
<br>
<span class="small">Get five coins per tap</span>
</div>

<button onclick="buy('boost')">
BUY
</button>

</div>

</div>

</div>


<!-- TASKS -->

<div id="tasks" class="page">

<div class="card">

<h2>MISSIONS</h2>

<div class="item">

<div>
<b>Join Frog Coin Channel</b>
<br>
<span class="small">Reward: 500 FROG</span>
</div>

<button onclick="claimChannel()">
CLAIM
</button>

</div>

<div id="taskStatus"></div>

</div>

</div>


<!-- LEADERBOARD -->

<div id="leaderboard" class="page">

<div class="card">

<h2>TOP 10 PLAYERS</h2>

<div id="ranking">Loading...</div>

</div>

</div>


<!-- EXCHANGE -->

<div id="exchange" class="page">

<div class="card">

<h2>EXCHANGE</h2>

<p class="small">
Select your preferred exchange
</p>

<select id="exchangeSelect">

<option>Binance</option>
<option>OKX</option>
<option>Bybit</option>
<option>KuCoin</option>
<option>Gate.io</option>
<option>MEXC</option>

</select>

<button onclick="saveExchange()">
SAVE SELECTION
</button>

<p id="exchangeStatus"></p>

</div>

</div>


</div>


<!-- NAVIGATION -->

<div class="nav">

<button onclick="showPage('home')">
🏠<br>HOME
</button>

<button onclick="showPage('upgrades')">
⬆️<br>UPGRADE
</button>

<button onclick="showPage('tasks')">
🎯<br>TASKS
</button>

<button onclick="showPage('leaderboard')">
🏆<br>TOP 10
</button>

<button onclick="showPage('exchange')">
💱<br>EXCHANGE
</button>

</div>


<script>

const tg = window.Telegram.WebApp;

tg.ready();
tg.expand();

const initData = tg.initData;

let user = {};
let chart = null;


async function api(url, data={}) {

    const response = await fetch(url, {

        method: "POST",

        headers: {
            "Content-Type": "application/json",
            "X-Telegram-Init-Data": initData
        },

        body: JSON.stringify(data)

    });

    return await response.json();

}


async function get(url) {

    const response = await fetch(url, {

        headers: {
            "X-Telegram-Init-Data": initData
        }

    });

    return await response.json();

}


function render() {

    document.getElementById("coins").innerText =
        Number(user.coins).toLocaleString() + " FROG";

    document.getElementById("level").innerText =
        "LEVEL " + (Math.floor(user.coins / 1000) + 1);

    document.getElementById("energyText").innerText =
        user.energy + " / " + user.max_energy + " ENERGY";

    document.getElementById("tapPower").innerText =
        "+" + user.tap_power * (user.boost_active ? 5 : 1)
        + " FROG PER TAP";

    document.getElementById("energyBar").style.width =
        (user.energy / user.max_energy * 100) + "%";

    document.getElementById("exchangeSelect").value =
        user.exchange === "None" ? "Binance" : user.exchange;

    if (user.energy === 0) {
        document.getElementById("recovery").innerText =
            "Slow mode: one tap every 10 seconds";
    } else {
        document.getElementById("recovery").innerText =
            "Energy regenerates over time";
    }

}


async function refresh() {

    user = await get("/api/me");

    if (user.error) {
        alert(user.error);
        return;
    }

    render();

}


async function tap() {

    const result = await api("/api/tap");

    if (result.error) {
        alert(result.error);
        return;
    }

    user = result;

    render();

    loadChart();

}


async function buy(type) {

    const result = await api("/api/buy", {
        type: type
    });

    if (result.error) {
        alert(result.error);
        return;
    }

    user = result;

    render();

    alert("Purchase successful!");

}


async function claimChannel() {

    const result = await api("/api/channel-task");

    if (result.error) {
        alert(result.error);
        return;
    }

    user = result;

    render();

    document.getElementById("taskStatus").innerText =
        "Membership verified! 500 FROG received.";

}


async function saveExchange() {

    const selected =
        document.getElementById("exchangeSelect").value;

    const result = await api("/api/exchange", {
        exchange: selected
    });

    if (result.error) {
        alert(result.error);
        return;
    }

    user = result;

    render();

    document.getElementById("exchangeStatus").innerText =
        "Saved: " + selected;

}


async function loadRanking() {

    const data = await get("/api/leaderboard");

    let html = "";

    data.players.forEach((p, index) => {

        html += `
        <div class="item">
            <b>#${index+1} ${p.username || "Player"}</b>
            <span>${Number(p.coins).toLocaleString()} FROG</span>
        </div>
        `;

    });

    document.getElementById("ranking").innerHTML =
        html || "No players yet";

}


async function loadChart() {

    const data = await get("/api/history");

    if (!data.history) return;

    const points = data.history;

    const ctx = document.getElementById("chart");

    if (chart) chart.destroy();

    chart = new Chart(ctx, {

        type: "line",

        data: {

            labels: points.map(p => p.time),

            datasets: [{

                label: "FROG BALANCE",

                data: points.map(p => p.coins),

                borderWidth: 3,

                tension: 0.3,

                fill: false,

                segment: {
                    borderColor: context => {
                        const a = context.p0.parsed.y;
                        const b = context.p1.parsed.y;
                        return b >= a ? "#65ef82" : "#ff5353";
                    }
                }

            }]

        },

        options: {

            responsive: true,

            plugins: {
                legend: {
                    labels: {
                        color: "white"
                    }
                }
            },

            scales: {

                x: {
                    ticks: { color: "white" }
                },

                y: {
                    ticks: { color: "white" }
                }

            }

        }

    });

}


function showPage(name) {

    document.querySelectorAll(".page").forEach(p => {
        p.classList.remove("active");
    });

    document.getElementById(name).classList.add("active");

    if (name === "leaderboard") loadRanking();

    if (name === "home") loadChart();

}


refresh();

setInterval(refresh, 10000);

</script>

</body>
</html>
"""


# ==========================================
# AUTH DECORATOR
# ==========================================

def require_user():

    user = authenticated_user()

    if not user:
        return None, (jsonify({
            "error": "Telegram authentication failed"
        }), 401)

    uid = create_user(user)

    return uid, None


# ==========================================
# HOME
# ==========================================

@app.route("/")
def home():

    return render_template_string(HTML)


# ==========================================
# USER API
# ==========================================

@app.route("/api/me")
def me():

    uid, error = require_user()

    if error:
        return error

    return jsonify(user_data(uid))


# ==========================================
# TAP API
# ==========================================

@app.route("/api/tap", methods=["POST"])
def tap():

    uid, error = require_user()

    if error:
        return error

    update_energy(uid)

    con = db()
    cur = con.cursor()

    cur.execute("""
    SELECT * FROM users WHERE user_id=?
    """, (uid,))

    u = cur.fetchone()

    now = int(time.time())

    if u["energy"] <= 0:

        if now - u["last_slow_tap"] < 10:
            con.close()
            return jsonify({
                "error": "Wait 10 seconds before tapping again."
            })

        coins = u["coins"] + 1

        cur.execute("""
        UPDATE users
        SET coins=?, last_slow_tap=?
        WHERE user_id=?
        """, (coins, now, uid))

    else:

        multiplier = 5 if u["boost_until"] > now else 1

        reward = u["tap_power"] * multiplier

        coins = u["coins"] + reward

        cur.execute("""
        UPDATE users
        SET coins=?, energy=energy-1
        WHERE user_id=?
        """, (coins, uid))

    con.commit()
    con.close()

    add_history(uid, coins)

    return jsonify(user_data(uid))


# ==========================================
# UPGRADES
# ==========================================

@app.route("/api/buy", methods=["POST"])
def buy():

    uid, error = require_user()

    if error:
        return error

    data = request.get_json(silent=True) or {}

    upgrade = data.get("type")

    con = db()
    cur = con.cursor()

    u = cur.execute("""
    SELECT * FROM users WHERE user_id=?
    """, (uid,)).fetchone()

    coins = u["coins"]
    now = int(time.time())

    if upgrade == "power":

        cost = u["upgrade_cost"]

        if coins < cost:
            con.close()
            return jsonify({"error": "Not enough FROG"})

        cur.execute("""
        UPDATE users
        SET coins=coins-?,
            tap_power=tap_power+1,
            upgrade_cost=?
        WHERE user_id=?
        """, (cost, int(cost * 1.7), uid))

    elif upgrade == "energy":

        cost = u["energy_cost"]

        if coins < cost:
            con.close()
            return jsonify({"error": "Not enough FROG"})

        cur.execute("""
        UPDATE users
        SET coins=coins-?,
            max_energy=max_energy+100,
            energy=MIN(max_energy+100, energy+100),
            energy_cost=?
        WHERE user_id=?
        """, (cost, int(cost * 1.7), uid))

    elif upgrade == "boost":

        cost = 1000

        if coins < cost:
            con.close()
            return jsonify({"error": "Not enough FROG"})

        boost_until = max(now, u["boost_until"]) + 86400

        cur.execute("""
        UPDATE users
        SET coins=coins-?,
            boost_until=?
        WHERE user_id=?
        """, (cost, boost_until, uid))

    else:

        con.close()

        return jsonify({"error": "Invalid upgrade"})

    con.commit()
    con.close()

    updated = user_data(uid)

    add_history(uid, updated["coins"])

    return jsonify(updated)


# ==========================================
# CHANNEL TASK
# ==========================================

@app.route("/api/channel-task", methods=["POST"])
def channel_task():

    uid, error = require_user()

    if error:
        return error

    con = db()

    claimed = con.execute("""
    SELECT claimed FROM tasks
    WHERE user_id=? AND task_name='channel'
    """, (uid,)).fetchone()

    if claimed and claimed["claimed"]:
        con.close()
        return jsonify({
            "error": "You already claimed this reward."
        })

    try:

        member = bot.get_chat_member(
            CHANNEL,
            uid
        )

        if member.status not in [
            "member",
            "administrator",
            "creator"
        ]:

            con.close()

            return jsonify({
                "error": "Join the channel first."
            })

    except Exception:

        con.close()

        return jsonify({
            "error": "Could not verify membership. Check bot admin permissions."
        })

    con.execute("""
    INSERT OR REPLACE INTO tasks
    (user_id, task_name, claimed)
    VALUES (?, 'channel', 1)
    """, (uid,))

    con.execute("""
    UPDATE users
    SET coins=coins+500
    WHERE user_id=?
    """, (uid,))

    con.commit()
    con.close()

    updated = user_data(uid)

    add_history(uid, updated["coins"])

    return jsonify(updated)


# ==========================================
# EXCHANGE
# ==========================================

@app.route("/api/exchange", methods=["POST"])
def exchange():

    uid, error = require_user()

    if error:
        return error

    data = request.get_json(silent=True) or {}

    allowed = [
        "Binance",
        "OKX",
        "Bybit",
        "KuCoin",
        "Gate.io",
        "MEXC"
    ]

    selected = data.get("exchange")

    if selected not in allowed:
        return jsonify({
            "error": "Invalid exchange"
        })

    con = db()

    con.execute("""
    UPDATE users
    SET exchange=?
    WHERE user_id=?
    """, (selected, uid))

    con.commit()
    con.close()

    return jsonify(user_data(uid))


# ==========================================
# LEADERBOARD
# ==========================================

@app.route("/api/leaderboard")
def leaderboard():

    uid, error = require_user()

    if error:
        return error

    con = db()

    rows = con.execute("""
    SELECT user_id, username, coins
    FROM users
    ORDER BY coins DESC
    LIMIT 10
    """).fetchall()

    con.close()

    return jsonify({
        "players": [
            {
                "id": r["user_id"],
                "username": r["username"],
                "coins": r["coins"]
            }
            for r in rows
        ]
    })


# ==========================================
# HISTORY
# ==========================================

@app.route("/api/history")
def history():

    uid, error = require_user()

    if error:
        return error

    con = db()

    rows = con.execute("""
    SELECT coins, created
    FROM history
    WHERE user_id=?
    ORDER BY id DESC
    LIMIT 30
    """, (uid,)).fetchall()

    con.close()

    rows = list(reversed(rows))

    return jsonify({
        "history": [
            {
                "coins": r["coins"],
                "time": datetime.fromtimestamp(
                    r["created"]
                ).strftime("%H:%M")
            }
            for r in rows
        ]
    })


# ==========================================
# TELEGRAM BOT
# ==========================================

@bot.message_handler(commands=["start"])
def start(message):

    keyboard = types.InlineKeyboardMarkup()

    button = types.InlineKeyboardButton(
        "🐸 PLAY FROG COIN",
        web_app=types.WebAppInfo(
            url=WEBAPP_URL
        )
    )

    keyboard.add(button)

    bot.send_message(
        message.chat.id,
        """
🐸 Welcome to FROG COIN!

Tap the frog.
Earn FROG.
Upgrade your power.
Compete with other players!

Press PLAY to start.
        """,
        reply_markup=keyboard
    )


def start_bot():

    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30
    )


threading.Thread(
    target=start_bot,
    daemon=True
).start()


# ==========================================
# RUN
# ==========================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )