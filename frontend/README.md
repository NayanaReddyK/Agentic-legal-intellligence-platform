# Web frontend

The primary UI is a React + TypeScript app served by Vite. It talks to the local FastAPI service; the Streamlit app remains available as the earlier contract-review demo.

## Run locally

From the repository root, start the API in one terminal:

```powershell
.\venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Start the frontend in another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite (normally `http://127.0.0.1:5173`). The API's interactive endpoint reference is at `http://127.0.0.1:8000/docs`.

Set `VITE_API_BASE_URL` before starting Vite if the API uses a different base URL. The API allows the local Vite origins by default; set `FRONTEND_ORIGINS` to a comma-separated list when they differ.

## Current limitations

- Research runs against the local Chroma collection and its existing BGE-small dense retriever.
- The source collection is partial. The interface shows the indexed instrument names and displays provenance available in the indexed metadata.
- Saved workspaces, accounts, feedback persistence, and a separate library are not implemented yet.
