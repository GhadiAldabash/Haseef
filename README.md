<div align="center">

<img src="assets/banner.png" alt="Haseef: Your team forgets. Haseef doesn't. A Saudi AI agent for Zoom meetings" width="100%">

<br><br>

<img src="assets/stack.png" alt="Python, Docker, Zoom Meeting SDK, GPT-Live, GPT-6 Sol, GPT-6 Luna, Supabase, HTML, CSS, JavaScript" width="90%">

<br>

**Has your team ever agreed on something it had already decided against?**<br>
Haseef sits in the meeting, answers when you call its name, and tells you what everyone missed.

</div>

## 💡 Why we built it

- **Decisions get lost.** A day later, nobody remembers who agreed or why.
- **Broken rules go unnoticed.** A team can approve something its own policies forbid.
- **Someone always takes the notes** instead of joining the discussion.

**Who it's for:** Saudi companies that have written policies and make decisions in Zoom meetings. The person running the meeting is the main user.

<div align="center">

## 🎬 Demo

<a href="assets/haseef_demo.mp4"><img src="assets/demo.png" alt="Watch the demo: Haseef in a real Zoom meeting" width="85%"></a>

<sub>56 seconds, in Arabic. The scenario is scripted, Haseef's replies are real.</sub>

## ⚙️ How it works

<img src="assets/how.png" alt="1. Joins the Zoom call. 2. Answers when called, from company files. 3. Reports, checking the meeting against policies. 4. Remembers approved decisions in the next meeting." width="95%">

</div>

### One Haseef, two agents

| | Agent 1: the voice | Agent 2: the report |
|---|---|---|
| **When** | During the meeting | Starts by itself when the meeting ends |
| **Model** | GPT-Live 1.2, with GPT-6 Luna to search the files | GPT-6 Sol |
| **Does** | Listens, stays quiet, answers in Saudi dialect when called | Pulls out decisions, reasons, tasks and objections, then checks them against policies |
| **Uses** | 14 company files, 8 Saudi legal files, approved decisions | The transcript, 14 company files, approved decisions |

```mermaid
flowchart LR
  P[Pop-up<br>topic, decision, consent] --> S[server.py]
  S --> A[Agent 1<br>haseef.py]
  Z[Zoom meeting] <--> A
  A <--> G[GPT-Live and Luna]
  A --> T[Transcript<br>with names and times]
  T --> R[Agent 2<br>report.py]
  R <--> O[GPT-6 Sol]
  R --> W[Report<br>web page and Word]
  W --> H{Host decides}
  H -->|approved| D[(Supabase)]
  D -->|next meeting| S
```

### How it knows who said what

Zoom gives us each person's audio separately, with their name. GPT-Live turns the speech into text with timing. Our code matches the two, so every line in the transcript has the right name and time. We save the text, not the audio.

### How it remembers

Every decision starts as pending. The host approves or rejects it, and that choice is final. Only approved decisions go into the next meeting. In our test, Haseef recalled the one we approved, and said it had no approved decision about the one we rejected.

## 🔎 What it caught

Our test meeting broke rules that nobody in the room pointed out:

<div align="center">

<img src="assets/caught.png" alt="Three examples: launching at 85% when an earlier decision requires 90%, too few unanswerable test questions, and a yearly cost that needs a second quote" width="95%">

</div>

## 🧗 The hard parts

| The problem | What we built |
|---|---|
| **Knowing when to stay quiet** | Haseef pauses when someone talks over it, drops its answer if they call its name, and carries on if they don't |
| **Slow answers** | A short summary answers common questions right away. Only detailed ones search the files |
| **Words landing on the wrong person** | When people overlap, the last words of a sentence go back to whoever said them |
| **Mixing a decision with its meeting** | Haseef once answered with the meeting's date instead of the decision's. We changed how memory is written so each decision stands alone |
| **Made-up rules** | Code checks that every policy clause in the report really exists, and flags it if not |
| **Choosing the voice** | We tested Gemini and GPT-Live on remembering changes and staying in Arabic, and kept the one that passed |

## 🏢 We built it a company

Haseef needed a real workplace to be tested in, so we wrote one: **12 policies, 12 past decisions and a full company profile**, alongside Saudi laws and guidelines on data, labor and tax. One old decision was cancelled and replaced, so we asked Haseef as if it still stood. It corrected us.

## 🔒 Built to be trusted

- **Consent first.** It tells everyone in the chat that it saves the conversation
- **Off-limits topics.** It won't discuss salaries, health or performance reviews, even if you insist
- **No guessing.** If the answer isn't in the files, it says so
- **People decide.** Its report is advice, and the host approves or rejects each decision
- **Keys stay out.** They live in `.env`, never in this repository, and the database only opens for our server

## 🎨 Design

<div align="center">

<img src="assets/design.png" alt="The real pop-up: new meeting form, meeting summary, and the full report page" width="85%">

</div>

## 📊 How it did

<div align="center">

<img src="assets/numbers.png" alt="20 of 20 live answers and silences, 17.5 of 18 on the report, 5 people in a real Zoom call, 22 files" width="95%">

</div>

Our own tests, with the answer key and pass marks for the first two written before the meeting:

| Test | Pass mark | Result |
|---|---|---|
| Haseef in a real five-person Zoom meeting: 16 answers and 4 moments to stay quiet | 16 / 20 | **20 / 20** |
| The report on that meeting | 15 / 18 | **16 / 18**, then 17.5 after improving its instructions |
| Remembering approved and rejected decisions in the next meeting | not set | **7 / 7** |

## 🚀 Where we are

- ✅ **Working:** the voice agent in Zoom, automatic policy-checked reports, the web pop-up, one-click approval, and memory between meetings
- ⚠️ **Limits today:** runs on one laptop, has no login, and can mix up names when two people talk at once
- 💡 **Next:** a permanent server, logins, and hosting that fits Saudi data protection law

## 📁 What's inside

| Path | What it does |
|---|---|
| `sample_program/haseef.py` | Agent 1: joins Zoom, listens, speaks, writes the transcript |
| `sample_program/report.py` | Agent 2: writes and checks the report |
| `sample_program/server.py` | Runs both agents and serves the web page |
| `sample_program/store.py` | Saves to Supabase and loads approved decisions |
| `haseef_rules.txt`, `haseef_quick.txt`, `report_prompt.txt` | Instructions for the agents |
| `haseef_knowledge/` | Fictional company policies and Saudi laws |
| `popup/` | The pop-up and the full report page |
| `database.sql` | Creates the database tables |

## 🧪 Explore the meeting test

Read the [meeting scenario](docs/meeting_scenario.pdf) and compare it with the [answer key](docs/meeting_answer_key.pdf). The [sample report](tests/report_sample.json) powers the local practice mode.

## ▶️ Run it

1. Clone [py-zoom-meeting-sdk](https://github.com/noah-duncan/py-zoom-meeting-sdk) and copy this project's files into it.
2. Copy `.env.example` to `.env` and fill in your own keys.
3. Run `database.sql` in the Supabase SQL Editor.
4. Start Docker Desktop, then:

```
docker compose run --rm --service-ports develop
python -m pip install -r requirements.txt
python sample_program/server.py
```

5. Open http://localhost:3000. To try it without Zoom or keys, add `--test` to the last command.

<div align="center">

## 💚 Team

<img src="assets/team.png" alt="Afnan, Layan, Ghadi, Waad, Nawal" width="80%">

<sub>All company data in this project is fictional.</sub>

</div>
