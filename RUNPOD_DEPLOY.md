# Runpod Deployment (Partial Airtable Updates)

This image runs:

`python /app/airtable_recovery.py update-partial --tables "Brief Sections" "Content Briefs"`

by default.

## 1) Build and test locally

```bash
docker build -t airtable-partial-updater:latest .
docker run --rm \
  -e AIRTABLE_TOKEN=pat_xxx \
  -e AIRTABLE_BASE_ID=app_xxx \
  airtable-partial-updater:latest
```

Optional custom table list (comma-separated):

```bash
docker run --rm \
  -e AIRTABLE_TOKEN=pat_xxx \
  -e AIRTABLE_BASE_ID=app_xxx \
  -e TABLES_CSV="Brief Sections,Content Briefs" \
  airtable-partial-updater:latest
```

## 2) Push image to a registry

Use Docker Hub or GHCR. Example with Docker Hub:

```bash
docker tag airtable-partial-updater:latest <dockerhub-user>/airtable-partial-updater:latest
docker push <dockerhub-user>/airtable-partial-updater:latest
```

## 3) Create a Runpod Pod

1. In Runpod, click **Deploy** -> **Custom Source** (Docker image).
2. Set image to: `<dockerhub-user>/airtable-partial-updater:latest`
3. In environment variables, add:
   - `AIRTABLE_TOKEN`
   - `AIRTABLE_BASE_ID`
   - optional: `TABLES_CSV` (defaults to `Brief Sections,Content Briefs`)
4. Leave command/entrypoint empty (the image already has an entrypoint).
5. Start the pod and check logs.

## 4) Verify run

In Runpod logs you should see lines similar to:

- `Applying partial update to table: Brief Sections`
- `Applying partial update to table: Content Briefs`
- `Finished partial update for table: ...`

## Notes

- `.env` is intentionally excluded from image builds; pass secrets via Runpod env vars.
- The script performs real Airtable mutations and some random value changes by design.
