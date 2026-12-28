# City Planner

City Planner helps a town decide what infrastructure and resources it will need over the next 10 years. You enter a place. An AI agent studies its data, and a results page shows a forecast, ranked projects, what the budget can cover, and a chatbot.

This is a prototype for one place: **Chester Township, Delaware County, Pennsylvania**. The 2010 and 2020 population totals match the census. **All other data is invented**, so do not use the results for real decisions.

## Run it

You need Docker.

```
docker compose up --build
```

Open http://localhost:8080 and search for `Chester`, `19013` or an address in the township.

### Use Claude

Without an API key the app runs in demo mode. The figures are the same, but the wording comes from templates and the chatbot matches keywords. To use Claude, create a file named `.env` beside `docker-compose.yml`, then run the command above again:

```
ANTHROPIC_API_KEY=your-key
```

The default model is Claude Opus 5.6, which needs an account with 30-day data retention. Set `PLANNER_MODEL` in the same file to choose another. Never commit `.env`; Git ignores it.

## How it works

| Part | Folder | Job |
| --- | --- | --- |
| Website | `web` | Java, Spring Boot, Thymeleaf and htmx. Shows pages only. |
| Agent service | `agent-service` | Python, FastAPI and LangGraph. Forecast, ranking, agent and chatbot. |
| Database | | PostgreSQL. Holds the town data, reports and chats. |

Python code calculates every figure. Claude explains the figures and answers questions. Before a report is saved, each number in the text is compared with the calculated values, and sentences with a wrong number are rewritten or removed. Numbers spelled out as words are not checked.

### Changing the plan in the chat

Tell the chatbot when something in the plan is wrong, for example "Replacing ambulances is not the township's responsibility." It can remove or restore projects, correct their cost, township share or earliest year, and correct the yearly budget. The page then recalculates the ranking, schedule and costs, and rewrites the affected text. A small button under the summary opens the list of changes, each with an Undo button. Questions such as "What if we dropped the fire engine?" change nothing. The original report is kept, and changes apply only to that report. The chatbot cannot add projects.

The website uses only these addresses on the agent service, and it holds no calculations or prompts. A Next.js website could replace it without changes to the agent service.

| Request | Answer |
| --- | --- |
| `POST /places/resolve` | Places that match a search |
| `POST /reports` | Starts a report |
| `GET /reports/{id}` | The report as JSON |
| `GET /reports/{id}/events` | Live progress |
| `GET /reports/{id}/chat` | Earlier chat messages |
| `POST /reports/{id}/chat` | Asks a question and streams the answer |
| `DELETE /reports/{id}/changes/{change}` | Undoes one change to the plan |
| `GET /health` | Service status, and whether it is in demo mode |

## Develop without Docker

You need Python 3.12 or newer, Java 21 or newer, Maven, and PostgreSQL with a database, user and password all named `planner`.

```
cd agent-service
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m uvicorn planner.api:app --port 8000
```

```
cd web
mvn spring-boot:run
```

Tests:

```
cd agent-service && TEST_DATABASE_URL=postgresql://planner:planner@localhost:5432/planner .venv/bin/python -m pytest
cd web && mvn test
```

`.venv/bin/python -m planner.evaluate` asks the chatbot 20 questions and checks the answers. With an API key set, it uses Claude and costs a little money.

`.venv/bin/python -m planner.seed` creates the sample data again.

## Limits

- One township, with sample data.
- Address search matches the ZIP code or place name in the text. It does not look up map locations.
- There is no sign-in. The compose file only accepts connections from your own computer. Add sign-in before you put it online.
