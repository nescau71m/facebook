import os
import json
import requests
from flask import Flask, render_template, request, redirect, url_for, session
from flask_session import Session
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime
import smtplib
from email.mime.text import MIMEText

app = Flask(__name__)
app.secret_key = "segredo_super_forte"
app.config["SESSION_TYPE"] = "filesystem"
Session(app)

AGENDA_FILE = "agenda.json"

# ----------------- Funções de agenda -----------------
def load_agenda():
    if not os.path.exists(AGENDA_FILE):
        return []
    with open(AGENDA_FILE, "r") as f:
        return json.load(f)

def save_agenda(data):
    with open(AGENDA_FILE, "w") as f:
        json.dump(data, f, indent=4)

# ----------------- Config Facebook OAuth -----------------
FB_APP_ID = "SEU_APP_ID"
FB_APP_SECRET = "SEU_APP_SECRET"
FB_REDIRECT_URI = "http://localhost:5000/callback"
FB_SCOPE = "pages_manage_posts,pages_read_engagement,pages_show_list"

# ----------------- Função para postar -----------------
def post_to_facebook(post, page_id, page_token):
    try:
        if post["type"] == "text":
            url = f"https://graph.facebook.com/{page_id}/feed"
            data = {"access_token": page_token, "message": post["text"]}
            response = requests.post(url, data=data)

        elif post["type"] == "image":
            url = f"https://graph.facebook.com/{page_id}/photos"
            data = {"access_token": page_token, "message": post["text"]}
            files = {"source": open(post["file"], "rb")}
            response = requests.post(url, data=data, files=files)

        elif post["type"] == "video":
            url = f"https://graph.facebook.com/{page_id}/videos"
            data = {"access_token": page_token, "description": post["text"]}
            files = {"source": open(post["file"], "rb")}
            response = requests.post(url, data=data, files=files)

        return {"success": True, "response": response.json()}
    except Exception as e:
        return {"success": False, "error": str(e)}

# ----------------- Relatório por e-mail -----------------
def enviar_relatorio(email_destino, assunto, corpo):
    smtp_server = "smtp.gmail.com"
    smtp_port = 587
    smtp_user = "SEU_EMAIL@gmail.com"
    smtp_pass = "SUA_SENHA_APP"  # App password Gmail

    msg = MIMEText(corpo)
    msg['Subject'] = assunto
    msg['From'] = smtp_user
    msg['To'] = email_destino

    server = smtplib.SMTP(smtp_server, smtp_port)
    server.starttls()
    server.login(smtp_user, smtp_pass)
    server.send_message(msg)
    server.quit()

# ----------------- Scheduler por turnos -----------------
scheduler = BackgroundScheduler()
relatorio_dia = []

def turno_trabalho(turno):
    global relatorio_dia
    agenda = load_agenda()
    user_pages = session.get("pages", [])
    if not user_pages:
        print("Nenhuma página encontrada.")
        return

    page = user_pages[0]  # primeira página do usuário
    relatorio_turno = []

    for post in agenda:
        # Verifica se o post é para o turno atual e ainda não foi postado
        if post.get("done_turno") != turno:
            result = post_to_facebook(post, page["id"], page["access_token"])
            relatorio_turno.append({
                "text": post["text"],
                "type": post["type"],
                "success": result.get("success"),
                "response": result.get("response") if result.get("success") else result.get("error")
            })
            post["done_turno"] = turno

    save_agenda(agenda)
    relatorio_dia.extend(relatorio_turno)
    print(f"Turno {turno} finalizado, {len(relatorio_turno)} posts processados.")

def gerar_relatorio_final():
    global relatorio_dia
    corpo = "Relatório diário de posts:\n\n"
    for item in relatorio_dia:
        corpo += f"Tipo: {item['type']}\nTexto: {item['text']}\nSucesso: {item['success']}\nResposta/Erro: {item['response']}\n\n"
    enviar_relatorio("nescaunescau71@gmail.com", "Relatório diário de posts", corpo)
    relatorio_dia = []
    print("Relatório enviado com sucesso.")

# Adicionando jobs para turnos fixos
scheduler.add_job(lambda: turno_trabalho("manha"), 'cron', hour=8, minute=0)
scheduler.add_job(lambda: turno_trabalho("meio_dia"), 'cron', hour=12, minute=0)
scheduler.add_job(lambda: turno_trabalho("noite"), 'cron', hour=20, minute=0)
scheduler.add_job(gerar_relatorio_final, 'cron', hour=20, minute=59)

scheduler.start()

# ----------------- Rotas Flask -----------------
@app.route("/")
def index():
    agenda = load_agenda()
    user = session.get("user")
    pages = session.get("pages", [])
    return render_template("index.html", agenda=agenda, user=user, pages=pages)

@app.route("/login")
def login():
    fb_auth_url = (
        "https://www.facebook.com/v18.0/dialog/oauth"
        f"?client_id={FB_APP_ID}"
        f"&redirect_uri={FB_REDIRECT_URI}"
        f"&scope={FB_SCOPE}"
    )
    return redirect(fb_auth_url)

@app.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        return "Erro: nenhum código recebido.", 400

    token_url = (
        "https://graph.facebook.com/v18.0/oauth/access_token"
        f"?client_id={FB_APP_ID}"
        f"&redirect_uri={FB_REDIRECT_URI}"
        f"&client_secret={FB_APP_SECRET}"
        f"&code={code}"
    )
    token_resp = requests.get(token_url).json()
    access_token = token_resp.get("access_token")
    if not access_token:
        return f"Erro ao obter token: {token_resp}", 400

    session["access_token"] = access_token

    user_info = requests.get(
        "https://graph.facebook.com/me?fields=id,name",
        params={"access_token": access_token}
    ).json()
    session["user"] = user_info

    pages_resp = requests.get(
        "https://graph.facebook.com/me/accounts",
        params={"access_token": access_token}
    ).json()
    session["pages"] = pages_resp.get("data", [])

    return redirect(url_for("index"))

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/new", methods=["POST"])
def new_post():
    post_type = request.form.get("type")
    text = request.form.get("text")
    file_path = None

    if "file" in request.files:
        uploaded = request.files["file"]
        if uploaded.filename != "":
            os.makedirs("static/uploads", exist_ok=True)
            file_path = os.path.join("static/uploads", uploaded.filename)
            uploaded.save(file_path)

    agenda = load_agenda()
    agenda.append({
        "type": post_type,
        "text": text,
        "file": file_path,
        "done_turno": None
    })
    save_agenda(agenda)
    return redirect(url_for("index"))

# ----------------- Main -----------------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
