# Cortea Fraud Auditor: Setup on Another Computer

This guide installs and runs the complete application with Docker Compose. It does not
require Python or Node.js to be installed on the host computer.

## 1. Requirements

- Docker Desktop, or Docker Engine with Docker Compose v2
- Git, or a ZIP copy of this repository
- At least 8 GB of available RAM for large accounting datasets
- At least 5 GB of free disk space
- Available local ports `3000`, `8000`, and `8100`

Confirm Docker is ready:

```bash
docker --version
docker compose version
```

## 2. Copy the project

Clone the repository:

```bash
git clone <YOUR_REPOSITORY_URL>
cd <YOUR_REPOSITORY_FOLDER>
```

If the project was transferred as a ZIP, extract it and open a terminal in the extracted
project folder—the folder containing `docker-compose.yml`.

Do not copy a real `.env` file through Git. Create a new one on every computer.

## 3. Configure the environment

Create the local environment file from the safe template:

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Open `.env` and provide the credentials required by your environment:

```dotenv
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=your_model_name

COGNEE_BASE_URL=https://your-tenant.example
COGNEE_API_KEY=your_key_here
COGNEE_SOURCE_DATASET_ID=
COGNEE_INVESTIGATION_DATASET_ID=
```

Keep the API, agent, and web URLs from `.env.example` unchanged when all services run
through Docker Compose.

Never commit `.env`, API keys, customer datasets, database files, or uploaded documents.

## 4. Prepare local folders

Create the runtime folders:

```bash
mkdir -p data uploads
```

On Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force data, uploads
```

The practice dataset is optional. To enable the **Use practice dossier** button, place it
at this exact path relative to the project root:

```text
Uebungsdaten Muster Verpackungen/
```

You can skip the practice dataset and upload a dossier ZIP directly from the web app.

## 5. Build and start the application

From the project root, run:

```bash
docker compose up --build -d
```

The first build downloads the base images and installs dependencies. Check service status:

```bash
docker compose ps
```

All three services should be running, and the API and agents services should become
healthy.

## 6. Open and use the application

- Web application: http://localhost:3000
- API documentation: http://localhost:8000/docs
- API health check: http://localhost:8000/health
- Agent health check: http://localhost:8100/health

In the web application:

1. Select **Upload dossier documents**.
2. Choose a supported ZIP or source files.
3. Wait for the six processing stages to complete.
4. Review the metrics and audit profiles.
5. Open a profile to inspect evidence, original documents, and the case assistant.

The backend may reuse a completed dossier cache to improve processing speed. Refreshing the
browser intentionally clears the visible session; results appear again only after uploading
documents or selecting the practice dossier.

Supported uploads include ZIP, TXT, CSV, XLSX, DOCX, PDF, XML, and DTD files. ZIP archives
created on macOS are accepted; `__MACOSX` metadata is ignored.

## 7. Verify the installation

Run these checks from the project root:

```bash
curl http://localhost:8000/health
curl http://localhost:8100/health
curl -I http://localhost:3000
```

Expected API response:

```json
{"status":"ok"}
```

To inspect runtime logs:

```bash
docker compose logs -f api agents web
```

Press `Ctrl+C` to stop following logs without stopping the services.

## 8. Stop or update the application

Stop the containers while preserving uploaded files and the DuckDB database:

```bash
docker compose down
```

Start them again:

```bash
docker compose up -d
```

After pulling new code, rebuild the services:

```bash
git pull
docker compose up --build -d
```

## 9. Troubleshooting

### A port is already in use

Stop the application using port `3000`, `8000`, or `8100`, or change the host-side port in
`docker-compose.yml`.

### The web app cannot reach the API

Confirm that `NEXT_PUBLIC_API_URL=http://localhost:8000` is present before building the web
image, then rebuild it:

```bash
docker compose build web
docker compose up -d --no-deps web
```

### The agent service is unavailable

Check that `OPENAI_API_KEY` is configured and inspect the agent logs:

```bash
docker compose logs --tail=200 agents
```

### A large upload appears slow

Keep the browser open while the backend processes the dossier. Inspect progress and API logs:

```bash
docker compose logs -f api
```

Large general-ledger files can require several minutes depending on CPU, memory, and disk
speed. Re-uploading an unchanged, successfully processed dossier can reuse the backend cache.

### Reset local runtime data

Stop the application first. Delete only the contents of `data/` and `uploads/` if you intend
to remove the local database, cached ingestion results, and uploaded dossiers. This operation
cannot be undone unless those folders were backed up.
