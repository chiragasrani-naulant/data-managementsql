"""Hinara Kova production tracker (Vercel + Postgres).
Env vars: DATABASE_URL (database), APP_PASSWORD (website password)."""
import os
import psycopg
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse
from flask import Flask, request, redirect, url_for, flash, render_template_string

STATUS = ["Cutting", "Sewing", "Finishing", "Completed"]
app = Flask(__name__)
app.secret_key = os.environ.get("APP_PASSWORD") or os.urandom(24)


@app.before_request
def guard():
    password = os.environ.get("APP_PASSWORD")
    auth = request.authorization
    if not password or not auth or auth.password != password:
        return "Password required", 401, {"WWW-Authenticate": 'Basic realm="Hinara Kova"'}
    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and urlparse(origin).netloc != request.host:
        return "Blocked", 403


def run(query, params=()):
    query = query.replace("?", "%s").replace(" COLLATE NOCASE", "")
    with psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else []


def setup():
    run("CREATE EXTENSION IF NOT EXISTS citext")
    run("""CREATE TABLE IF NOT EXISTS production (order_id SERIAL PRIMARY KEY,
        garment TEXT NOT NULL, fabric TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
        status TEXT NOT NULL, assigned_to CITEXT NOT NULL)""")
    run("CREATE TABLE IF NOT EXISTS workers (name CITEXT PRIMARY KEY, left_date TEXT)")
    run("""CREATE TABLE IF NOT EXISTS attendance (name CITEXT, day TEXT, status TEXT,
        PRIMARY KEY (name, day))""")
    run("""CREATE TABLE IF NOT EXISTS history (id SERIAL PRIMARY KEY,
        worker CITEXT, order_id INTEGER, garment TEXT, day TEXT, note TEXT)""")


def today():
    # Vercel runs on UTC, so use India time
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()


@app.template_filter("nice")
def nice(day):
    return datetime.strptime(day, "%Y-%m-%d").strftime("%d-%m-%Y") if day else "-"


def log(worker, oid, garment, note):
    run("INSERT INTO history (worker, order_id, garment, day, note) VALUES (?,?,?,?,?)",
        (worker, oid, garment, today(), note))


def active():
    return [r[0] for r in run("SELECT name FROM workers WHERE left_date IS NULL ORDER BY name")]


def marks(day):
    return {n.lower(): s for n, s in run("SELECT name, status FROM attendance WHERE day=?", (day,))}


def pending(name):
    return run("SELECT * FROM production WHERE assigned_to=? COLLATE NOCASE AND status!='Completed'", (name,))


BASE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Hinara Kova</title><style>
:root{--bg:#eef1f4;--card:#fff;--ink:#17233f;--line:#c9d1dd;--thread:#b4235a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif}
header{background:var(--ink);color:#fff;padding:18px 20px;border-bottom:3px dashed var(--thread)}
header b{font:700 26px Georgia,serif;margin-right:28px}header a{color:#fff;margin-right:18px}
main{max-width:1000px;margin:auto;padding:20px}h2{font:700 20px Georgia,serif;margin:26px 0 10px}
.box{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:14px;overflow-x:auto}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px;border-bottom:1px solid var(--line)}
form{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0}
input,select,button{font:inherit;padding:6px 9px;border:1px solid var(--line);border-radius:4px}
input[type=number]{width:90px}button{background:var(--ink);color:#fff;cursor:pointer}
button.red{background:var(--thread)}.msg{border-left:4px solid var(--thread);background:#fff;padding:10px;margin-bottom:8px}
a{color:var(--thread)}
</style></head><body><header><b>Hinara Kova</b><a href="/all">View all</a><a href="/">Orders</a><a href="/workers">Workers</a>
<a href="/attendance">Attendance</a></header><main>
{% for m in get_flashed_messages() %}<div class="msg">{{m}}</div>{% endfor %}
"""
END = "</main></body></html>"

ORDERS = BASE + """
<p>Total units: <b>{{total}}</b> | Completed: <b>{{done}}</b> | In progress: <b>{{total-done}}</b></p>
<h2>Add new garment</h2><div class="box"><form method="post" action="/add">
<input name="garment" placeholder="Garment" required><input name="fabric" placeholder="Fabric" required>
<input name="qty" type="number" min="1" placeholder="Qty" required>
<select name="status">{% for s in statuses %}<option>{{s}}</option>{% endfor %}</select>
<select name="who" required><option value="">Assign to</option>
{% for w in workers %}<option value="{{w}}">{{w}} ({{att.get(w.lower(),'Not marked')}})</option>{% endfor %}</select>
<label><input type="checkbox" name="anyway"> assign even if absent</label><button>Add order</button></form></div>
<h2>Orders</h2><div class="box"><form>
<input name="q" value="{{q}}" placeholder="Search garment">
<select name="f"><option value="">All orders</option>
{% for s in ['Pending']+statuses %}<option {{'selected' if f==s}}>{{s}}</option>{% endfor %}</select>
<button>Filter</button></form>
<table><tr><th>ID</th><th>Garment</th><th>Fabric</th><th>Assigned to</th><th>Qty and status</th><th></th></tr>
{% for o in orders %}<tr><td>{{o[0]}}</td><td>{{o[1]}}</td><td>{{o[2]}}</td><td>{{o[5]}}</td>
<td><form method="post" action="/update/{{o[0]}}"><input name="qty" type="number" min="1" value="{{o[3]}}" required>
<select name="status">{% for s in statuses %}<option {{'selected' if o[4]==s}}>{{s}}</option>{% endfor %}</select>
<select name="who"><option value="">Same worker</option>{% for w in workers %}<option>{{w}}</option>{% endfor %}</select>
<button>Save</button></form></td>
<td><form method="post" action="/delete/{{o[0]}}" onsubmit="return confirm('Delete this order?')">
<button class="red">Delete</button></form></td></tr>
{% else %}<tr><td colspan="6">No orders found. Add one above.</td></tr>{% endfor %}</table></div>
<h2>Team workload</h2><div class="box">{% for n,c,u in load %}<div>{{n}}: {{c}} pending orders, {{u}} units</div>
{% else %}No pending work.{% endfor %}</div>""" + END

WORKERS = BASE + """
<h2>Add worker</h2><div class="box"><form method="post" action="/worker/add">
<input name="name" placeholder="Worker name" required><button>Add worker</button></form></div>
<h2>Workers</h2><div class="box"><table><tr><th>Name</th><th>Today</th><th>Current tasks</th><th>Actions</th></tr>
{% for p in people %}<tr><td><a href="{{url_for('history', name=p.name)}}">{{p.name}}</a></td>
<td>{{'Job left ' + (p.left|nice) if p.left else p.today}}</td>
<td>{% for o in p.tasks %}#{{o[0]}} {{o[1]}} ({{o[4]}})<br>{% else %}None{% endfor %}</td><td>
<form method="post" action="/worker/rename"><input type="hidden" name="old" value="{{p.name}}">
<input name="new" placeholder="New name" required><button>Rename</button></form>
<form method="post" action="/worker/{{'rejoin' if p.left else 'left'}}"><input type="hidden" name="name" value="{{p.name}}">
{% if p.left %}<button>Rejoin</button>{% else %}<input type="date" name="day" value="{{now}}" required>
<button class="red">Mark job left</button>{% endif %}</form></td></tr>
{% else %}<tr><td colspan="4">No workers yet. Add one above.</td></tr>{% endfor %}</table></div>
<h2>Transfer pending work</h2><div class="box"><form method="post" action="/transfer">
<select name="order" required><option value="">Which work?</option>
{% for p in people if p.tasks %}<option value="all:{{p.name}}">All pending work of {{p.name}}</option>
{% for o in p.tasks %}<option value="{{o[0]}}">#{{o[0]}} {{o[1]}} ({{p.name}})</option>{% endfor %}{% endfor %}</select>
<select name="new" required><option value="">New worker</option>{% for w in workers %}<option>{{w}}</option>{% endfor %}</select>
<button>Transfer</button></form></div>""" + END

ATTENDANCE = BASE + """
<h2>Attendance</h2><div class="box"><form><input type="date" name="day" value="{{day}}"><button>Show date</button></form></div>
<h2>{{day|nice}}</h2><div class="box"><form method="post"><input type="hidden" name="day" value="{{day}}">
<table><tr><th>Worker</th><th>Saved</th><th>Absent?</th></tr>
{% for name,left in rows %}<tr><td>{{name}}</td>
{% if left and day >= left %}<td>Job left</td><td></td>{% else %}<td>{{att.get(name.lower(),'Not marked')}}</td>
<td><input type="checkbox" name="absent" value="{{name}}" {{'checked' if att.get(name.lower())=='Absent'}}>
<input type="hidden" name="listed" value="{{name}}"></td>{% endif %}</tr>{% endfor %}</table>
<button>Save attendance</button></form></div>""" + END

HISTORY = BASE + """
<h2>{{name}}</h2>{% if left %}<p>Job left: {{left|nice}}</p>{% endif %}
<h2>Task history</h2><div class="box">{% for oid,g,note,d in tasks %}<div>#{{oid}} {{g}} - {{note}} ({{d|nice}})</div>
{% else %}No tasks yet.{% endfor %}</div>
<h2>Attendance</h2><div class="box">{% for d,s in days %}<div>{{d|nice}}: {{s}}</div>
{% else %}Nothing marked yet.{% endfor %}</div>""" + END


ALL = BASE + """
<h2>Summary ({{day|nice}})</h2><div class="box">Total units: <b>{{orders|sum(attribute=3)}}</b> |
Pending orders: <b>{{orders|rejectattr(4,'equalto','Completed')|list|length}}</b> | Workers: <b>{{people|length}}</b></div>
{% for s in statuses %}<h2>{{s}}</h2><div class="box"><table><tr><th>ID</th><th>Garment</th><th>Fabric</th><th>Qty</th><th>Worker</th></tr>
{% for o in orders if o[4]==s %}<tr><td>{{o[0]}}</td><td>{{o[1]}}</td><td>{{o[2]}}</td><td>{{o[3]}}</td><td>{{o[5]}}</td></tr>
{% else %}<tr><td colspan="5">Nothing in this stage.</td></tr>{% endfor %}</table></div>{% endfor %}
<h2>Workers</h2><div class="box"><table><tr><th>Name</th><th>Today</th><th>Current tasks</th><th>Last task</th></tr>
{% for p in people %}<tr><td><a href="{{url_for('history', name=p.name)}}">{{p.name}}</a></td>
<td>{{'Job left ' + (p.left|nice) if p.left else p.today}}</td>
<td>{% for o in p.tasks %}#{{o[0]}} {{o[1]}} ({{o[4]}})<br>{% else %}None{% endfor %}</td>
<td>{% for l in p.last %}#{{l[0]}} {{l[1]}} ({{l[2]}}, {{l[3]|nice}}){% else %}None{% endfor %}</td></tr>
{% else %}<tr><td colspan="4">No workers yet.</td></tr>{% endfor %}</table></div>""" + END


@app.route("/all")
def view_all():
    att = marks(today())
    people = [{"name": n, "left": d, "today": att.get(n.lower(), "Not marked"), "tasks": pending(n),
               "last": run("SELECT order_id, garment, note, day FROM history "
                           "WHERE worker=? ORDER BY id DESC LIMIT 1", (n,))}
              for n, d in run("SELECT name, left_date FROM workers ORDER BY name")]
    return render_template_string(ALL, day=today(), statuses=STATUS, people=people,
                                  orders=run("SELECT * FROM production ORDER BY order_id"))


@app.route("/")
def home():
    q, f = request.args.get("q", ""), request.args.get("f", "")
    sql, params = "SELECT * FROM production WHERE garment ILIKE ?", [f"%{q}%"]
    if f == "Pending":
        sql += " AND status!='Completed'"
    elif f:
        sql += " AND status=?"
        params.append(f)
    return render_template_string(
        ORDERS, orders=run(sql, params), q=q, f=f, statuses=STATUS, workers=active(), att=marks(today()),
        total=run("SELECT SUM(quantity) FROM production")[0][0] or 0,
        done=run("SELECT SUM(quantity) FROM production WHERE status='Completed'")[0][0] or 0,
        load=run("SELECT assigned_to, COUNT(*), SUM(quantity) FROM production "
                 "WHERE status!='Completed' GROUP BY assigned_to"))


@app.post("/add")
def add():
    g, f = request.form["garment"].strip(), request.form["fabric"].strip()
    q = request.form.get("qty", 0, type=int)
    s, who = request.form["status"], request.form["who"]
    if not g or not f or q <= 0 or s not in STATUS or who not in active():
        flash("Enter garment, fabric, a quantity above 0 and a worker.")
    elif marks(today()).get(who.lower()) == "Absent" and "anyway" not in request.form:
        flash(f"{who} is absent today. Tick 'assign even if absent' or pick someone else.")
    else:
        run("INSERT INTO production (garment, fabric, quantity, status, assigned_to) VALUES (?,?,?,?,?)",
            (g, f, q, s, who))
        if s == "Completed":
            log(who, run("SELECT MAX(order_id) FROM production")[0][0], g, "Completed")
        flash("Order added.")
    return redirect("/")


@app.post("/update/<int:oid>")
def update(oid):
    found = run("SELECT garment, status, assigned_to FROM production WHERE order_id=?", (oid,))
    q = request.form.get("qty", 0, type=int)
    new, chosen = request.form["status"], request.form["who"]
    if not found or q <= 0 or new not in STATUS:
        flash("Order not found or invalid quantity.")
        return redirect("/")
    garment, old, current = found[0]
    who = chosen if chosen in active() else current
    left = run("SELECT left_date FROM workers WHERE name=?", (current,))
    if old == "Completed" and new != old and who == current and left and left[0][0]:
        flash(f"{current} has left the job. Choose a new worker and save again.")
        return redirect("/")
    if old == "Completed" and new != old:
        run("DELETE FROM history WHERE order_id=? AND note='Completed'", (oid,))
    if who.lower() != current.lower() and old != "Completed":
        log(current, oid, garment, f"Moved to {who}")
    run("UPDATE production SET quantity=?, status=?, assigned_to=? WHERE order_id=?", (q, new, who, oid))
    if new == "Completed" and old != new:
        log(who, oid, garment, "Completed")
    flash("Order updated.")
    return redirect("/")


@app.post("/delete/<int:oid>")
def delete(oid):
    run("DELETE FROM production WHERE order_id=?", (oid,))
    flash("Order deleted.")
    return redirect("/")


@app.route("/workers")
def workers():
    att = marks(today())
    people = [{"name": n, "left": d, "today": att.get(n.lower(), "Not marked"), "tasks": pending(n)}
              for n, d in run("SELECT name, left_date FROM workers ORDER BY name")]
    return render_template_string(WORKERS, people=people, workers=active(), now=today())


@app.post("/worker/<action>")
def worker(action):
    form = request.form
    if action == "add" and form["name"].strip():
        try:
            run("INSERT INTO workers (name) VALUES (?)", (form["name"].strip(),))
            flash("Worker added.")
        except psycopg.IntegrityError:
            flash("This name already exists.")
    elif action == "rename" and form["new"].strip():
        old, new = form["old"], form["new"].strip()
        try:
            run("UPDATE workers SET name=? WHERE name=?", (new, old))
            run("UPDATE production SET assigned_to=? WHERE assigned_to=? COLLATE NOCASE", (new, old))
            run("UPDATE attendance SET name=? WHERE name=?", (new, old))
            run("UPDATE history SET worker=? WHERE worker=?", (new, old))
            flash("Name updated.")
        except psycopg.IntegrityError:
            flash("This name already exists.")
    elif action == "left":
        run("UPDATE workers SET left_date=? WHERE name=?", (form["day"], form["name"]))
        flash(f"{form['name']} marked as job left." +
              (" Transfer their pending work below." if pending(form["name"]) else ""))
    elif action == "rejoin":
        run("UPDATE workers SET left_date=NULL WHERE name=?", (form["name"],))
        flash(f"{form['name']} is active again.")
    return redirect("/workers")


@app.post("/transfer")
def transfer():
    pick, new = request.form["order"], request.form["new"]
    if pick.startswith("all:"):
        orders = pending(pick[4:])
    else:
        orders = run("SELECT * FROM production WHERE order_id=? AND status!='Completed'", (pick,))
    if new not in active() or not orders or any(o[5].lower() == new.lower() for o in orders):
        flash("Choose pending work and a different worker.")
    else:
        for o in orders:
            run("UPDATE production SET assigned_to=? WHERE order_id=?", (new, o[0]))
            log(o[5], o[0], o[1], f"Moved to {new}")
        flash(f"Work assigned to {new}.")
    return redirect("/workers")


@app.route("/attendance", methods=["GET", "POST"])
def attendance():
    if request.method == "POST":
        day = request.form["day"]
        absent = request.form.getlist("absent")
        for n in request.form.getlist("listed"):
            run("INSERT INTO attendance VALUES (?,?,?) "
                "ON CONFLICT (name, day) DO UPDATE SET status=EXCLUDED.status",
                (n, day, "Absent" if n in absent else "Present"))
        flash(f"Attendance saved ({nice(day)}).")
        busy = [n for n in absent if pending(n)]
        if busy:
            flash(f"Absent with pending work: {', '.join(busy)}. Transfer it on the Workers page if needed.")
        return redirect(url_for("attendance", day=day))
    day = request.args.get("day") or today()
    return render_template_string(ATTENDANCE, day=day, att=marks(day),
                                  rows=run("SELECT name, left_date FROM workers ORDER BY name"))


@app.route("/history")
def history():
    name = request.args.get("name", "")
    left = run("SELECT left_date FROM workers WHERE name=?", (name,))
    return render_template_string(
        HISTORY, name=name, left=left[0][0] if left else None,
        tasks=run("SELECT order_id, garment, note, day FROM history WHERE worker=? ORDER BY id", (name,)),
        days=run("SELECT day, status FROM attendance WHERE name=? ORDER BY day", (name,)))


setup()
if __name__ == "__main__":
    app.run(debug=False)
