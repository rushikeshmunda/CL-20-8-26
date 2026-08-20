# GreenSteel IMS — deploy and share

The interface is a Streamlit app that calls the tested `greensteel` engine
directly. It performs no calculations of its own, which is what stops the UI
and the engine drifting apart — the failure mode that produced wrong numbers
in the earlier prototypes.

```
app.py              interface (thin layer)
greensteel/         calculation engine — the single source of truth
tests/              104 tests; run these before every deploy
requirements.txt    runtime dependencies
.streamlit/         theme and upload limit
```

---

## 1. Run it on your own machine first

**macOS / Linux**

```bash
./run_local.sh
```

**Windows** — double-click `run_local.bat`.

Or manually:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

It opens at `http://localhost:8501`. Everything works offline.

Before you deploy anything, run the tests:

```bash
pip install -r requirements-dev.txt
pytest -q          # expect: 104 passed
```

If a test fails, do not deploy. A failing test means a number somewhere is
wrong, and a wrong number shown to a plant owner costs credibility you will
not get back.

---

## 2. Put it online for stakeholders — free options

### Recommended: Streamlit Community Cloud

Free, purpose-built for exactly this, and gives you a URL you can put on a
one-page brief or a QR code.

1. Create a **GitHub** account and a **new repository** (public is fine; the
   code contains no plant data).
2. Upload this whole folder to the repository — `app.py`, `greensteel/`,
   `tests/`, `requirements.txt`, `.streamlit/`.
3. Go to **share.streamlit.io**, sign in with GitHub, click **New app**.
4. Choose your repository, branch `main`, main file `app.py`. Click **Deploy**.
5. After a minute or two you get a URL like
   `https://greensteel-yourname.streamlit.app`.

Updating is just pushing to GitHub; the app redeploys itself.

**Limits worth knowing:** the free tier sleeps after a period of inactivity and
takes 30–60 seconds to wake — warn stakeholders, or open the link yourself
shortly before a meeting. Resources are modest but ample for this app.

### Alternatives, also free

| Platform | Good for | Notes |
|---|---|---|
| **Hugging Face Spaces** | Academic sharing, no sleep on free tier | Choose the Streamlit SDK; upload the same files |
| **Render** | A more conventional web host | Free tier also sleeps; start command `streamlit run app.py --server.port $PORT --server.address 0.0.0.0` |
| **Google Cloud Run** | If your institution already uses GCP | Generous free tier, needs a Dockerfile |

### For plants with poor connectivity

Give them the folder on a pen drive with `run_local.bat`, or simply collect
data through the **Excel pack** (downloadable from the *Start here* page) and
run the analysis yourself afterwards. The Excel route needs no internet at all
and is the realistic path for most cluster units.

---

## 3. Getting useful feedback

### What to send a stakeholder

1. The **URL** (or the folder, offline).
2. A **one-page brief**: what the study is, what the unit gets back, that data
   is anonymised, and your contact details.
3. The **blank Excel pack** for their route.

### How the app collects feedback

The *Give feedback* page asks about usability, which data the unit could not
provide, whether the results match their experience, and what would make the
tool genuinely useful. On submit it produces a **downloadable JSON file** that
the respondent sends to you.

Nothing is transmitted automatically. That is deliberate: it keeps the app free
of a database, avoids storing anyone's commercial data on a public host, and is
much easier to explain to a cautious plant owner. If you later want automatic
collection, the simplest addition is a Google Form linked from that page.

### The single most valuable question

Which data the unit **could not provide**. The data-availability map across a
cluster is a research finding in its own right, and it tells you which fields
to make optional in the next version.

### Running a session that works

A 30-minute facilitated session per unit yields far more than emailing a link:
10 minutes demonstrating on the demo plant, 10 minutes entering *their* last
month live, 10 minutes on the feedback form. The moment an owner sees his own
₹/t and payback figures is what converts curiosity into participation.

---

## 4. Before you show it to anyone

- [ ] `pytest -q` passes
- [ ] Load the demo for **each route you will discuss** and check the numbers look sane
- [ ] Set the AUD exchange rate and **note the date** if you will show AUD
- [ ] Replace the intervention capex and savings with **vendor quotations** —
      the built-in values are indicative and currently drive the ranking
- [ ] Be ready to say plainly that the demo data is **synthetic**
- [ ] Read the **Data quality** page for whatever plant you are showing, so a
      flag does not surprise you in front of the owner

---

## 5. Honest limits to state up front

Saying these before someone finds them protects your credibility:

- The demonstration data is **synthetic** — representative in magnitude, not
  measurement. No figure from it belongs in a report.
- The impact category is **climate change only**. This is a product carbon
  footprint with energy, water and waste inventory indicators, not a full
  ISO 14040/44 LCA. Local air pollutants and water scarcity are not quantified.
- Purchased-semi factors are **national defaults**. For a re-roller this single
  factor can be 90% of the footprint with ±40% uncertainty, and the app says so
  on the Data quality page. Supplier-specific factors change the answer
  materially.
- Intervention economics are **indicative** until vendor quotations replace them.
- Results carry an uncertainty range. Quote the range, not the point estimate.

---

## 6. If something breaks

| Symptom | Cause and fix |
|---|---|
| `ModuleNotFoundError: greensteel` | The `greensteel/` folder must sit beside `app.py` in the repository root |
| App sleeps / slow first load | Free-tier hibernation. Open the link a minute before a meeting |
| Upload rejected | Raise `maxUploadSize` in `.streamlit/config.toml` |
| Import reads the wrong numbers | Headers were renamed. Columns are matched by header text, so they may be moved or added, but not renamed |
| A chart line has gaps | Correct behaviour — that month's data is missing and is never plotted as zero |
| Everything reads `n.a.` | No data entered yet. Use *Start here* → Load demo, or upload a filled pack |
