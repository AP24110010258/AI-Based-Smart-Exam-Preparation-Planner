import os, json, re, sqlite3
from datetime import date
from dotenv import load_dotenv
import streamlit as st
import bcrypt
from openai import OpenAI

# Optional for charts/editor
try:
    import pandas as pd
except:
    pd = None

# ---------------- CONFIG ----------------
DB_PATH = "database.db"
APP_KEY = "study_planner_secure_v1"

# ---------------- HELPERS ----------------
def extract_json(text: str) -> str:
    if not text:
        return ""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()

def clamp_int(x, lo, hi):
    try:
        v = int(x)
    except:
        v = lo
    return max(lo, min(hi, v))

def subject_progress_pct(s):
    total = max(1, int(s.get("totalUnits", 1)))
    done = int(s.get("unitsDone", 0))
    done = max(0, min(done, total))
    return round((done / total) * 100)

def parse_unit_range_from_title(title: str):
    if not title:
        return (None, None)
    m = re.search(r"Unit\s+(\d+)\s*-\s*(\d+)\s*:", title, re.IGNORECASE)
    if not m:
        return (None, None)
    return (int(m.group(1)), int(m.group(2)))

def find_subject_index(subjects, name: str):
    for idx, s in enumerate(subjects):
        if s.get("name") == name:
            return idx
    return None

def db():
    return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db():
    con = db()
    cur = con.cursor()
    cur.execute("""
      CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash BLOB NOT NULL,
        created_at TEXT NOT NULL
      )
    """)
    cur.execute("""
      CREATE TABLE IF NOT EXISTS user_data (
        user_id INTEGER PRIMARY KEY,
        subjects_json TEXT NOT NULL,
        plan_json TEXT NOT NULL,
        task_state_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
      )
    """)
    con.commit()
    con.close()

def register_user(username: str, password: str):
    username = username.strip()
    if not username:
        return (False, "Username required")
    if len(password) < 6:
        return (False, "Password must be at least 6 characters")

    pw_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())

    con = db()
    cur = con.cursor()
    try:
        cur.execute(
            "INSERT INTO users(username, password_hash, created_at) VALUES(?,?,?)",
            (username, pw_hash, str(date.today()))
        )
        con.commit()
        return (True, "Registered ✅ Now login.")
    except sqlite3.IntegrityError:
        return (False, "Username already exists")
    finally:
        con.close()

def login_user(username: str, password: str):
    con = db()
    cur = con.cursor()
    cur.execute("SELECT id, password_hash FROM users WHERE username = ?", (username.strip(),))
    row = cur.fetchone()
    con.close()
    if not row:
        return (False, "User not found", None)
    user_id, pw_hash = row
    if bcrypt.checkpw(password.encode("utf-8"), pw_hash):
        return (True, "Login success ✅", user_id)
    return (False, "Wrong password", None)

def load_user_data(user_id: int):
    con = db()
    cur = con.cursor()
    cur.execute("SELECT subjects_json, plan_json, task_state_json FROM user_data WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    con.close()
    if not row:
        return ([], [], {})  # empty default
    subjects = json.loads(row[0]) if row[0] else []
    plan = json.loads(row[1]) if row[1] else []
    task_state = json.loads(row[2]) if row[2] else {}
    return (subjects, plan, task_state)

def save_user_data(user_id: int, subjects, plan, task_state):
    now = str(date.today())
    con = db()
    cur = con.cursor()
    subjects_json = json.dumps(subjects, ensure_ascii=False)
    plan_json = json.dumps(plan, ensure_ascii=False)
    task_state_json = json.dumps(task_state, ensure_ascii=False)

    cur.execute("SELECT user_id FROM user_data WHERE user_id = ?", (user_id,))
    exists = cur.fetchone()

    if exists:
        cur.execute("""
          UPDATE user_data
          SET subjects_json=?, plan_json=?, task_state_json=?, updated_at=?
          WHERE user_id=?
        """, (subjects_json, plan_json, task_state_json, now, user_id))
    else:
        cur.execute("""
          INSERT INTO user_data(user_id, subjects_json, plan_json, task_state_json, updated_at)
          VALUES(?,?,?,?,?)
        """, (user_id, subjects_json, plan_json, task_state_json, now))
    con.commit()
    con.close()

# ---------------- APP SETUP ----------------
load_dotenv()
GROQ_API_KEY = st.secrets.get("GROQ_API_KEY", os.getenv("GROQ_API_KEY"))

st.set_page_config(page_title="Study Planner", page_icon="📚", layout="wide")
init_db()

# session defaults
if "auth" not in st.session_state:
    st.session_state.auth = {"logged_in": False, "user_id": None, "username": None}

if "subjects" not in st.session_state:
    st.session_state.subjects = []
if "plan" not in st.session_state:
    st.session_state.plan = []
if "task_state" not in st.session_state:
    st.session_state.task_state = {}

# Groq client (only if key exists)
client = None
if GROQ_API_KEY:
    client = OpenAI(api_key=GROQ_API_KEY, base_url="https://api.groq.com/openai/v1")

# ---------------- AUTH UI ----------------
st.title("📚 Study Planner (Always At Your Service)")

if not st.session_state.auth["logged_in"]:
    tabs = st.tabs(["Login", "Register"])

    with tabs[0]:
        st.subheader("Login")
        u = st.text_input("Username", key="login_user")
        p = st.text_input("Password", type="password", key="login_pass")
        if st.button("Login", type="primary"):
            ok, msg, uid = login_user(u, p)
            if ok:
                st.session_state.auth = {"logged_in": True, "user_id": uid, "username": u.strip()}
                # load user's saved data
                subjects, plan, task_state = load_user_data(uid)
                st.session_state.subjects = subjects
                st.session_state.plan = plan
                st.session_state.task_state = task_state
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

    with tabs[1]:
        st.subheader("Register")
        u2 = st.text_input("Choose username", key="reg_user")
        p2 = st.text_input("Choose password (min 6 chars)", type="password", key="reg_pass")
        if st.button("Create account"):
            ok, msg = register_user(u2, p2)
            if ok:
                st.success(msg)
            else:
                st.error(msg)

    st.info("Login/Register chesi app use cheyyi. Data automatically user-wise store avuthundi.")
    st.stop()

# ---------------- LOGGED IN UI ----------------
username = st.session_state.auth["username"]
user_id = st.session_state.auth["user_id"]

with st.sidebar:
    st.markdown(f"### 👤 {username}")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("💾 Save"):
            save_user_data(user_id, st.session_state.subjects, st.session_state.plan, st.session_state.task_state)
            st.success("Saved ✅")
    with c2:
        if st.button("Logout"):
            st.session_state.auth = {"logged_in": False, "user_id": None, "username": None}
            st.session_state.subjects = []
            st.session_state.plan = []
            st.session_state.task_state = {}
            st.rerun()

    st.divider()
    st.caption("Tip: Changes chesaka Save click cheyyi.")

# ---------------- SUBJECT ADD ----------------
with st.sidebar:
    st.header("Add Subject")
    name = st.text_input("Subject Name", key="sub_name")
    difficulty = st.selectbox("Difficulty (1-3)", [1, 2, 3], index=1, key="sub_diff")
    weakness = st.selectbox("Weakness (1-3)", [1, 2, 3], index=1, key="sub_weak")
    total_units = st.number_input("Total Units", min_value=1, value=10, key="sub_total")
    units_done = st.number_input("Units Done", min_value=0, max_value=int(total_units), value=0, key="sub_done")
    exam_date = st.date_input("Exam Date", value=date.today(), key="sub_exam")

    if st.button("Add Subject", type="primary"):
        if not name.strip():
            st.error("Subject name required")
        else:
            st.session_state.subjects.append({
                "name": name.strip(),
                "difficulty": int(difficulty),
                "weakness": int(weakness),
                "totalUnits": int(total_units),
                "unitsDone": int(units_done),
                "examDate": str(exam_date)
            })
            st.success("Added ✅")

    if st.button("Clear Subjects + Plan"):
        st.session_state.subjects = []
        st.session_state.plan = []
        st.session_state.task_state = {}
        st.warning("Cleared (remember to Save)")

# ---------------- MAIN LAYOUT ----------------
left, right = st.columns([1.35, 1])

with left:
    st.subheader("Subjects & Progress")

    if not st.session_state.subjects:
        st.info("No subjects yet.")
    else:
        pcts = [subject_progress_pct(s) for s in st.session_state.subjects]
        avg_pct = round(sum(pcts) / max(1, len(pcts)))
        st.metric("Avg Progress", f"{avg_pct}%")
        st.progress(avg_pct / 100)

        st.markdown("### Edit Progress (Units Done)")
        rows = []
        for s in st.session_state.subjects:
            rows.append({
                "Subject": s["name"],
                "Total Units": int(s["totalUnits"]),
                "Units Done": int(s["unitsDone"]),
                "Exam Date": s["examDate"],
                "Progress %": subject_progress_pct(s),
            })

        if pd:
            df = pd.DataFrame(rows)
            edited = st.data_editor(
                df,
                use_container_width=True,
                hide_index=True,
                disabled=["Subject", "Total Units", "Exam Date", "Progress %"],
                key="progress_editor",
            )
            for idx in range(len(st.session_state.subjects)):
                total = int(st.session_state.subjects[idx]["totalUnits"])
                new_done = clamp_int(edited.loc[idx, "Units Done"], 0, total)
                st.session_state.subjects[idx]["unitsDone"] = new_done

        st.markdown("### Progress Graph")
        if pd:
            chart_df = pd.DataFrame({
                "Subject": [s["name"] for s in st.session_state.subjects],
                "Progress %": [subject_progress_pct(s) for s in st.session_state.subjects],
            }).set_index("Subject")
            st.bar_chart(chart_df, use_container_width=True)

with right:
    st.subheader("Generate Plan (AI)")
    if not GROQ_API_KEY:
        st.error("GROQ_API_KEY missing in .env. AI plan won't work.")
    elif client is None:
        st.error("AI client not initialized.")
    else:
        daily_hours = st.number_input("Daily hours", min_value=1, max_value=16, value=4, key="ai_hours")
        days_to_generate = st.number_input("Days", min_value=1, max_value=60, value=7, key="ai_days")

        if st.button("AI Generate Plan"):
            if not st.session_state.subjects:
                st.error("Add at least one subject first.")
            else:
                prompt = f"""
You are an AI study planner.

Return RAW JSON ONLY (no markdown, no backticks, no explanation).

Schema:
{{
  "plan": [
    {{
      "date": "YYYY-MM-DD",
      "tasks": [
        {{
          "subject": "subject name from input",
          "title": "Unit <start>-<end>: <Study/Notes/Practice/Revision> + <Deliverable>",
          "hours": 1,
          "tips": ["tip1","tip2"]
        }}
      ]
    }}
  ]
}}

Rules:
- Generate exactly {int(days_to_generate)} days starting from {date.today()}.
- Total hours PER DAY must sum EXACTLY to {int(daily_hours)}.
- Use only subject names from input.
- Prioritize nearer exam dates.
- Remaining units = totalUnits - unitsDone (don't assign completed units).
- Title MUST include unit range like "Unit 4-4:".

INPUT SUBJECTS JSON:
{json.dumps(st.session_state.subjects, ensure_ascii=False)}
"""
                try:
                    r = client.chat.completions.create(
                        model="llama-3.3-70b-versatile",
                        messages=[{"role": "user", "content": prompt}],
                        temperature=0.2,
                    )
                    text = r.choices[0].message.content
                    cleaned = extract_json(text)
                    data = json.loads(cleaned)
                    st.session_state.plan = data.get("plan", [])

                    # init task_state for new plan
                    for d in st.session_state.plan:
                        day_str = d.get("date", "")
                        for i, t in enumerate(d.get("tasks", [])):
                            subj = t.get("subject", "General")
                            title = t.get("title", "")
                            u1, u2 = parse_unit_range_from_title(title)
                            if u1 is None:
                                u1, u2 = 1, 1
                            t["unitStart"] = u1
                            t["unitEnd"] = u2
                            tid = f"{day_str}__{subj}__{i}__{u1}-{u2}"
                            t["id"] = tid

                            subtasks = ["Concepts", "Notes", "MCQs", "PYQs"]
                            if tid not in st.session_state.task_state:
                                st.session_state.task_state[tid] = {
                                    "subtasks": {label: False for label in subtasks},
                                    "applied": False,
                                }

                    st.success("Plan generated ✅ (remember to Save)")
                except Exception as e:
                    st.error("AI failed / JSON parse issue. Raw output below:")
                    st.code(text if "text" in locals() else "")
                    st.caption(str(e))

# ---------------- PLAN OUTPUT WITH CHECKBOXES ----------------
st.divider()
st.subheader("Plan Output (Tick boxes → progress updates)")

def apply_completion_if_needed(task):
    tid = task.get("id")
    if not tid:
        return
    state = st.session_state.task_state.get(tid)
    if not state:
        return

    done_all = all(state["subtasks"].values())
    if done_all and not state["applied"]:
        subj_name = task.get("subject", "")
        si = find_subject_index(st.session_state.subjects, subj_name)
        if si is not None:
            unit_start = int(task.get("unitStart", 1))
            unit_end = int(task.get("unitEnd", unit_start))
            delta = max(1, unit_end - unit_start + 1)

            total = int(st.session_state.subjects[si]["totalUnits"])
            current = int(st.session_state.subjects[si]["unitsDone"])
            st.session_state.subjects[si]["unitsDone"] = min(total, current + delta)

        state["applied"] = True

if st.session_state.plan:
    for day in st.session_state.plan:
        day_date = day.get("date", "")
        with st.expander(f"📅 {day_date}", expanded=True):
            tasks = day.get("tasks", [])
            if not tasks:
                st.info("No tasks")
                continue

            for t in tasks:
                tid = t.get("id")
                subj = t.get("subject", "General")
                title = t.get("title", "")
                hrs = t.get("hours", 0)
                u1 = t.get("unitStart", "?")
                u2 = t.get("unitEnd", "?")

                # guard
                if tid not in st.session_state.task_state:
                    st.session_state.task_state[tid] = {
                        "subtasks": {k: False for k in ["Concepts", "Notes", "MCQs", "PYQs"]},
                        "applied": False
                    }

                done_all = all(st.session_state.task_state[tid]["subtasks"].values())

                c1, c2, c3 = st.columns([1.35, 0.2, 0.25])
                with c1:
                    st.markdown(f"**{subj}** — Unit {u1}-{u2}: {title}")
                with c2:
                    st.markdown(f"**{hrs}h**")
                with c3:
                    st.markdown("✅ Done" if done_all else "⬜ Pending")

                st.caption("Tick subtasks")
                labels = list(st.session_state.task_state[tid]["subtasks"].keys())
                cols = st.columns(min(4, len(labels)))

                for j, label in enumerate(labels):
                    with cols[j % len(cols)]:
                        key = f"cb__{tid}__{label}"
                        cur = st.session_state.task_state[tid]["subtasks"][label]
                        newv = st.checkbox(label, value=cur, key=key)
                        st.session_state.task_state[tid]["subtasks"][label] = newv

                apply_completion_if_needed(t)

                tips = t.get("tips", [])
                if tips:
                    st.caption("Tips: " + ", ".join(tips))
                st.divider()
else:
    st.info("Generate plan to see output.")