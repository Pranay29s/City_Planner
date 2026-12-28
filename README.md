# City Planner

**An AI planning assistant that shows a town what infrastructure and resources it will need over the next 10 years, and what its budget can cover.**

Small towns must decide which water mains, roads, vehicles and buildings to pay for first, often without staff to analyze the data. City Planner does that analysis. You search for a place, a LangGraph agent studies its data, and a results page shows a population forecast, a ranked list of projects and a funded schedule. A chatbot answers questions about the plan and updates it when you correct something.

![The results page after a correction in the chat removed the ambulance project](docs/images/chat-changes-plan.png)

*Someone tells the chatbot that ambulances are not the township's responsibility. The ranking, costs and summary update without a page reload, and the change can be undone.*

> **Prototype:** it covers one place, Chester Township in Delaware County, Pennsylvania. The 2010 and 2020 population totals match the census. All other data is synthetic, so the results are not real advice. The screenshots use demo mode, which needs no API key.

## What it does

- **Finds the place.** Search by ZIP code, address, city or township. If several places match, it asks which one you mean.
- **Forecasts the population.** It projects each age group to 2035 from births, deaths and moves, with low, middle and high scenarios.
- **Compares needs with what exists.** It reviews schools, water and sewer, roads, safety and health, and housing.
- **Ranks and schedules projects.** Each project gets a score for safety, condition, people served and value for cost. The best ones are fitted into the yearly budget.
- **Answers questions.** The chatbot looks up figures, explains projects and reruns the forecast for questions such as "What if 200 homes are built by 2030?"
- **Accepts corrections.** Tell the chatbot that a project is already done, costs a different amount or belongs to someone else. The plan is recalculated, and each change has an Undo button.

| Population forecast | Funded schedule |
| --- | --- |
| ![Population chart with low, middle and high forecasts](docs/images/population-outlook.png) | ![Schedule of funded projects from 2026 to 2035](docs/images/ten-year-plan.png) |

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>htmx, Chart.js"]
    W["Website<br/>Java, Spring Boot, Thymeleaf"]
    subgraph S["Agent service (Python)"]
        A["FastAPI"]
        G["LangGraph<br/>report agent and chatbot"]
        F["Forecast and ranking<br/>pandas, NumPy"]
        A --> G
        G --> F
    end
    D[("PostgreSQL")]
    C["Claude API"]
    B -->|"pages and live updates"| W
    W -->|"JSON and event streams"| A
    S --> D
    G --> C
```

| Part | Technology | Job |
| --- | --- | --- |
| Website (`web`) | Java 21, Spring Boot 4, Thymeleaf, htmx, Chart.js | Shows the pages, and passes live progress and chat answers to the browser |
| Agent service (`agent-service`) | Python 3.13, FastAPI, LangGraph, pandas, NumPy | Runs the forecast, the ranking, the report agent and the chatbot |
| AI model | Claude Opus 5.6 through the Claude API | Explains the results and handles the conversation |
| Database | PostgreSQL 18 | Stores the town's data, the reports, the chats and the agent's progress |
| Packaging | Docker Compose | Starts all of it with one command |

The website holds no calculations or AI prompts. It only talks to the agent service, which is the only part that reaches the database and Claude.

## How the agent works

```mermaid
flowchart TD
    L["Load and check the data"] --> P["Forecast the population"]
    P --> S1["Schools"] & S2["Water and sewer"] & S3["Roads"] & S4["Safety and health"] & S5["Housing and land"]
    S1 & S2 & S3 & S4 & S5 --> R["Rank projects against the budget"]
    R --> W["Write the summary"]
    W --> C{"Does every figure<br/>match the data?"}
    C -->|"No, up to 2 rewrites"| W
    C -->|"Yes"| V["Save the report"]
    C -->|"Still no"| X["Remove the wrong sentences"] --> V
```

The five area reviews run in parallel. Progress is saved after each step, so a report can continue after a restart.

### Key design decisions

**Code calculates, and the AI explains.** Language models can get numbers wrong, so Python calculates every figure in a report. Claude receives the finished figures and writes about them.

**Every figure in the report is checked.** Before a report is saved, each number in its text is compared with the calculated values. A sentence with a wrong number is sent back for a rewrite, and removed if it is still wrong after two tries. The check reads digits, so it does not catch numbers spelled out as words.

**The chatbot works through tools.** It has six: look up a figure, read the forecast, explain a project, test a what-if, preview a change and save a change. It is told to save only corrections, and to use the preview for questions.

**Changes never overwrite the original.** The original report is kept, and corrections are stored as a list and applied on top of it. That makes it possible to undo any one of them.

**It keeps working without the AI.** With no API key, the app runs in demo mode with the same calculations and fixed wording. If Claude cannot be reached while a report is being written, the app uses the fixed wording for that part and says so on the page.

### How the numbers are made

- **Forecast:** a cohort-component model, the standard method in demography. Each year it ages every group, then applies births, deaths and moves, using average rates from the last 10 years.
- **Score:** 35% safety, 30% condition, 20% people served and 15% people served per dollar.
- **Schedule:** the highest scores are funded first. A project can be paid for over several years, and some must wait for others. For example, failing storm drains are fixed before the road above them is resurfaced.

## Run it

You need [Docker](https://docs.docker.com/get-started/get-docker/).

```
git clone https://github.com/Pranay29s/City_Planner.git
cd City_Planner
docker compose up --build
```

Open http://localhost:8080 and search for `Chester`.

To use Claude instead of demo mode, create a file named `.env` beside `docker-compose.yml` with this line, then start the app again:

```
ANTHROPIC_API_KEY=your-key
```

Get a key from the [Claude Console](https://platform.claude.com/settings/keys). Claude Opus 5.6 needs an account with 30-day data retention. To use another model, add a `PLANNER_MODEL` line. Git ignores `.env`, so the key is not committed.

## Tests

The project has 85 Python tests and 10 Java tests. They cover the forecast, the ranking, the figure check, the agent, the chatbot, plan changes, the API and the web pages. Tests of the Claude calls use simulated replies, so they need no key.

<details>
<summary>Run the tests and develop without Docker</summary>

You need Python 3.12 or newer, Java 21 or newer, Maven, and PostgreSQL with a database, user and password all named `planner`.

Start the agent service:

```
cd agent-service
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn planner.api:app --port 8000
```

Start the website in a second terminal:

```
cd web
mvn spring-boot:run
```

Run the tests from the main folder:

```
(cd agent-service && TEST_DATABASE_URL=postgresql://planner:planner@localhost:5432/planner .venv/bin/python -m pytest)
(cd web && mvn test)
```

In `agent-service`, two more commands are useful:

- `.venv/bin/python -m planner.evaluate` asks the chatbot 24 questions and checks its answers. With an API key set, it uses Claude and costs a little money.
- `.venv/bin/python -m planner.seed` creates the synthetic data again.

</details>

<details>
<summary>API of the agent service</summary>

| Request | What it does |
| --- | --- |
| `POST /places/resolve` | Finds places that match a search |
| `POST /reports` | Starts a report |
| `GET /reports/{id}` | Returns the report as JSON |
| `GET /reports/{id}/events` | Streams live progress |
| `GET /reports/{id}/chat` | Returns earlier chat messages |
| `POST /reports/{id}/chat` | Asks a question and streams the answer |
| `DELETE /reports/{id}/changes/{change}` | Undoes one change to the plan |
| `GET /health` | Returns the service status and whether it is in demo mode |

</details>

## Project layout

```
agent-service/
  planner/      forecast, ranking, agent, chatbot and API
  data/         synthetic data for Chester Township
  tests/
web/
  src/main/     Spring Boot code, page templates, styles and scripts
  src/test/
docker-compose.yml
```

## Limits

- It has data for one township, and most of that data is synthetic.
- Address search reads the ZIP code or place name in the text. It does not look up map locations.
- The chatbot can remove and correct projects, but it cannot add new ones.
- There is no sign-in, so Docker Compose accepts connections only from your own computer.
